"""从统一配置创建聊天模型。"""

from langchain_openai import ChatOpenAI

import config


def get_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=config.MODEL_NAME,
        api_key=config.API_KEY,
        base_url=config.BASE_URL,
        temperature=config.MODEL_TEMPERATURE,
    )


def structured_output(model, schema):
    """用函数调用返回经过 Pydantic 校验的对象。"""
    return model.with_structured_output(
        schema,
        method=config.STRUCTURED_OUTPUT_METHOD,
        tool_choice=config.STRUCTURED_TOOL_CHOICE,
    )
