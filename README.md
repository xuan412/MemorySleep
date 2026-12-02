# MemorySleep-2

MemorySleep-2 让你在终端和一个有记忆的角色聊天。默认角色是年轻时的徐福贵。你写一段他经历过的事，程序先存成短期记忆。执行「睡眠」后，值得记住的事会进入长期记忆。以后聊到相关话题时，福贵可以翻出旧事再回答。

## 第一次运行

在 Windows 下双击 `install-dependencies.cmd`。它会创建项目专用环境 `.venv-memorysleep`，安装并检查所需依赖。

如果用 VS Code，按 `Ctrl+Shift+P`，搜索 `Python: Select Interpreter`，选安装完成时显示的解释器路径。然后新开一个终端，后面的命令就可以用 `python` 运行。

也可以在项目目录的 PowerShell 里启动安装。

```powershell
.\install-dependencies.cmd
```

项目要配置两组模型。聊天模型负责打分、决定查什么和回答，需要支持 OpenAI 兼容的工具调用。向量模型负责比较两段内容有多相似。双击 `start-webui.cmd` 后，第一次会自动切到「设置」页；以后点顶栏「设置」即可修改。配置会保存到项目目录的 `.env`。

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

第一条命令导入 `information.txt`，第二条查看待整理的经历，第三条整理记忆。默认每导入 5 条会提示按 Enter 睡眠一次。最后剩下几条时，可以手动运行 `python main.py sleep`。

睡眠时，每条经历会按分数处理。默认达到 50 分才存入长期库。如果长期库里已有相似的记忆，新细节会合并到原记录，两次的时间和原文都会保留。低于 50 分的经历会从短期库移除。打开 `sleep_log.jsonl` 可以看每条经历的去向。

### 3. 和福贵聊天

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
| 换模型、接口地址或密钥 | 网页顶栏「设置」，或 `.env` |

短期记忆在 `short_term_memory.json`，长期记忆在 `chroma_db/`，聊天记录在 `chat_history.json`。
