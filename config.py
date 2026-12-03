"""项目参数、文件位置、模型配置和提示词。"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent  # 以此文件所在目录为基准，从其他目录启动也能找对文件。
ENV_FILE = PROJECT_DIR / ".env"
MEMORY_SYSTEMS_DIR = PROJECT_DIR / "memory_systems"
load_dotenv(ENV_FILE)  # 已设置的环境变量优先，其余从项目的 .env 读取。

# httpx 解析不了 NO_PROXY 里的 [::1] 写法，会抛 Invalid port，去掉方括号。
_no_proxy = os.getenv("NO_PROXY")
if _no_proxy and "[" in _no_proxy:
    os.environ["NO_PROXY"] = _no_proxy.replace("[", "").replace("]", "")
    os.environ["no_proxy"] = os.environ["NO_PROXY"]

# 模型服务配置。密钥从环境变量或 .env 读取。
MODEL_TEMPERATURE = 0.2  # 调低可以减少回答和打分的随机性。
STRUCTURED_OUTPUT_METHOD = "function_calling"  # 通过工具调用返回可校验的结构化字段。
STRUCTURED_TOOL_CHOICE = None  # 由提示词请求调用工具，兼容不支持强制工具选择的模型。


def _apply_model_env() -> None:
    global MODEL_NAME, API_KEY, BASE_URL
    global EMBEDDING_MODEL, EMBEDDING_API_KEY, EMBEDDING_BASE_URL
    MODEL_NAME = os.getenv("MODEL_NAME")  # 负责编码、规划检索和回答的聊天模型。
    API_KEY = os.getenv("API_KEY")  # 聊天服务的密钥。
    BASE_URL = os.getenv("BASE_URL")  # 聊天服务的 OpenAI 兼容接口地址。
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL")  # 更换向量模型后，旧库需要用新模型重新生成向量。
    EMBEDDING_API_KEY = os.getenv("EMBEDDING_API_KEY")  # 向量服务的密钥。
    EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL")  # 向量服务的 OpenAI 兼容接口地址。


_apply_model_env()


def reload() -> None:
    """网页设置保存后重新读取 .env，让新配置立即生效。"""
    load_dotenv(ENV_FILE, override=True)
    _apply_model_env()

# 项目数据位置
DEFAULT_INPUT = PROJECT_DIR / "information.txt"  # 默认导入的经历文本。
SHORT_MEMORY_FILE = PROJECT_DIR / "short_term_memory.json"  # 等待睡眠整理的经历。
CHAT_HISTORY_FILE = PROJECT_DIR / "chat_history.json"  # 聊天轮次和检索命中的记忆编号。
SLEEP_LOG_FILE = PROJECT_DIR / "sleep_log.jsonl"  # 每条经历的整理结果，每行一个 JSON 对象。
VECTOR_DB_DIR = PROJECT_DIR / "chroma_db"  # Chroma 数据的保存目录。
VECTOR_COLLECTION = "long_term_memory"  # Chroma 中保存长期记忆的集合名。
# 相似度用 1 - 余弦距离计算，沿用已有库的距离类型。
VECTOR_DISTANCE = "cosine"
VECTOR_CLEAR_BATCH_SIZE = 500  # 执行清库命令时每批删除的条数。

# 输入和睡眠
SEGMENT_SEPARATOR = "###"  # 导入文本中两段经历之间的分隔符。
SLEEP_EVERY = 10  # 每累计十条短期记忆，自动整理一批。
# 各项归一到 0～100 后加权求和。建议保持权重总和为 1，方便理解存入线。
SCORE_WEIGHTS = {
    "emotional_impact": 0.35,  # 经历引发的情绪强度。
    "motivation_match": 0.25,  # 与角色当前目标的关联程度。
    "interest_score": 0.20,  # 与角色个人爱好的关联程度。
    "anomaly": 0.10,  # 经历偏离角色常识的程度。
    "repeat": 0.10,  # 重复次数折算后的分数权重。
}
SAVE_SCORE = 50  # 达到这条线的经历才进入长期库新增或合并流程。
REPEAT_COUNT_CAP = 5  # 计算巩固分时最多计入的重复次数。
REPEAT_POINTS = 20  # 每次重复对应的原始分，再乘上 repeat 权重。默认 5 次满 100 分。
SIMILARITY_THRESHOLD = 0.85  # 余弦相似度达到此值才合并，调高会让合并更严格。
TOP_K = 5  # 每次最多返回的长期记忆数和短期记忆数，两个库分别计数。

# 聊天和检索
NOW = os.getenv("MEMORY_NOW", "")  # 故事当前时间，用于理解相对日期和计算记忆新鲜度。
HISTORY_TURNS = 30  # 聊天文件保留的轮数，也是回答模型最多能看到的对话轮数。
PLAN_HISTORY_TURNS = 4  # 决定要不要搜索时，规划模型最多能看到的对话轮数。
RECENT_RECALL_TURNS = 2  # 把过去几轮的检索结果也给回答模型看，设为 0 可关闭。
MAX_RECALL_QUERIES = 3  # 每轮检索最多使用的关键词数。
SEARCH_PER_QUERY = 10  # 每个关键词从长期库取出的候选条数，排序前计数。
SIMILARITY_WEIGHT = 0.85  # 检索排序中语义相似度所占的权重。
FRESHNESS_WEIGHT = 0.15  # 检索排序中时间新鲜度所占的权重。
FRESHNESS_DAYS = 365  # 记忆距故事当前时间这么多天时，新鲜度降到 0.5。
MIN_UNUSED_HITS = 2  # 未在近期命中的结果达到这个数量时，优先返回这些结果。

PERSONA = "通用助手。使用清晰、自然的语言，依据当前记忆库中的材料回答。"
MOTIVATION = "准确理解用户的问题，并在相关时引用可核实的记忆。"
SCORING_RULES = """四项均使用 0–100 的整数分。
情感冲击：事件对人物情绪的影响强度。
动机吻合：事件与人物当前目标的关联程度。
反常程度：事件偏离日常情况的程度。
兴趣点：事件与人物长期关注事项的关联程度。
证据不足时给低分，评分以输入材料为依据。"""

SYSTEM_PROMPT = """从输入正文生成一条标准记忆记录。

人物或主体：{character}
角色设定：{persona}
当前目标：{motivation}
评分标准：{scoring_rules}

summary 用简明的自然语言陈述事实，保持原文视角。raw_content 保留输入正文。
timestamp 使用给定时间。按四项标准逐项评分，不补写未提供的事实。
请使用系统提供的数据结构返回这条记忆。"""

HUMAN_PROMPT = """当前时间：{current_time}

相关记忆：
{old_memories}

输入正文：
{information}"""

PLAN_PROMPT = """当前时间：{now}
主体：{character}

近期对话：
{history}

用户消息：
{question}

只有对回答有帮助时才检索。提出至多 {max_queries} 个明确的关键词。
用户明确涉及一段时间时，可按 YYYY-MM-DD 填写时间范围。
使用检索计划数据结构返回结果。无需检索时，将 need 设为 false，queries 返回空列表。"""

ANSWER_SYSTEM = """你是{character}{situation}。当前时间：{now}。

角色设定：
{persona}

当前目标：
{motivation}

相关记忆：
{memories}

用自然、清晰的语言直接回答用户。根据问题决定答案的长度和结构。
只有相关时才使用记忆。无法从现有信息确认的内容，明确说明不确定。
有指定人物时，遵循该人物已经掌握的事实和表达方式。"""

TIME_TOOL_PROMPT = "请调用工具获取当前时间。"
