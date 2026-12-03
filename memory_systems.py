"""保存记忆库列表，并为一次请求或命令固定使用的记忆库。"""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from filelock import FileLock

import config

DEFAULT_ID = "default"
_current_id = ContextVar("memory_system_id", default=None)


def _empty_state() -> dict:
    legacy = any(path.exists() for path in (
        config.SHORT_MEMORY_FILE, config.CHAT_HISTORY_FILE,
        config.SLEEP_LOG_FILE, config.VECTOR_DB_DIR / "chroma.sqlite3",
    ))
    return {
        "active_id": None,
        "libraries": [{"id": DEFAULT_ID, "name": "旧记忆库"}] if legacy else [],
    }


def _read_state(root) -> dict:
    path = root / "libraries.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty_state()


def library_state() -> dict:
    root = config.MEMORY_SYSTEMS_DIR
    if not root.is_dir():
        return _empty_state()
    with FileLock(str(root / "libraries.lock")):
        return _read_state(root)


def current_id() -> str:
    return _current_id.get() or library_state()["active_id"]


def in_active_system(function):
    @wraps(function)
    def run(*args, **kwargs):
        token = _current_id.set(current_id())
        try:
            return function(*args, **kwargs)
        finally:
            _current_id.reset(token)

    return run


@contextmanager
def use_system(system_id):
    token = _current_id.set(system_id)
    try:
        yield
    finally:
        _current_id.reset(token)


def data_path(legacy_path, system_id=None):
    system_id = system_id or current_id()
    if not system_id:
        raise ValueError("请先新建或选择记忆库。")
    if system_id == DEFAULT_ID:
        return legacy_path
    return config.MEMORY_SYSTEMS_DIR / system_id / legacy_path.name


class LibraryChanged(Exception):
    pass


def _save_state(root, state):
    with NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(state, file, ensure_ascii=False, indent=2)
            file.close()
            temporary.replace(root / "libraries.json")
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def publish_library(system_id, name):
    root = config.MEMORY_SYSTEMS_DIR
    with FileLock(str(root / "libraries.lock")):
        state = _read_state(root)
        libraries = state["libraries"]
        for library in libraries:
            if library["id"] == system_id:
                return library
        existing = {library["name"].casefold() for library in libraries}
        base = name[:55]
        name = base
        number = 2
        while name.casefold() in existing:
            name = f"{base} ({number})"
            number += 1
        library = {"id": system_id, "name": name}
        libraries.append(library)
        _save_state(root, state)
        return library


def change_library(expected_id, *, name=None, system_id=None) -> dict:
    root = config.MEMORY_SYSTEMS_DIR
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root / "libraries.lock")):
        state = _read_state(root)
        if expected_id != state["active_id"]:
            raise LibraryChanged("当前记忆库已变更，请刷新页面后重试。")
        libraries = state["libraries"]
        if name is not None:
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
                raise ValueError("请输入 1 到 60 个字符的记忆库名称。")
            name = name.strip()
            if any(library["name"].casefold() == name.casefold() for library in libraries):
                raise ValueError("已存在同名记忆库。")
            system_id = uuid4().hex
            (root / system_id).mkdir()
            libraries.append({"id": system_id, "name": name})
        elif not any(library["id"] == system_id for library in libraries):
            raise ValueError("找不到这个记忆库。")

        state["active_id"] = system_id
        _save_state(root, state)
        return state
