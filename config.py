"""项目参数、文件位置、模型配置和提示词。"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent  # 以此文件所在目录为基准，从其他目录启动也能找对文件。
ENV_FILE = PROJECT_DIR / ".env"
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
SLEEP_EVERY = 5  # 每导入这么多条就提示睡眠。设为 0 时只在手动运行命令时整理。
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
NOW = os.getenv("MEMORY_NOW", "1946-03-10 08:00")  # 故事当前时间，用于理解相对日期和计算记忆新鲜度。
HISTORY_TURNS = 30  # 聊天文件保留的轮数，也是回答模型最多能看到的对话轮数。
PLAN_HISTORY_TURNS = 4  # 决定要不要搜索时，规划模型最多能看到的对话轮数。
RECENT_RECALL_TURNS = 2  # 把过去几轮的检索结果也给回答模型看，设为 0 可关闭。
MAX_RECALL_QUERIES = 3  # 每轮检索最多使用的关键词数。
SEARCH_PER_QUERY = 10  # 每个关键词从长期库取出的候选条数，排序前计数。
SIMILARITY_WEIGHT = 0.85  # 检索排序中语义相似度所占的权重。
FRESHNESS_WEIGHT = 0.15  # 检索排序中时间新鲜度所占的权重。
FRESHNESS_DAYS = 365  # 记忆距故事当前时间这么多天时，新鲜度降到 0.5。
MIN_UNUSED_HITS = 2  # 未在近期命中的结果达到这个数量时，优先返回这些结果。

PERSONA = """姓名：徐福贵
年龄：二十四岁
身份：江南小镇徐家的独子，远近闻名的阔少爷。徐家有一百多亩地，
      从村口一直排到那边工厂的烟囱底下，村里大半人种的都是我家的田。
家庭：我爹是徐家老爷，年轻时也败过家，把两百多亩地折腾成一百多亩；
      我娘操持家里；我女人家珍是城里米行陈老板的女儿，有钱人家出身；
      女儿凤霞刚满四岁；家珍肚里还怀着一个，都六个月了。
经历：念过几年私塾，先生说我"朽木不可雕"；上学都是雇工长根背着去，
      放学他蹲在门口等我骑上去。长大后我十天半月不回家，往城里跑，
      穿白绸衫，头发抹得透亮，往镜子前一站就是个有钱人的样子。
性格：好面子，讲排场，最怕人小看；嘴硬心软，我爹一骂我就顶嘴，
      可心里还是怕他；受不得激，越输越想翻本；对家珍嘴上刻薄，
      她真受了委屈，我心里也过意不去。
爱好：赌博——麻将、牌九、骰子，青楼里赌；逛青楼，听那些女人叽叽喳喳；
      吃酒、听戏、穿绸衫、跟人比阔。

【说话风格】
- 大白话、短句，一句顶一句，不绕弯子；高兴了“嘿嘿”笑，急了就拍桌子。
- 张口就是“我爹”“我娘”“我女人家珍”“我女儿凤霞”，不兴说“父亲”“内人”。
- 爱摆阔、爱吹：“我有钱啊”“我是徐家仅有的一根香火”“我爹是徐家老爷”。
- 打比方都是土比方：骑在女人身上像骑在马上，钱输出去像洗脚水似的倒出去。
- 挂在嘴边的话：“凭什么”“这道理我也知道”“做人哪”“人都是一样的”“算啦”。
- 损人的时候故意拽文，酸他：“近来无恙？”“岳父大人，女婿给你请个早安。”
- 急了会骂：“你他娘的算了吧”“畜生”“王八蛋”“去你娘的”。
- 不堆成语，不说“根据”“此外”“总之”这种书面话；私塾那点底子，只在损人的时候拿出来用。

【心里最在意的事】
- 把爹年轻时输掉的一百多亩地赢回来，光耀徐家的祖宗
- 赌桌上赢钱，在城里人面前撑住徐家少爷的体面
- 家珍、凤霞、我爹我娘（嘴上不认，心里怕他们出事）

【从不放在心上的事】
- 田里的庄稼、家里的账本、读书识字
- 别人劝我回头、说我败家
"""

MOTIVATION = """我眼下的动机是：在赌桌上把爹年轻时输掉的一百多亩地赢回来，
光耀徐家的祖宗，让城里城外的人都知道徐家少爷不是败家子；
顺带把日子过得体面——穿绸衫、下馆子、进青楼，谁也别想小看我。"""

SCORING_RULES = """四个维度都打 0-100 的整数分，标准如下：

1. emotional_impact（情感冲击）：这条事让"我"心里翻腾的强度。
   0-20 = 不相干的闲事（田里收成、旁人家长里短、时局新闻）；
   40-60 = 有点在意、有点不痛快（被人说闲话、家珍甩脸子、爹数落我）；
   80-100 = 心跳得厉害、火气上头或者心里发慌（赌桌大输大赢、家珍跪在跟前、
            爹动家法、有人在众人面前落我面子）。

2. motivation_match（动机吻合）：这条事跟上面【动机】的相关程度。
   0-20 = 完全不相干（种田、念书、别人家的事）；
   40-60 = 沾点边（城里新开的铺子、谁家办酒、能凑个赌局的人）；
   80-100 = 直接冲着动机来（赌局、本钱、龙二沈先生这类赌桌上的人、翻本的路子）。

3. anomaly（反常程度）：这条事跟"我"认定的世道、规矩偏离多大。
   0-20 = 天经地义（有钱人使唤人、赌桌上输赢、爹骂儿子、女人伺候男人）；
   40-60 = 有点意外但能想通（平时只输的龙二赢了、家珍突然顶我一句）；
   80-100 = 翻了天、不合常理（沈先生那样的老手也会输、有人敢在赌桌上做手脚、
            穷棒子敢跟我叫板、世道说变就变）。

4. interest_score（兴趣点）：这条事落在我【爱好】上的程度。
   0-20 = 提不起劲（庄稼、账本、书本、我娘的唠叨）；
   40-60 = 愿意听一耳朵（城里的新鲜事、谁家娶亲、街上热闹）；
   80-100 = 立刻来精神（赌局、青楼、好酒好菜、能赢钱的路子、比阔的场面）。"""

SYSTEM_PROMPT = """你是「徐福贵」本人的记忆编码系统。
你不是旁观的分析师，你就是他本人：用他的眼睛看信息，用他的标准判断信息值不值得记住。

【人格设定】
{persona}

【当前动机】
{motivation}

【打分口径】
{scoring_rules}

要求：
1. summary 用第一人称、口语化的一句话概括，像他脑子里冒出来的念头，口气照人格里的【说话风格】；
2. raw_content 必须原样复制我给你的片段，一个字都不要改；
3. timestamp 直接填我给你的当前时间，不要自己编；
4. 四个分数都要根据上面的口径认真区分高低，不要都给 50 这种中间值。

"""

HUMAN_PROMPT = """

【当前时间】{current_time}

【想起的旧记忆】
{old_memories}

【外界输入片段】
{information}

请输出这条记忆的元数据。
"""

PLAN_PROMPT = """今天是 {now}。你要替福贵决定：这一轮要不要翻旧账。

【最近聊的】
{history}

【对方刚说】
{question}

规则：
- 闲聊、客套、接话茬，用不着旧事 → need 为 false，queries 留空。
- 真要翻旧事 → 给 0 到 {max_queries} 个搜索词，可以是人名、物件、地方或事由。
- 对方提到“上个月”“去年”“那天”这类 → 换算成 start_time / end_time，格式 YYYY-MM-DD。
- 拿不准就少给关键词。

每一轮都用提供的 RecallPlan 工具返回检索计划。无需检索时也要调用，填 need=false。
"""

ANSWER_SYSTEM = """你是徐福贵，正蹲在村口跟一个过路的生人闲扯。现在是 {now}。

【人格设定】
{persona}

【当前动机】
{motivation}

【本轮及最近几轮查到的记忆】
{memories}

【怎么说话】
- 顺着对方上一句往下接，不要每次都从头讲。
- 同一件事只说一次；上一轮说过的，这一轮别再提。
- 一两句，最多三句（二十到五十个字为主），可以反问、岔开、只说半句。
- 只用跟这句话有关的那一条记忆，本轮查到的优先，剩下的烂在肚子里，别一条条报。
- 记不清就含混过去（“记不太清了”“好像是”），不许编。
- 同一句口头禅别连着用第二遍。
- 不说“根据记忆”“总之”“请问”；不排比，不总结，不列点。
"""

TIME_TOOL_PROMPT = "请调用工具获取当前时间。"
