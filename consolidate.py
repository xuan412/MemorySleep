"""按巩固分整理短期记忆，把相似的长期记忆合并。"""

import json
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

import config
import memory_systems
import short_memory_store
import vector_store


def promote_score(record: dict) -> float:
    score = 0.0
    for field, weight in config.SCORE_WEIGHTS.items():
        if field == "repeat":
            repetitions = min(record.get("repeat_count", 1), config.REPEAT_COUNT_CAP)
            score += weight * repetitions * config.REPEAT_POINTS
        else:
            score += weight * record.get(field, 0)
    return score


def write_log(record: dict, score: float, decision: str, reason: str) -> dict:
    entry = {
        "id": record["id"],
        "summary": record["summary"],
        "score": score,
        "decision": decision,
        "reason": reason,
        "time": datetime.now().isoformat(sep=" ", timespec="seconds"),
    }
    with open(memory_systems.data_path(config.SLEEP_LOG_FILE), "a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


@memory_systems.in_active_system
def sleep(on_progress=None, *, record_ids=None, retain_all=False) -> None:
    with vector_store.write_lock():
        pending = short_memory_store.load_memory()
        memories = [record for record in pending if isinstance(record, dict) and record.get("summary")]
        if record_ids is not None:
            memories = [record for record in memories if record["id"] in record_ids]
        if on_progress is not None:
            on_progress(0, len(memories))
        skipped = sum(1 for record in pending if not isinstance(record, dict) or not record.get("summary"))
        if skipped:
            print(f"跳过 {skipped} 条缺少摘要的记录，原记录仍保留在短期库。")
        if not memories:
            print("没有可整理的短期记忆。")
            return

        # 中途退出时，已写进长期库的记录可以通过原编号识别。
        applied = set()
        for memory in vector_store.all_memories():
            for item in vector_store.memory_occurrences(memory):
                applied.add(item["id"])

        print(f"待整理的短期记忆有 {len(memories)} 条。")
        totals = {"save": 0, "merge": 0, "forget": 0, "already_saved": 0}
        processed = set()
        try:
            for record in memories:
                memory_id = record["id"]
                summary = record["summary"]
                score = promote_score(record)
                if memory_id in applied:
                    decision, reason = "already_saved", "长期库已有这条短期记忆"
                elif not retain_all and score < config.SAVE_SCORE:
                    decision, reason = "forget", f"巩固分低于 {config.SAVE_SCORE}"
                else:
                    hit = vector_store.find_repeat(summary)
                    if hit:
                        vector_store.merge_memory(hit, record)
                        decision, reason = "merge", f"已合并到长期记忆 {hit['id']}"
                    else:
                        metadata = dict(record)
                        del metadata["summary"]
                        del metadata["id"]
                        vector_store.save_memory(summary, metadata, memory_id)
                        decision, reason = "save", ("已批量归档" if retain_all else "巩固分达标，已存入长期记忆")
                    applied.add(memory_id)

                entry = write_log(record, score, decision, reason)
                processed.add(memory_id)
                totals[decision] += 1
                if on_progress is not None:
                    on_progress(len(processed), len(memories), entry)
                print(f"{summary[:30]}（{score:.0f} 分）｜{reason}")
        finally:
            short_memory_store.remove_records(processed)

        print(
            f"整理完成。新增 {totals['save']} 条，合并 {totals['merge']} 条，"
            f"遗忘 {totals['forget']} 条，恢复已入库 {totals['already_saved']} 条。"
        )


def sleep_full_batches(on_progress=None) -> None:
    if config.SLEEP_EVERY <= 0:
        return
    state = memory_systems.data_path(Path("auto-consolidation.json"))
    with FileLock(str(state) + ".lock"):
        while True:
            if state.is_file():
                record_ids = json.loads(state.read_text(encoding="utf-8"))
            else:
                candidates = [
                    record["id"] for record in short_memory_store.load_memory()
                    if isinstance(record, dict) and record.get("summary")
                ]
                if len(candidates) < config.SLEEP_EVERY:
                    return
                record_ids = candidates[:config.SLEEP_EVERY]
                with NamedTemporaryFile("w", encoding="utf-8", dir=state.parent, delete=False) as file:
                    temporary = Path(file.name)
                    try:
                        json.dump(record_ids, file)
                        file.close()
                        temporary.replace(state)
                    finally:
                        file.close()
                        temporary.unlink(missing_ok=True)
            sleep(on_progress=on_progress, record_ids=set(record_ids), retain_all=True)
            state.unlink()


if __name__ == "__main__":
    if memory_systems.current_id():
        sleep()
    else:
        print("请先新建记忆库。")
