"""聊天的检索规划、记忆检索和时间工具。"""

from datetime import datetime

from langchain_core.messages import SystemMessage
from langchain_core.tools import tool
from pydantic import BaseModel, Field

import config
import character_profile
import short_memory_store
import vector_store
from models import structured_output


class RecallPlan(BaseModel):
    """决定本轮是否查记忆，给出搜索词以及可选时间段。"""

    need: bool
    queries: list[str] = Field(default_factory=list)
    start_time: str = Field(default="", description="起始日，YYYY-MM-DD，无限制时为空")
    end_time: str = Field(default="", description="结束日，YYYY-MM-DD，无限制时为空")


def plan_retrieval(model, turns: list, question: str) -> RecallPlan:
    role = character_profile.current()
    lines = []
    first = max(0, len(turns) - config.PLAN_HISTORY_TURNS)
    for turn in turns[first:]:
        lines.append(f"用户：{turn['user']}\n{role.character or '助手'}：{turn['assistant']}")
    prompt = config.PLAN_PROMPT.format(
        character=role.character or "通用助手",
        now=role.story_time if not role.synthetic_time else role.cutoff,
        history="\n".join(lines) or "暂无对话",
        question=question,
        max_queries=config.MAX_RECALL_QUERIES,
    )
    if role.synthetic_time:
        prompt += "\n原著时间无法确定，检索时只用关键词，不生成日期过滤条件。"
    plan = structured_output(model, RecallPlan).invoke([SystemMessage(prompt)])
    if plan is None:
        raise ValueError("聊天模型没有按要求返回检索计划。")

    queries = []
    for query in plan.queries:
        query = query.strip()
        if query and query not in queries:
            queries.append(query)
    plan.queries = queries[:config.MAX_RECALL_QUERIES]
    plan.start_time = "" if role.synthetic_time else plan.start_time.strip().replace("T", " ")
    plan.end_time = "" if role.synthetic_time else plan.end_time.strip().replace("T", " ")
    return plan


def in_range(timestamp: str, start: str, end: str) -> bool:
    timestamp = (timestamp or "").replace("T", " ")
    if not timestamp:
        return False
    if start and timestamp[:len(start)] < start:
        return False
    if end and timestamp[:len(end)] > end:
        return False
    return True


def freshness(timestamp: str) -> float:
    try:
        then = datetime.fromisoformat(timestamp[:10])
        now = datetime.fromisoformat(character_profile.current().story_time[:10])
    except (ValueError, TypeError):
        return 0.0
    days = max((now - then).days, 0)
    return 1 / (1 + days / config.FRESHNESS_DAYS)


def display_memory(memory: dict, plan=None):
    occurrences = vector_store.memory_occurrences(memory)
    if plan and (plan.start_time or plan.end_time):
        occurrences = [
            item for item in occurrences
            if in_range(item["timestamp"], plan.start_time, plan.end_time)
        ]
    if not occurrences:
        return None

    lines = []
    for item in occurrences:
        line = f"{item['timestamp'] or '?'}｜{item['summary']}"
        if line not in lines:
            lines.append(line)
    return {
        "id": memory["id"],
        "text": "\n".join(lines),
        "timestamp": max(item["timestamp"] for item in occurrences),
    }


def event_records() -> list:
    records = []
    for record in short_memory_store.load_memory():
        if not isinstance(record, dict) or not record.get("summary"):
            continue
        # 旧版本曾把闲聊写入短期记忆，检索时只取经历。
        if record.get("source") != "chat":
            records.append(record)
    return records


def display_short(record: dict) -> dict:
    timestamp = record.get("timestamp", "")
    return {
        "id": record["id"],
        "text": f"{timestamp or '?'}｜{record['summary']}",
        "timestamp": timestamp,
    }


def search_memories(plan: RecallPlan, used: set) -> tuple:
    has_time = bool(plan.start_time or plan.end_time)
    matches = {}
    for query in plan.queries:
        for hit in vector_store.search_similar(query, k=config.SEARCH_PER_QUERY):
            record = display_memory(hit, plan)
            if record is None:
                continue
            score = hit["similarity"] * config.SIMILARITY_WEIGHT
            score += freshness(record["timestamp"]) * config.FRESHNESS_WEIGHT
            old = matches.get(record["id"])
            if old is None or score > old["rank"]:
                record["rank"] = score
                matches[record["id"]] = record

    if has_time and not matches:
        for memory in vector_store.all_memories():
            record = display_memory(memory, plan)
            if record is not None:
                record["rank"] = freshness(record["timestamp"])
                matches[record["id"]] = record

    records = sorted(matches.values(), key=lambda record: record["rank"], reverse=True)
    unused = [record for record in records if record["id"] not in used]
    if len(unused) >= config.MIN_UNUSED_HITS:
        records = unused

    short_records = []
    for record in reversed(event_records()):
        if has_time and not in_range(record.get("timestamp", ""), plan.start_time, plan.end_time):
            continue
        short_records.append(display_short(record))
    return records[:config.TOP_K], short_records[:config.TOP_K]


def recent_recall(turns: list) -> tuple:
    """重新读取历史检索命中的记忆，清库后历史引用自动失效。"""
    long_ids = []
    short_ids = []
    first = max(0, len(turns) - config.RECENT_RECALL_TURNS)
    for turn in reversed(turns[first:]):
        recall = turn.get("recall", {})
        long_ids.extend(recall.get("long_ids", turn.get("used", [])))
        short_ids.extend(recall.get("short_ids", []))

    long_records = {}
    for memory in vector_store.all_memories(list(dict.fromkeys(long_ids))):
        long_records[memory["id"]] = display_memory(memory)
    short_records = {}
    if short_ids:
        for record in event_records():
            short_records[record["id"]] = display_short(record)

    previous_long = [long_records[key] for key in dict.fromkeys(long_ids) if key in long_records]
    previous_short = [short_records[key] for key in dict.fromkeys(short_ids) if key in short_records]
    return previous_long, previous_short


@tool
def get_current_time() -> str:
    """获取系统当前日期和时间，格式为 YYYY-MM-DD HH:MM:SS。"""
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def ask_model_for_time(model) -> str:
    message = model.bind_tools([get_current_time]).invoke(config.TIME_TOOL_PROMPT)
    for call in message.tool_calls:
        if call["name"] == get_current_time.name:
            return get_current_time.invoke(call["args"])
    return get_current_time.invoke({})
