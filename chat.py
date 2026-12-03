"""终端对话。聊天记录支持重试和分支。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

import config
import character_profile
import memory_systems
import tools
from models import get_llm

STATE_VERSION = 2


def _empty_state() -> dict:
    return {"version": STATE_VERSION, "seq": 0, "active": None, "nodes": {}}


def _migrate(turns: list) -> dict:
    """把旧的扁平列表迁移成一条链。"""
    state = _empty_state()
    parent = None
    for turn in turns:
        if not isinstance(turn, dict):
            continue
        state["seq"] += 1
        node = {
            "id": uuid4().hex,
            "parent": parent,
            "seq": state["seq"],
            "user": turn.get("user", ""),
            "assistant": turn.get("assistant", ""),
            "time": turn.get("time", ""),
            "recall": turn.get("recall", {}),
        }
        state["nodes"][node["id"]] = node
        parent = node["id"]
    state["active"] = parent
    return state


def _read_state() -> tuple:
    try:
        with open(memory_systems.data_path(config.CHAT_HISTORY_FILE), encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        return _empty_state(), False

    if isinstance(data, list):
        return _migrate(data), True
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), dict):
        raise ValueError("聊天历史文件格式不对。")
    data.setdefault("version", STATE_VERSION)
    data.setdefault("seq", len(data["nodes"]))
    data.setdefault("active", None)
    return data, False


def _write_state(state: dict) -> None:
    target = memory_systems.data_path(config.CHAT_HISTORY_FILE)
    with NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(state, file, ensure_ascii=False, indent=2)
            file.close()
            os.replace(temporary, target)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def load_state() -> dict:
    state, migrated = _read_state()
    if _normalize_active(state):
        migrated = True
    if migrated:
        _write_state(state)
    return state


def path_nodes(state: dict, node_id) -> list:
    nodes = state["nodes"]
    path = []
    seen = set()
    while node_id and node_id not in seen:
        node = nodes.get(node_id)
        if node is None:
            break
        seen.add(node_id)
        path.append(node)
        node_id = node.get("parent")
    path.reverse()
    return path


def load_history() -> list:
    state = load_state()
    return path_nodes(state, state.get("active"))


def _children(state: dict, parent) -> list:
    items = [node for node in state["nodes"].values() if node.get("parent") == parent]
    return sorted(items, key=lambda node: node.get("seq", 0))


def _branch_tip(state: dict, node_id: str) -> str:
    """沿分支一直走到最后一个节点，切换分支时显示后续全部内容。"""
    current = node_id
    seen = set()
    while current and current not in seen:
        seen.add(current)
        children = _children(state, current)
        if not children:
            break
        current = children[-1]["id"]
    return current


def _normalize_active(state: dict) -> bool:
    """旧状态可能停在中间节点或根节点，读入时落到当前分支末端。"""
    nodes = state["nodes"]
    active = state.get("active")
    if active in nodes:
        active = _branch_tip(state, active)
    else:
        roots = _children(state, None)
        active = _branch_tip(state, roots[-1]["id"]) if roots else None
    if state.get("active") == active:
        return False
    state["active"] = active
    return True


def history_view() -> dict:
    state = load_state()
    path = path_nodes(state, state.get("active"))
    turns = []
    for node in path:
        siblings = _children(state, node.get("parent"))
        sibling_ids = [item["id"] for item in siblings]
        turns.append({
            **node,
            "sibling_index": sibling_ids.index(node["id"]) + 1,
            "sibling_count": len(sibling_ids),
            "sibling_ids": sibling_ids,
        })
    return {
        "turns": turns,
        "active": state.get("active"),
    }


def append_turn(parent, user: str, assistant: str, recall=None) -> dict:
    state = load_state()
    if parent is not None and parent not in state["nodes"]:
        raise ValueError("找不到要续接的消息。")
    state["seq"] += 1
    node = {
        "id": uuid4().hex,
        "parent": parent,
        "seq": state["seq"],
        "user": user,
        "assistant": assistant,
        "time": character_profile.current().story_time,
        "recall": recall or {},
    }
    state["nodes"][node["id"]] = node
    state["active"] = node["id"]
    _write_state(state)
    return node


def activate(node_id: str) -> bool:
    state = load_state()
    if node_id not in state["nodes"]:
        return False
    state["active"] = _branch_tip(state, node_id)
    _write_state(state)
    return True


def get_node(node_id: str):
    return load_state()["nodes"].get(node_id)


def active_node():
    state = load_state()
    return state["nodes"].get(state.get("active"))


def clear_history() -> None:
    _write_state(_empty_state())


def format_memories(current: tuple, recent: tuple) -> str:
    lines = []
    seen = set()
    for title, records in (
        ("本轮长期记忆", current[0]),
        ("本轮短期记忆", current[1]),
        ("前几轮查到的长期记忆", recent[0]),
        ("前几轮查到的短期记忆", recent[1]),
    ):
        texts = []
        for record in records:
            if record["id"] not in seen:
                texts.append(f"- {record['text']}")
                seen.add(record["id"])
        if texts:
            lines.append(f"【{title}】")
            lines.extend(texts)
    return "\n".join(lines) or "（没有查到记忆）"


def build_answer_messages(turns: list, question: str, memories: str) -> list:
    prompt = character_profile.answer_prompt(character_profile.current(), memories)
    messages = [SystemMessage(prompt)]
    first = max(0, len(turns) - config.HISTORY_TURNS)
    for turn in turns[first:]:
        messages.append(HumanMessage(turn["user"]))
        messages.append(AIMessage(turn["assistant"]))
    messages.append(HumanMessage(question))
    return messages


def answer(model, turns: list, question: str, memories: str) -> str:
    return model.invoke(build_answer_messages(turns, question, memories)).content.strip()


def chat_once(turns: list, question: str, model=None) -> tuple:
    if model is None:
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

    memories = format_memories(current, recent)
    reply = answer(model, turns, question, memories)
    recall = {
        "long_ids": [record["id"] for record in current[0]],
        "short_ids": [record["id"] for record in current[1]],
    }
    return note, reply, recall


@memory_systems.in_active_system
def main() -> None:
    if not memory_systems.current_id():
        print("请先新建记忆库。")
        return
    turns = load_history()
    role = character_profile.current()
    label = role.character or "助手"
    time_label = role.cutoff if role.synthetic_time else role.story_time
    print(f"{label} · {time_label}。输入 exit 结束。")
    model = None

    while True:
        try:
            question = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n对话已结束。")
            break

        if not question:
            continue
        if question.lower() in {"exit", "quit", "退出", "再见", "拜拜"}:
            print("对话已结束。")
            break

        if model is None:
            model = get_llm()
        note, reply, recall = chat_once(turns, question, model)
        parent = turns[-1]["id"] if turns else None
        node = append_turn(parent, question, reply, recall)
        turns.append(node)
        print(f"  {note}")
        print(f"{label}：{reply}")


if __name__ == "__main__":
    main()
