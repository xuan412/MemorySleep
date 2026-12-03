import json
import os
import re
import subprocess
import threading
import webbrowser
from contextvars import copy_context
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from langchain_core.messages import HumanMessage, SystemMessage

import character_profile
import chat
import config
import consolidate
import memory_systems
import novel_import
import settings
import short_memory_store
import tools
import vector_store
from models import get_llm, validated_output
from schemas import MemoryRecord

PAGE_FILE = Path(__file__).resolve().parent / "webui.html"
WEB_ASSETS = {
    "/webui.css": ("webui.css", "text/css; charset=utf-8"),
    "/memory-cat.webp": ("memory-cat.webp", "image/webp"),
}
HOST = "127.0.0.1"
PORT = 8000
MAX_JOB_LOG = 60

# 下面两个函数与 main.py 中的同名逻辑一致，复制过来是为了不改动原文件。
TIME_TAG = re.compile(r"^【(\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?)】\s*")


def split_segments(text: str) -> list:
    segments = []
    delimiter = re.escape(config.SEGMENT_SEPARATOR)
    for piece in re.split(rf"(?m)^[ \t]*{delimiter}[ \t]*\r?$", text):
        piece = piece.strip()
        if piece:
            segments.append(piece)
    return segments


def parse_events(segments: list) -> list:
    events = []
    for number, segment in enumerate(segments, start=1):
        match = TIME_TAG.match(segment)
        if not match:
            raise ValueError(f"第 {number} 段开头缺少时间标记，例如【1946-03-09 10:30】。")
        try:
            datetime.fromisoformat(match.group(1))
        except ValueError as exc:
            raise ValueError(f"第 {number} 段的日期或时间无效。") from exc
        information = segment[match.end():].strip()
        if not information:
            raise ValueError(f"第 {number} 段缺少正文。")
        events.append((match.group(1), information))
    return events


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message


# ---------- 后台任务（导入、睡眠整理同一时间只跑一个） ----------

_job_lock = threading.Lock()
_empty_job = {
    "kind": None, "running": False, "stage": "", "done": 0, "total": 0,
    "phase": "", "log": [], "error": None, "result": None, "draft": None, "choice": None,
}
_job = {**_empty_job, "log": []}


def job_log(text: str) -> None:
    with _job_lock:
        _job["log"].append(text)
        if len(_job["log"]) > MAX_JOB_LOG:
            del _job["log"][: len(_job["log"]) - MAX_JOB_LOG]


def job_update(**fields) -> None:
    with _job_lock:
        _job.update(fields)


def job_snapshot() -> dict:
    with _job_lock:
        job = _job if _job.get("system_id") == memory_systems.current_id() else _empty_job
        return json.loads(json.dumps(job))


def start_job(kind: str, stage: str, target, draft=None, choice=None) -> None:
    with _job_lock:
        system_id = memory_systems.current_id()
        if system_id != memory_systems.library_state()["active_id"]:
            raise ApiError(409, "当前记忆库已变更，请刷新页面后重试。")
        if _job["running"]:
            raise ApiError(409, "已有任务在运行，等它结束再来。")
        _job.update({
            "kind": kind, "running": True, "stage": stage, "done": 0, "total": 0,
            "phase": {"ingest": "reading", "novel": "locate", "sleep": "sleep"}[kind],
            "log": [], "error": None, "result": None,
            "system_id": system_id, "draft": draft, "choice": choice,
        })

    def runner():
        error = None
        try:
            job_update(result=target())
        except Exception as exc:
            error = str(exc)
            job_log(f"出错了：{error}")
            job_update(error=error)
        finally:
            job_update(running=False, stage="出错" if error else "完成")

    threading.Thread(target=copy_context().run, args=(runner,), daemon=True).start()


def run_ingest(events: list, *, draft=None, model=None, log=job_log) -> dict:
    if model is None:
        model = get_llm()
    role = character_profile.current()
    offset = draft.get("offset", 0) if draft else 0
    encode_prompt = config.SYSTEM_PROMPT.format(
        character=role.character or "通用助手", persona=role.persona,
        motivation=role.motivation, scoring_rules=role.scoring_rules,
    )
    job_update(total=len(events), done=offset)
    consolidate.sleep_full_batches(on_progress=report_auto_sleep)
    for number, (timestamp, information) in enumerate(events[offset:], start=offset + 1):
        job_update(phase="remember", stage=f"编码第 {number}/{len(events)} 段", total=len(events), done=number - 1)
        log(f"片段 {number}｜{timestamp}｜{information[:40]}")
        old_hits = vector_store.search_similar(information, k=config.TOP_K)
        old_memories = [f"- {hit['summary']}" for hit in old_hits]
        human = config.HUMAN_PROMPT.format(
            current_time=timestamp, information=information,
            old_memories="\n".join(old_memories) or "无相关记忆",
        )
        record = validated_output(
            model, MemoryRecord, [SystemMessage(encode_prompt), HumanMessage(human)],
            label=f"编码第 {number}/{len(events)} 条记忆", on_retry=log,
        )
        record.summary = record.summary.strip()
        record.raw_content = information
        record.timestamp = timestamp
        record.repeat_count = 1
        record.source = "event"
        job_update(phase="remember", stage=f"正在写入第 {number}/{len(events)} 条短期记忆")
        short_memory_store.append_record(record)
        if draft is not None:
            draft["offset"] = number
            if "signature" in draft:
                save_novel_draft(draft)
            job_update(draft=dict(draft))
        for hit in old_hits[:2]:
            log(f"相关长期记忆：{hit['summary'][:40]}（相似度 {hit['similarity']:.2f}）")
        log(f"已写入短期记忆：{record.summary[:50]}")
        job_update(done=number)
        consolidate.sleep_full_batches(on_progress=report_auto_sleep)
    return {"imported": len(events), "short_count": len(short_memory_store.load_memory())}


def report_auto_sleep(done, total, entry=None):
    job_update(phase="sleep", stage="自动整理短期记忆", done=done, total=total)
    if entry:
        job_log(f"{entry['summary'][:40]}｜{entry['reason']}")


NOVEL_PHASES = {
    "locate": "定位故事截止点",
    "timeline": "从原文提取人物经历",
    "rewrite": "改写为第一人称",
    "persona": "生成角色提示词",
}


def novel_progress(phase, done, total):
    job_update(phase=phase, stage=NOVEL_PHASES[phase], done=done, total=total)


def novel_output_path():
    if memory_systems.current_id() == memory_systems.DEFAULT_ID:
        return config.PROJECT_DIR / "novel-information.txt"
    return memory_systems.data_path(config.DEFAULT_INPUT)


def pending_novel_path():
    return memory_systems.data_path(Path("pending-novel.json"))


def save_novel_draft(draft):
    path = pending_novel_path()
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def run_novel(novel: novel_import.NovelInput, end=None) -> dict:
    pending = pending_novel_path()
    if pending.is_file():
        draft = json.loads(pending.read_text(encoding="utf-8"))
        if draft["signature"] == novel.signature:
            return process_novel_draft(draft)
        raise ValueError("当前库有尚未完成的导入。请选择原文件、人物和截止点继续，或切换记忆库。")
    if character_profile.current().cutoff:
        raise ValueError("当前库已有小说角色。请先选择其他记忆库，或手动新建一个库，以保留原角色和故事截止点。")
    model = get_llm()
    if novel.deadline is None and end is None:
        matches = novel_import.locate(model, novel, novel_progress, log=job_log)
        if len(matches) > 1:
            return {
                "state": "choose_cutoff", "signature": novel.signature, "matches": matches,
                "character": novel.character, "cutoff": novel.cutoff,
            }
        end = matches[0]["end"]

    role, information, undated = novel_import.run(model, novel, novel_progress, end, log=job_log)
    events = parse_events(split_segments(information))
    system_id = memory_systems.current_id()
    library = next(item for item in memory_systems.library_state()["libraries"] if item["id"] == system_id)
    output = novel_output_path()
    output.write_text(information, encoding="utf-8")
    draft = {
        "id": system_id, "name": library["name"], "signature": novel.signature, "role": asdict(role),
        "start_line": count_lines(memory_systems.data_path(config.SLEEP_LOG_FILE)),
        "phase": "remember", "entries": len(events), "undated": undated,
    }
    save_novel_draft(draft)
    return process_novel_draft(draft, events)


def process_novel_draft(draft: dict, events=None) -> dict:
    draft = dict(draft)
    job_update(draft=draft)
    system_id = draft["id"]
    with memory_systems.use_system(system_id):
        if draft["phase"] == "remember":
            path = memory_systems.data_path(character_profile.PROFILE_FILE)
            path.write_text(json.dumps(draft["role"], ensure_ascii=False, indent=2), encoding="utf-8")
            if events is None:
                text = novel_output_path().read_text(encoding="utf-8")
                events = parse_events(split_segments(text))
            offset = draft.get("offset", 0)
            job_update(phase="remember", stage="写入角色的短期记忆", done=offset, total=len(events))
            run_ingest(events, draft=draft)
            draft = {**draft, "phase": "archive", "sleep": sleep_result(start_line=draft["start_line"])}
            job_update(draft=draft)

        job_update(phase="archive", stage="保存角色记忆库", done=0, total=1)
        library = {"id": system_id, "name": draft["name"]}
        pending_novel_path().unlink(missing_ok=True)
        job_update(draft=None, done=1)
    return {
        "state": "ready", "library": library, "entries": draft["entries"],
        "undated": draft["undated"], "sleep": draft["sleep"],
    }


def count_lines(path) -> int:
    try:
        with open(path, encoding="utf-8") as file:
            return sum(1 for _ in file)
    except FileNotFoundError:
        return 0


def read_sleep_entries(start_line: int) -> list:
    entries = []
    try:
        with open(memory_systems.data_path(config.SLEEP_LOG_FILE), encoding="utf-8") as file:
            for number, line in enumerate(file):
                if number < start_line:
                    continue
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        return []
    return entries


def run_sleep(start_line=None) -> dict:
    if start_line is None:
        start_line = count_lines(memory_systems.data_path(config.SLEEP_LOG_FILE))

    def update_progress(done, total, entry=None):
        job_update(
            done=done,
            total=total,
            stage=f"已整理 {done}/{total} 条短期记忆" if total else "没有待整理的短期记忆",
        )
        if entry:
            job_log(f"{entry['summary'][:40]}（{entry['score']:.0f} 分）｜{entry['reason']}")

    consolidate.sleep(on_progress=update_progress)
    return sleep_result(start_line)


def sleep_result(start_line) -> dict:
    entries = read_sleep_entries(start_line)
    totals = {}
    for entry in entries:
        decision = entry.get("decision", "?")
        totals[decision] = totals.get(decision, 0) + 1
    return {
        "entries": len(entries),
        "totals": totals,
        "short_count": len(short_memory_store.load_memory()),
        "long_count": vector_store.memory_count(),
    }


# ---------- 聊天 ----------

_chat_busy = threading.Lock()
_settings_busy = threading.Lock()


def prepare_chat(turns: list, question: str) -> tuple:
    model = get_llm()
    plan = tools.plan_retrieval(model, turns, question)
    recent = tools.recent_recall(turns)
    current = ([], [])
    note = "[没查] 本轮未发起新检索"
    if plan.need:
        used = {record["id"] for record in recent[0]}
        current = tools.search_memories(plan, used)
        details = " / ".join(plan.queries) or "（无关键词）"
        if plan.start_time or plan.end_time:
            details += f"｜{plan.start_time or '最早'} ~ {plan.end_time or '现在'}"
        note = f"[查了] {details} → 长期 {len(current[0])} 条，短期 {len(current[1])} 条"

    memories = chat.format_memories(current, recent)
    messages = chat.build_answer_messages(turns, question, memories)
    recall = {
        "long_ids": [record["id"] for record in current[0]],
        "short_ids": [record["id"] for record in current[1]],
    }
    return model, messages, note, recall


# ---------- 数据接口 ----------

def status_data() -> dict:
    role = character_profile.current()
    return {
        "short_count": len(short_memory_store.load_memory()),
        "long_count": vector_store.memory_count(),
        "chat_turns": len(chat.load_history()),
        "now": role.cutoff if role.synthetic_time else role.story_time,
        "character": role.character,
        "model": config.MODEL_NAME,
        "save_score": config.SAVE_SCORE,
    }


def settings_data() -> dict:
    data = settings.public()
    data["vector_count"] = 0
    for library in memory_systems.library_state()["libraries"]:
        system_id = library["id"]
        db_dir = memory_systems.data_path(config.VECTOR_DB_DIR, system_id)
        if (db_dir / "chroma.sqlite3").is_file():
            try:
                data["vector_count"] += vector_store.get_collection(system_id).count()
            except Exception:
                continue
    return data


def create_shortcut(desktop_dir=None) -> dict:
    if os.name != "nt":
        raise ApiError(400, "创建桌面快捷方式只支持 Windows。")
    target = Path(__file__).resolve().parent / "start-webui.cmd"
    if not target.is_file():
        raise ApiError(400, "找不到 start-webui.cmd，无法创建快捷方式。")

    script = r"""
$ErrorActionPreference = 'Stop'
$OutputEncoding = [Console]::OutputEncoding = [Text.Encoding]::UTF8
$ws = New-Object -ComObject WScript.Shell
$desktop = if ($env:MEMORYSLEEP_SHORTCUT_DESKTOP) { $env:MEMORYSLEEP_SHORTCUT_DESKTOP } else { [Environment]::GetFolderPath('Desktop') }
$path = Join-Path $desktop 'MemorySleep-2 WebUI.lnk'
$lnk = $ws.CreateShortcut($path)
$lnk.TargetPath = $env:MEMORYSLEEP_TARGET
$lnk.WorkingDirectory = $env:MEMORYSLEEP_WORKDIR
$lnk.Description = 'MemorySleep-2 Web UI'
$lnk.Save()
Write-Output $path
"""
    env = os.environ.copy()
    env["MEMORYSLEEP_TARGET"] = str(target)
    env["MEMORYSLEEP_WORKDIR"] = str(target.parent)
    if desktop_dir is None:
        env.pop("MEMORYSLEEP_SHORTCUT_DESKTOP", None)
    else:
        env["MEMORYSLEEP_SHORTCUT_DESKTOP"] = str(desktop_dir)

    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except FileNotFoundError:
        raise ApiError(500, "找不到 PowerShell，无法创建桌面快捷方式。")
    except subprocess.TimeoutExpired:
        raise ApiError(500, "创建桌面快捷方式超时。")

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise ApiError(500, f"创建桌面快捷方式失败：{detail or 'PowerShell 返回错误'}")

    path = completed.stdout.lstrip("\ufeff").strip()
    return {"ok": True, "message": "桌面快捷方式已创建。", "path": path}


def long_record(memory: dict) -> dict:
    metadata = memory.get("metadata") or {}
    return {
        "id": memory["id"],
        "summary": memory.get("summary", ""),
        "timestamp": metadata.get("timestamp", ""),
        "repeat_count": metadata.get("repeat_count", 1),
        "scores": {
            field: metadata.get(field, 0)
            for field in config.SCORE_WEIGHTS
            if field != "repeat"
        },
        "occurrences": vector_store.memory_occurrences(memory),
    }


def long_list(q: str) -> dict:
    if q:
        hits = vector_store.search_similar(q, k=10)
        records = []
        for hit in hits:
            item = long_record(hit)
            item["similarity"] = round(hit["similarity"], 4)
            records.append(item)
    else:
        records = [long_record(memory) for memory in vector_store.all_memories()]
    records.sort(key=lambda item: item["timestamp"], reverse=True)
    return {
        "records": records, "count": len(records),
        "synthetic_time": character_profile.current().synthetic_time,
    }


def sleep_log(limit: int) -> dict:
    limit = max(1, min(limit, 1000))
    try:
        with open(memory_systems.data_path(config.SLEEP_LOG_FILE), encoding="utf-8") as file:
            lines = file.readlines()
    except FileNotFoundError:
        lines = []
    entries = []
    for line in reversed(lines[-limit:]):
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"entries": entries}


# ---------- HTTP 处理 ----------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MemorySleepUI"

    def log_message(self, fmt, *args):
        pass  # 保持终端安静，出错时由接口返回说明。

    def send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ApiError(400, "请求长度无效。") from exc
        if length > 25 * 1024 * 1024:
            self.close_connection = True
            raise ApiError(413, "请求太大，请缩小小说 TXT 文件。")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "请求体不是合法的 JSON。")
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是 JSON 对象。")
        return data

    def check_library(self):
        expected_id = self.headers.get("X-Memory-Library")
        current = memory_systems.current_id()
        if not current:
            raise ApiError(409, "请先新建或选择记忆库。")
        if expected_id and expected_id != current:
            raise ApiError(409, "当前记忆库已变更，请刷新页面后重试。")

    @memory_systems.in_active_system
    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            if parsed.path in ("/", "/index.html"):
                page = PAGE_FILE.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
            elif parsed.path in WEB_ASSETS:
                filename, content_type = WEB_ASSETS[parsed.path]
                body = PAGE_FILE.with_name(filename).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(body)
            elif parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            elif parsed.path == "/api/libraries":
                self.send_json(memory_systems.library_state())
            elif parsed.path == "/api/status":
                self.check_library()
                self.send_json(status_data())
            elif parsed.path == "/api/settings":
                self.send_json(settings_data())
            elif parsed.path == "/api/chat/history":
                self.check_library()
                self.send_json(self.history_response())
            elif parsed.path == "/api/novel/result":
                self.check_library()
                role = character_profile.current()
                if not role.cutoff:
                    self.send_json({"novel": None})
                else:
                    information = novel_output_path().read_text(encoding="utf-8")
                    self.send_json({"novel": {
                        "character": role.character, "cutoff": role.cutoff,
                        "synthetic_time": role.synthetic_time, "information": information,
                        "persona": role.persona, "motivation": role.motivation,
                        "scoring_rules": role.scoring_rules,
                        "chat_prompt": character_profile.answer_prompt(role, "{本轮及最近几轮召回的记忆}"),
                        "encoding_prompt": config.SYSTEM_PROMPT.format(
                            character=role.character, persona=role.persona, motivation=role.motivation,
                            scoring_rules=role.scoring_rules,
                        ),
                    }})
            elif parsed.path == "/api/short":
                self.check_library()
                records = short_memory_store.load_memory()
                self.send_json({
                    "records": records, "count": len(records),
                    "synthetic_time": character_profile.current().synthetic_time,
                })
            elif parsed.path == "/api/long":
                self.check_library()
                self.send_json(long_list((query.get("q") or [""])[0].strip()))
            elif parsed.path == "/api/sleep-log":
                self.check_library()
                try:
                    limit = int((query.get("limit") or ["200"])[0])
                except ValueError:
                    limit = 200
                self.send_json(sleep_log(limit))
            elif parsed.path == "/api/job":
                self.check_library()
                self.send_json(job_snapshot())
            else:
                self.send_json({"detail": "没有这个接口。"}, 404)
        except ApiError as exc:
            self.send_json({"detail": exc.message}, exc.status)
        except Exception as exc:
            self.send_json({"detail": f"服务器出错：{exc}"}, 500)

    @memory_systems.in_active_system
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            payload = self.read_json()
            if path not in ("/api/libraries", "/api/libraries/activate", "/api/settings", "/api/settings/test", "/api/shortcut"):
                self.check_library()
            if path in ("/api/libraries", "/api/libraries/activate"):
                self.update_library(path, payload)
            elif path == "/api/settings":
                if not _settings_busy.acquire(blocking=False):
                    raise ApiError(409, "设置操作还没结束，稍等。")
                try:
                    with _job_lock:
                        if _job["running"]:
                            raise ApiError(409, "有任务在跑，等它结束再改设置。")
                    try:
                        settings.save(payload)
                    except ValueError as exc:
                        raise ApiError(400, str(exc))
                    self.send_json(settings_data())
                finally:
                    _settings_busy.release()
            elif path == "/api/settings/test":
                if not _settings_busy.acquire(blocking=False):
                    raise ApiError(409, "设置操作还没结束，稍等。")
                try:
                    try:
                        result = settings.test(payload)
                    except ValueError as exc:
                        raise ApiError(400, str(exc))
                    except Exception as exc:
                        result = {"ok": False, "message": f"测试失败：{exc}"}
                    self.send_json(result)
                finally:
                    _settings_busy.release()
            elif path == "/api/shortcut":
                self.send_json(create_shortcut())
            elif path == "/api/chat":
                self.chat_stream(payload)
            elif path == "/api/chat/retry":
                self.retry_stream(payload)
            elif path == "/api/chat/activate":
                self.activate_chat(payload)
            elif path == "/api/chat/clear":
                if not _chat_busy.acquire(blocking=False):
                    raise ApiError(409, "回复还没结束，稍等。")
                try:
                    chat.clear_history()
                finally:
                    _chat_busy.release()
                self.send_json({"ok": True})
            elif path == "/api/long/clear":
                if not payload.get("confirm"):
                    raise ApiError(400, "需要确认后才能清空长期记忆。")
                with _job_lock:
                    if _job["running"]:
                        raise ApiError(409, "有任务在跑，等它结束再来。")
                self.send_json({"deleted": vector_store.clear_memories()})
            elif path == "/api/novel/import":
                self.start_novel(payload)
            elif path == "/api/novel/resume":
                job = job_snapshot()
                draft = job.get("draft")
                if job["running"] or not job["error"] or not draft:
                    raise ApiError(409, "当前没有可继续的小说任务。")
                start_job("novel", "继续处理小说", lambda: process_novel_draft(draft), draft=draft)
                self.send_json({"started": True})
            elif path == "/api/ingest":
                text = str(payload.get("text", "")).lstrip("\ufeff")
                try:
                    events = parse_events(split_segments(text))
                except ValueError as exc:
                    raise ApiError(400, str(exc))
                if not events:
                    raise ApiError(400, "没有可导入的经历。每段以【YYYY-MM-DD HH:MM】开头，段间用 ### 分隔。")
                start_job("ingest", f"准备导入 {len(events)} 条经历", lambda: run_ingest(events))
                self.send_json({"started": True, "total": len(events)})
            elif path == "/api/sleep":
                start_job("sleep", "正在整理短期记忆", run_sleep)
                self.send_json({"started": True})
            else:
                self.send_json({"detail": "没有这个接口。"}, 404)
        except ApiError as exc:
            self.send_json({"detail": exc.message}, exc.status)
        except Exception as exc:
            self.send_json({"detail": f"服务器出错：{exc}"}, 500)

    def start_novel(self, payload: dict) -> None:
        try:
            novel = novel_import.parse_input(payload)
        except (ValueError, UnicodeError) as exc:
            raise ApiError(400, str(exc)) from exc
        end = None
        choice = None
        selection = payload.get("selection")
        if selection is not None:
            snapshot = job_snapshot()
            pending = snapshot.get("result") or {}
            previous = snapshot.get("choice") or {}
            if (type(selection) is int and pending.get("state") == "choose_cutoff"
                    and pending["signature"] == novel.signature and 0 <= selection < len(pending["matches"])):
                end = pending["matches"][selection]["end"]
            elif type(selection) is int and previous.get("index") == selection and previous.get("signature") == novel.signature:
                end = previous["end"]
            else:
                raise ApiError(400, "截止点选项已失效，请用相同小说和条件重新定位。")
            choice = {"signature": novel.signature, "index": selection, "end": end}
        start_job("novel", "准备处理小说", lambda: run_novel(novel, end), choice=choice)
        self.send_json({"started": True})

    def update_library(self, path: str, payload: dict) -> None:
        with _job_lock:
            if _job["running"] or _chat_busy.locked():
                raise ApiError(409, "请等待导入、睡眠整理或聊天结束后再切换记忆库。")
            try:
                expected_id = memory_systems.current_id()
                header_id = self.headers.get("X-Memory-Library")
                if header_id and header_id != expected_id:
                    raise ApiError(409, "当前记忆库已变更，请刷新页面后重试。")
                if path == "/api/libraries":
                    state = memory_systems.change_library(expected_id, name=payload.get("name", ""))
                else:
                    state = memory_systems.change_library(expected_id, system_id=payload.get("id"))
            except ValueError as exc:
                raise ApiError(400, str(exc)) from exc
            except memory_systems.LibraryChanged as exc:
                raise ApiError(409, str(exc)) from exc
        self.send_json(state)

    def _lock_chat(self) -> None:
        if not _chat_busy.acquire(blocking=False):
            raise ApiError(409, "上一条回复还没结束，稍等。")

    def history_response(self) -> dict:
        view = chat.history_view()
        role = character_profile.current()
        view["now"] = role.cutoff if role.synthetic_time else role.story_time
        view["character"] = role.character
        return view

    def activate_chat(self, payload: dict) -> None:
        node_id = str(payload.get("id", "")).strip()
        if not node_id:
            raise ApiError(400, "缺少消息编号。")
        self._lock_chat()
        try:
            if not chat.activate(node_id):
                raise ApiError(404, "找不到这条消息。")
            self.send_json(self.history_response())
        finally:
            _chat_busy.release()

    def chat_stream(self, payload: dict) -> None:
        question = str(payload.get("question", "")).strip()
        if not question:
            raise ApiError(400, "消息不能为空。")

        self._lock_chat()
        try:
            state = chat.load_state()
            if "parent" in payload:
                parent = payload.get("parent")
                parent = str(parent).strip() if parent else None
                if parent is not None and parent not in state["nodes"]:
                    raise ApiError(400, "找不到要续接的消息。")
            else:
                parent = state.get("active")
            turns = chat.path_nodes(state, parent)
            self.stream_reply(turns, question, parent)
        finally:
            _chat_busy.release()

    def retry_stream(self, payload: dict) -> None:
        node_id = str(payload.get("id") or "").strip()
        self._lock_chat()
        try:
            state = chat.load_state()
            node = state["nodes"].get(node_id) if node_id else state["nodes"].get(state.get("active"))
            if node is None:
                raise ApiError(404, "找不到要重试的消息。")
            question = str(node.get("user", "")).strip()
            if not question:
                raise ApiError(400, "这条消息没有可重试的内容。")
            parent = node.get("parent")
            turns = chat.path_nodes(state, parent)
            self.stream_reply(turns, question, parent)
        finally:
            _chat_busy.release()

    def stream_reply(self, turns: list, question: str, parent) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def emit(event: dict) -> None:
            self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.flush()

        try:
            model, messages, note, recall = prepare_chat(turns, question)
            emit({"type": "note", "text": note})
            pieces = []
            for chunk in model.stream(messages):
                text = chunk.content if isinstance(chunk.content, str) else ""
                if text:
                    pieces.append(text)
                    emit({"type": "delta", "text": text})
            reply = "".join(pieces).strip()
            node = chat.append_turn(parent, question, reply, recall)
            emit({"type": "done", "reply": reply, "recall": recall, "id": node["id"]})
        except (BrokenPipeError, ConnectionResetError):
            pass  # 浏览器中途关掉页面，正常收场。
        except Exception as exc:
            try:
                emit({"type": "error", "message": str(exc)})
            except (BrokenPipeError, ConnectionResetError):
                pass


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"记忆小屋已启动：{url}  按 Ctrl+C 停止", flush=True)
    # 服务已在监听，稍等片刻后自动打开默认浏览器。
    opener = threading.Timer(0.8, webbrowser.open, args=(url,))
    opener.daemon = True
    opener.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
