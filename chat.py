"""在终端与福贵聊天，保留对话和最近检索结果的引用。"""

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

import config
import tools
from models import get_llm


def load_history() -> list:
    try:
        with open(config.CHAT_HISTORY_FILE, encoding="utf-8") as file:
            turns = json.load(file)
    except FileNotFoundError:
        return []

    if not isinstance(turns, list):
        raise ValueError("聊天历史文件的最外层必须是列表。")
    return turns


def save_history(turns: list) -> None:
    first = max(0, len(turns) - config.HISTORY_TURNS)
    with open(config.CHAT_HISTORY_FILE, "w", encoding="utf-8") as file:
        json.dump(turns[first:], file, ensure_ascii=False, indent=2)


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


def answer(model, turns: list, question: str, memories: str) -> str:
    prompt = config.ANSWER_SYSTEM.format(
        now=config.NOW, persona=config.PERSONA, motivation=config.MOTIVATION, memories=memories,
    )
    messages = [SystemMessage(prompt)]
    first = max(0, len(turns) - config.HISTORY_TURNS)
    for turn in turns[first:]:
        messages.append(HumanMessage(turn["user"]))
        messages.append(AIMessage(turn["assistant"]))
    messages.append(HumanMessage(question))
    return model.invoke(messages).content.strip()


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


def main() -> None:
    turns = load_history()
    print(f"福贵蹲在村口。现在是 {config.NOW}。输入 exit 结束。")
    model = None

    while True:
        try:
            question = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n福贵：走了啊。")
            break

        if not question:
            continue
        if question.lower() in {"exit", "quit", "退出", "再见", "拜拜"}:
            print("福贵：慢走。")
            break

        if model is None:
            model = get_llm()
        note, reply, recall = chat_once(turns, question, model)
        turns.append({
            "time": config.NOW, "user": question, "assistant": reply, "recall": recall,
        })
        save_history(turns)
        print(f"  {note}")
        print(f"福贵：{reply}")


if __name__ == "__main__":
    main()
