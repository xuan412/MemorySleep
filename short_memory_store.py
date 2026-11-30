"""把最近经历的事存进短期记忆 JSON。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from filelock import FileLock

from config import SHORT_MEMORY_FILE as MEMORY_FILE
from schemas import MemoryRecord


def _read_memory() -> list:
    try:
        with open(MEMORY_FILE, encoding="utf-8") as file:
            records = json.load(file)
    except FileNotFoundError:
        return []

    if not isinstance(records, list):
        raise ValueError("短期记忆文件的最外层必须是列表。")
    return records


def _write_memory(records: list) -> None:
    """先写完整的临时文件，再替换原文件。"""
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=Path(MEMORY_FILE).parent, delete=False,
    ) as file:
        temporary_path = Path(file.name)
        try:
            json.dump(records, file, ensure_ascii=False, indent=2)
            file.close()
            os.replace(temporary_path, MEMORY_FILE)
        finally:
            file.close()
            temporary_path.unlink(missing_ok=True)


def load_memory() -> list:
    with FileLock(f"{MEMORY_FILE}.lock"):
        records = _read_memory()
        changed = False
        for record in records:
            # 兼容以前没有编号的短期记忆。
            if isinstance(record, dict) and record.get("summary") and not record.get("id"):
                record["id"] = uuid4().hex
                changed = True
        if changed:
            _write_memory(records)
        return records


def save_memory(memories: list) -> None:
    with FileLock(f"{MEMORY_FILE}.lock"):
        _write_memory(memories)


def append_record(record: MemoryRecord) -> dict:
    item = record.model_dump()
    item["id"] = uuid4().hex
    with FileLock(f"{MEMORY_FILE}.lock"):
        memories = _read_memory()
        memories.append(item)
        _write_memory(memories)
    return item


def remove_records(processed_ids: set) -> None:
    """删除本次处理过的记忆，保留整理开始后新写入的记录。"""
    if not processed_ids:
        return
    with FileLock(f"{MEMORY_FILE}.lock"):
        remaining = []
        for record in _read_memory():
            if isinstance(record, dict) and record.get("id") in processed_ids:
                continue
            remaining.append(record)
        _write_memory(remaining)
