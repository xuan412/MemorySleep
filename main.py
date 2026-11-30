"""导入经历，或从终端管理短期记忆和长期向量库。"""

import argparse
import re
from pathlib import Path

from langchain_core.prompts import ChatPromptTemplate

import config
import consolidate
import short_memory_store
import vector_store
from models import get_llm, structured_output
from schemas import MemoryRecord

# 每段经历开头的故事时间，例如【1946-02-15 03:00】。
TIME_TAG = re.compile(r"^【(\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?)】\s*")


def read_and_split(path) -> list:
    text = Path(path).read_text(encoding="utf-8-sig")
    segments = []
    for piece in text.split(config.SEGMENT_SEPARATOR):
        piece = piece.strip()
        if piece:
            segments.append(piece)
    return segments


def take_a_nap(done: int, total: int) -> None:
    print(f"\n已处理 {done}/{total} 条，按 Enter 开始睡觉。")
    try:
        input()
    except EOFError:
        print("开始整理记忆。")
    consolidate.sleep()


def process_file(path, model=None) -> list:
    segments = read_and_split(path)
    events = []
    for number, segment in enumerate(segments, start=1):
        match = TIME_TAG.match(segment)
        if not match:
            raise ValueError(f"第 {number} 段开头缺少时间标记，例如【1946-03-09 10:30】。")
        information = segment[match.end():].strip()
        if not information:
            raise ValueError(f"第 {number} 段缺少正文。")
        events.append((match.group(1), information))

    if not events:
        return []

    if model is None:
        model = get_llm()
    prompt = ChatPromptTemplate.from_messages([
        ("system", config.SYSTEM_PROMPT),
        ("human", config.HUMAN_PROMPT),
    ])
    memory_chain = prompt | structured_output(model, MemoryRecord)

    results = []
    for number, (timestamp, information) in enumerate(events, start=1):
        print(f"\n片段 {number}（{timestamp}）｜{information[:40]}")
        old_hits = vector_store.search_similar(information, k=config.TOP_K)
        old_memories = []
        for hit in old_hits:
            old_memories.append(f"- {hit['summary']}")
            print(f"想起旧记忆：{hit['summary']}（相似度 {hit['similarity']:.2f}）")

        record = memory_chain.invoke({
            "persona": config.PERSONA,
            "motivation": config.MOTIVATION,
            "scoring_rules": config.SCORING_RULES,
            "current_time": timestamp,
            "information": information,
            "old_memories": "\n".join(old_memories) or "（还没有想起相关的旧记忆）",
        })
        if record is None or not record.summary.strip():
            raise ValueError(f"模型没有为第 {number} 段返回有效记忆。")

        record.summary = record.summary.strip()
        record.raw_content = information
        record.timestamp = timestamp
        record.repeat_count = 1
        record.source = "event"
        short_memory_store.append_record(record)
        results.append(record)
        print(f"已写入短期记忆：{record.summary}")

        if config.SLEEP_EVERY > 0 and number % config.SLEEP_EVERY == 0:
            take_a_nap(number, len(events))

    return results


def show_short_memory() -> None:
    records = short_memory_store.load_memory()
    if not records:
        print("短期记忆为空。")
        return
    for number, record in enumerate(records, start=1):
        if not isinstance(record, dict) or not record.get("summary"):
            print(f"{number}. （缺少摘要）")
            continue
        print(f"{number}. {record.get('timestamp', '?')}｜{record['summary']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    ingest = commands.add_parser("ingest", help="从文本追加经历到短期记忆")
    ingest.add_argument("path", nargs="?", type=Path, default=config.DEFAULT_INPUT)
    commands.add_parser("short", help="查看短期记忆")
    commands.add_parser("status", help="查看短期和长期记忆的条数")
    commands.add_parser("sleep", help="整理短期记忆")
    clear = commands.add_parser("clear-long", help="清空长期向量库")
    clear.add_argument("--yes", action="store_true", help="确认清空，跳过交互确认")
    args = parser.parse_args()

    if args.command == "status":
        short_count = len(short_memory_store.load_memory())
        print(f"短期记忆 {short_count} 条，长期记忆 {vector_store.memory_count()} 条。")
    elif args.command == "short":
        show_short_memory()
    elif args.command == "sleep":
        consolidate.sleep()
    elif args.command == "clear-long":
        if not args.yes:
            try:
                confirmation = input("清空长期向量库无法撤销。输入 yes 确认：")
            except EOFError:
                confirmation = ""
            if confirmation.strip().lower() != "yes":
                print("已取消清空。")
                return
        deleted = vector_store.clear_memories()
        print(f"长期向量库已清空，共删除 {deleted} 条。")
    else:
        path = args.path if args.command == "ingest" else config.DEFAULT_INPUT
        print(f"开始读取 {path}")
        process_file(path)


if __name__ == "__main__":
    main()
