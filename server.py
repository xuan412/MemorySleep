import json
import os
import re
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate

import chat
import config
import consolidate
import settings
import short_memory_store
import tools
import vector_store
from models import get_llm, structured_output
from schemas import MemoryRecord

PAGE_FILE = Path(__file__).resolve().parent / "webui.html"
HOST = "127.0.0.1"
PORT = 8000
MAX_JOB_LOG = 60

# 下面两个函数与 main.py 中的同名逻辑一致，复制过来是为了不改动原文件。
TIME_TAG = re.compile(r"^【(\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?)】\s*")


def split_segments(text: str) -> list:
    segments = []
    for piece in text.split(config.SEGMENT_SEPARATOR):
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
_job = {
    "kind": None, "running": False, "stage": "", "done": 0, "total": 0,
    "log": [], "error": None, "result": None,
}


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
        return json.loads(json.dumps(_job))


def start_job(kind: str, stage: str, target) -> None:
    with _job_lock:
        if _job["running"]:
            raise ApiError(409, "已有任务在运行，等它结束再来。")
        _job.update({
            "kind": kind, "running": True, "stage": stage, "done": 0, "total": 0,
            "log": [], "error": None, "result": None,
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

    threading.Thread(target=runner, daemon=True).start()


def run_ingest(events: list) -> dict:
    model = get_llm()
    prompt = ChatPromptTemplate.from_messages([
        ("system", config.SYSTEM_PROMPT),
        ("human", config.HUMAN_PROMPT),
    ])
    memory_chain = prompt | structured_output(model, MemoryRecord)
    job_update(total=len(events))
    imported = 0
    for number, (timestamp, information) in enumerate(events, start=1):
        job_update(stage=f"第 {number}/{len(events)} 条（{timestamp}）")
        job_log(f"片段 {number}｜{timestamp}｜{information[:40]}")
        old_hits = vector_store.search_similar(information, k=config.TOP_K)
        old_memories = [f"- {hit['summary']}" for hit in old_hits]
        record = memory_chain.invoke({
            "persona": config.PERSONA,
            "motivation": config.MOTIVATION,
            "scoring_rules": config.SCORING_RULES,
            "current_time": timestamp,
            "information": information,
            "old_memories": "\n".join(old_memories) or "（还没有想起相关的旧记忆）",
        })
        if record is None or not record.summary.strip():
            raise ValueError(f"模型没有为第 {number} 条返回有效记忆。")
        record.summary = record.summary.strip()
        record.raw_content = information
        record.timestamp = timestamp
        record.repeat_count = 1
        record.source = "event"
        short_memory_store.append_record(record)
        for hit in old_hits[:2]:
            job_log(f"想起旧记忆：{hit['summary'][:40]}（相似度 {hit['similarity']:.2f}）")
        job_log(f"已写入短期记忆：{record.summary[:50]}")
        imported += 1
        job_update(done=number)
    job_log("导入完成。可到「短期记忆」页点睡觉整理，把这些经历存进长期记忆。")
    return {"imported": imported, "short_count": len(short_memory_store.load_memory())}


def count_lines(path) -> int:
    try:
        with open(path, encoding="utf-8") as file:
            return sum(1 for _ in file)
    except FileNotFoundError:
        return 0


def read_sleep_entries(start_line: int) -> list:
    entries = []
    try:
        with open(config.SLEEP_LOG_FILE, encoding="utf-8") as file:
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


def run_sleep() -> dict:
    start_line = count_lines(config.SLEEP_LOG_FILE)
    consolidate.sleep()
    entries = read_sleep_entries(start_line)
    totals = {}
    for entry in entries:
        job_log(f"{entry.get('summary', '')[:40]}（{entry.get('score', 0):.0f} 分）｜{entry.get('reason', '')}")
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


def build_answer_messages(turns: list, question: str, memories: str) -> list:
    # 与 chat.py 的 answer() 内部一致，复制过来是为了支持流式输出且不改原文件。
    prompt = config.ANSWER_SYSTEM.format(
        now=config.NOW, persona=config.PERSONA, motivation=config.MOTIVATION, memories=memories,
    )
    messages = [SystemMessage(prompt)]
    first = max(0, len(turns) - config.HISTORY_TURNS)
    for turn in turns[first:]:
        messages.append(HumanMessage(turn["user"]))
        messages.append(AIMessage(turn["assistant"]))
    messages.append(HumanMessage(question))
    return messages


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
    messages = build_answer_messages(turns, question, memories)
    recall = {
        "long_ids": [record["id"] for record in current[0]],
        "short_ids": [record["id"] for record in current[1]],
    }
    return model, messages, note, recall


# ---------- 数据接口 ----------

def status_data() -> dict:
    return {
        "short_count": len(short_memory_store.load_memory()),
        "long_count": vector_store.memory_count(),
        "chat_turns": len(chat.load_history()),
        "now": config.NOW,
        "model": config.MODEL_NAME,
        "save_score": config.SAVE_SCORE,
    }


def settings_data() -> dict:
    data = settings.public()
    try:
        data["vector_count"] = vector_store.memory_count()
    except Exception:
        data["vector_count"] = 0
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
    return {"records": records, "count": len(records)}


def sleep_log(limit: int) -> dict:
    limit = max(1, min(limit, 1000))
    try:
        with open(config.SLEEP_LOG_FILE, encoding="utf-8") as file:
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
        length = int(self.headers.get("Content-Length") or 0)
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
            elif parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            elif parsed.path == "/api/status":
                self.send_json(status_data())
            elif parsed.path == "/api/settings":
                self.send_json(settings_data())
            elif parsed.path == "/api/chat/history":
                view = chat.history_view()
                view["now"] = config.NOW
                self.send_json(view)
            elif parsed.path == "/api/short":
                records = short_memory_store.load_memory()
                self.send_json({"records": records, "count": len(records)})
            elif parsed.path == "/api/long":
                self.send_json(long_list((query.get("q") or [""])[0].strip()))
            elif parsed.path == "/api/sleep-log":
                try:
                    limit = int((query.get("limit") or ["200"])[0])
                except ValueError:
                    limit = 200
                self.send_json(sleep_log(limit))
            elif parsed.path == "/api/job":
                self.send_json(job_snapshot())
            else:
                self.send_json({"detail": "没有这个接口。"}, 404)
        except ApiError as exc:
            self.send_json({"detail": exc.message}, exc.status)
        except Exception as exc:
            self.send_json({"detail": f"服务器出错：{exc}"}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            payload = self.read_json()
            if path == "/api/settings":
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

    def _lock_chat(self) -> None:
        if not _chat_busy.acquire(blocking=False):
            raise ApiError(409, "上一条回复还没结束，稍等。")

    def history_response(self) -> dict:
        view = chat.history_view()
        view["now"] = config.NOW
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
        finally:
            _chat_busy.release()


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"福贵记忆小屋已启动：{url}  按 Ctrl+C 停止", flush=True)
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
