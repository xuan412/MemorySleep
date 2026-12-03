"""导入经历，或从终端管理短期记忆和长期向量库。"""

import argparse
from pathlib import Path


import config
import memory_systems
import consolidate
import short_memory_store
import vector_store
import server


def process_file(path, model=None) -> dict:
    text = Path(path).read_text(encoding="utf-8-sig")
    events = server.parse_events(server.split_segments(text))
    result = server.run_ingest(events, model=model, log=print)
    print(f"导入 {result['imported']} 条，当前短期记忆 {result['short_count']} 条。")
    return result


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


@memory_systems.in_active_system
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    create = commands.add_parser('create-library', help='创建记忆库')
    create.add_argument('name')
    ingest = commands.add_parser("ingest", help="从文本追加经历到短期记忆")
    ingest.add_argument("path", nargs="?", type=Path)
    commands.add_parser("short", help="查看短期记忆")
    commands.add_parser("status", help="查看短期和长期记忆的条数")
    commands.add_parser("sleep", help="整理短期记忆")
    clear = commands.add_parser("clear-long", help="清空长期向量库")
    clear.add_argument("--yes", action="store_true", help="确认清空，跳过交互确认")
    args = parser.parse_args()
    if args.command == "create-library":
        memory_systems.change_library(memory_systems.current_id(), name=args.name)
        print(f"已创建记忆库：{args.name.strip()}")
        return
    if not memory_systems.current_id():
        parser.error("请先运行 create-library 创建记忆库。")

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
        path = getattr(args, "path", None) or memory_systems.data_path(config.DEFAULT_INPUT)
        if not path.is_file():
            parser.error("请指定要导入的 TXT 文件。")
        print(f"开始读取 {path}")
        process_file(path)


if __name__ == "__main__":
    main()
