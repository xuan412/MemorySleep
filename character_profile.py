"""读取当前记忆库的角色设定。"""

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path

import config
import memory_systems


PROFILE_FILE = Path("character.json")


@dataclass(frozen=True)
class CharacterProfile:
    character: str
    persona: str
    motivation: str
    scoring_rules: str
    story_time: str
    situation: str = ""
    cutoff: str = ""
    synthetic_time: bool = False


def current() -> CharacterProfile:
    path = memory_systems.data_path(PROFILE_FILE)
    if path.is_file():
        return CharacterProfile(**json.loads(path.read_text(encoding="utf-8")))
    return CharacterProfile(
        character="",
        persona=config.PERSONA,
        motivation=config.MOTIVATION,
        scoring_rules=config.SCORING_RULES,
        story_time=config.NOW or datetime.now().isoformat(sep=" ", timespec="minutes"),
    )


def answer_prompt(role: CharacterProfile, memories: str) -> str:
    prompt = config.ANSWER_SYSTEM.format(
        character=role.character or "通用助手",
        situation=role.situation,
        now=role.story_time,
        persona=role.persona,
        motivation=role.motivation,
        memories=memories,
    )
    if role.cutoff:
        prompt += "\n像这个人当面与对方交谈，用第一人称回应对方的意思。按角色档案调整称呼、句子长短和表达情绪的方式。日常寒暄可以很短；提到往事时，只挑与眼前话题有关的细节。不要播报人物分析、检索过程或机械复述档案。"
        prompt += "\n【叙事边界】\n"
        prompt += "你只知道当前设定和记忆中有依据、且在截止点前已知的事。"
        prompt += "遇到尚未发生或无法确认的情节，按人物口吻说不清楚。"
        if role.synthetic_time:
            prompt += "系统日期只是给经历排序的内部编号，回答时不要把它当成原著日期。"
    return prompt
