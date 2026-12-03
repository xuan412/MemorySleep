# MemorySleep-2

MemorySleep 支持在网页或终端使用独立记忆库。首次打开网页时先创建一个记忆库。普通记忆库使用通用助手，导入小说会把人物设定和经历写入当前选定的库。

## 第一次运行

在 Windows 下双击 `install-dependencies.cmd`。它会创建项目专用环境 `.venv-memorysleep`，安装并检查所需依赖。

如果用 VS Code，按 `Ctrl+Shift+P`，搜索 `Python: Select Interpreter`，选安装完成时显示的解释器路径。然后新开一个终端，后面的命令就可以用 `python` 运行。

也可以在项目目录的 PowerShell 里启动安装。

```powershell
.\install-dependencies.cmd
```

项目要配置两组模型。聊天模型负责打分、决定查什么和回答，需要支持 OpenAI 兼容的工具调用。向量模型负责比较两段内容有多相似。双击 `start-webui.cmd` 后，在网页点「配置模型」或侧栏「设置」。配置会保存到项目目录的 `.env`。

### 在网页里导入一部小说

1. 打开「小说导入」，选择或拖入 UTF-8 或 GB18030 编码的小说 TXT。
2. 填人物姓名和截止点。支持日期、章节编号和具体情节。如果有多个相似情节，按原文选一处。
3. 点「开始处理」。最多并行解析三个文本块，按原文顺序合并并校验模型输出。临时失败可用同一文件和条件继续，已经校验的文本块会复用。每累计 10 条短期记忆自动归档一批。

在角色的「小说导入」页可以预览和下载 `information.txt` 与提示词。选择日期作为截止点时，无法确认日期的事件会跳过。选择情节或章节时，如果原文缺少日期，经历会使用仅供排序的内部时间标记。

已整理成 `information.txt` 格式的文件，可以从「导入文本」录入。不足 10 条时保留在短期记忆。

```dotenv
API_KEY=聊天模型密钥
MODEL_NAME=聊天模型名称
BASE_URL=聊天模型接口地址

EMBEDDING_API_KEY=向量模型密钥
EMBEDDING_MODEL=向量模型名称
EMBEDDING_BASE_URL=向量模型接口地址
```

设置窗口里，已保存的接口、模型和 Key 留空都表示沿用原值；只有第一次没有原值时才必须填写。

设置页底部还可以直接「创建桌面快捷方式」，以后双击桌面图标即可启动；`create-desktop-shortcut.cmd` 仍保留作备用。

### 1. 写一段经历

用 `information.txt` 里的现有内容，或者另存一份小样本。每段开头写故事时间，多段之间用 `###` 隔开。

```text
【1946-03-08 19:00】我看见龙二在赌桌上偷偷拨了骰盅。
###
【1946-03-08 19:05】龙二又拨了骰盅，还往袖子里藏了一粒骰子。
```

### 2. 导入，再整理

```powershell
python main.py
python main.py short
python main.py sleep
```

首次使用命令行时先运行 `python main.py create-library 阅读笔记`。导入每累计 10 条短期记忆会自动归档一批。手动整理可以运行 `python main.py sleep`。

自动整理会保存或合并整批记录。手动整理使用评分门槛，默认 50 分。相似经历合并后保留各次出现的原文和时间。整理结果可在网页的「整理记录」中查看。

### 3. 对话

```powershell
python chat.py
```

如果导入了上面的例子，可以试着问「龙二那天在赌桌上干了什么？」程序会显示这轮有没有查记忆。接着问「后来呢？」，回答时还能参考最近两轮查到的内容。输入 `exit` 退出。

## 常用命令

| 想做什么 | 命令 |
| --- | --- |
| 导入其他文本 | `python main.py ingest "经历.txt"` |
| 查看短期记忆 | `python main.py short` |
| 查看短期和长期各有几条 | `python main.py status` |
| 手动整理短期记忆 | `python main.py sleep` |
| 清空长期记忆 | `python main.py clear-long`，输入 `yes` 后删除长期库中的记录 |

## 想改哪里，就看哪里

| 想调整的内容 | 在哪里改 |
| --- | --- |
| 换角色、改说话风格 | `config.py` 中的 `PERSONA`、`MOTIVATION` 和 `ANSWER_SYSTEM` |
| 调整什么值得记 | `config.py` 中的 `SCORING_RULES`、`SCORE_WEIGHTS` 和 `SAVE_SCORE` |
| 减少相似经历误合并 | 调高 `config.py` 中的 `SIMILARITY_THRESHOLD` |
| 改睡眠频率或聊天回忆窗口 | `config.py` 中的 `SLEEP_EVERY` 和 `RECENT_RECALL_TURNS` |
| 换模型、接口地址或密钥 | 网页侧栏「设置」，或 `.env` |

短期记忆在 `short_term_memory.json`，长期记忆在 `chroma_db/`，聊天记录在 `chat_history.json`。
