"""把最近经历的事存进短期记忆 JSON。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from filelock import FileLock

import config
import memory_systems
from schemas import MemoryRecord


def _read_memory(path: Path) -> list:
    try:
        with open(path, encoding="utf-8") as file:
            records = json.load(file)
    except FileNotFoundError:
        return []

    if not isinstance(records, list):
        raise ValueError("短期记忆文件的最外层必须是列表。")
    return records


def _write_memory(path: Path, records: list) -> None:
    """先写完整的临时文件，再替换原文件。"""
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False,
    ) as file:
        temporary_path = Path(file.name)
        try:
            json.dump(records, file, ensure_ascii=False, indent=2)
            file.close()
            os.replace(temporary_path, path)
        finally:
            file.close()
            temporary_path.unlink(missing_ok=True)


def load_memory() -> list:
    path = memory_systems.data_path(config.SHORT_MEMORY_FILE)
    with FileLock(f"{path}.lock"):
        records = _read_memory(path)
        changed = False
        for record in records:
            # 兼容以前没有编号的短期记忆。
            if isinstance(record, dict) and record.get("summary") and not record.get("id"):
                record["id"] = uuid4().hex
                changed = True
        if changed:
            _write_memory(path, records)
        return records


def save_memory(memories: list) -> None:
    path = memory_systems.data_path(config.SHORT_MEMORY_FILE)
    with FileLock(f"{path}.lock"):
        _write_memory(path, memories)


def append_record(record: MemoryRecord) -> dict:
    item = record.model_dump()
    item["id"] = uuid4().hex
    path = memory_systems.data_path(config.SHORT_MEMORY_FILE)
    with FileLock(f"{path}.lock"):
        memories = _read_memory(path)
        memories.append(item)
        _write_memory(path, memories)
    return item


def remove_records(processed_ids: set) -> None:
    """删除本次处理过的记忆，保留整理开始后新写入的记录。"""
    if not processed_ids:
        return
    path = memory_systems.data_path(config.SHORT_MEMORY_FILE)
    with FileLock(f"{path}.lock"):
        remaining = []
        for record in _read_memory(path):
            if isinstance(record, dict) and record.get("id") in processed_ids:
                continue
            remaining.append(record)
        _write_memory(path, remaining)
