"""从统一配置创建聊天模型。"""

import json
import re
from time import sleep

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIStatusError
from pydantic import ValidationError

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


def validated_output(model, schema, messages, *, label, validate=None, on_retry=None):
    """Try tool output first, then validate an explicit JSON response."""
    chain = structured_output(model, schema)
    last_error = "未收到结构化数据"
    for attempt in range(3):
        if attempt:
            if on_retry:
                on_retry(f"{label} · {last_error}，正在重试（{attempt}/2）")
            sleep(attempt * 0.5)
        try:
            if attempt < 2:
                instruction = HumanMessage("请调用所提供的数据工具输出结果。没有符合条件的项目时，明确返回空列表。")
                data = chain.invoke([*messages, instruction])
                if data is None:
                    raise ValueError("模型未调用结构化输出工具")
            else:
                instruction = HumanMessage(
                    "请仅返回一个符合以下 JSON Schema 的 JSON 对象。"
                    "填写所有必填字段，保留字段名，不要添加解释或代码围栏。\n"
                    + json.dumps(schema.model_json_schema(), ensure_ascii=False)
                )
                response = model.invoke([*messages, instruction])
                content = response.content
                if not isinstance(content, str):
                    content = getattr(response, "text", None)
                    if callable(content):
                        content = content()
                if not isinstance(content, str):
                    raise ValueError("模型未返回 JSON 文本")
                content = re.sub(r"^\s*```(?:json)?\s*([\s\S]*?)\s*```\s*$", r"\1", content, flags=re.I)
                data = json.loads(content)
            result = schema.model_validate(data)
            if validate:
                validate(result)
            return result
        except ValidationError as exc:
            field = ".".join(map(str, exc.errors()[0]["loc"]))
            last_error = f"字段 {field or '根对象'} 格式无效"
        except json.JSONDecodeError:
            last_error = "返回内容不是有效 JSON"
        except OutputParserException:
            last_error = "无法解析结构化输出"
        except APIConnectionError:
            last_error = "模型服务连接失败"
        except APIStatusError as exc:
            if attempt < 2 and exc.status_code in {400, 422}:
                last_error = f"结构化工具请求返回 HTTP {exc.status_code}"
                continue
            if exc.status_code not in {408, 409, 429} and not 500 <= exc.status_code <= 599:
                raise ValueError(f"{label}：模型接口返回 HTTP {exc.status_code}。请检查模型设置。") from None
            last_error = f"模型接口返回 HTTP {exc.status_code}"
        except ValueError as exc:
            last_error = str(exc)
    raise ValueError(f"{label}：{last_error}。已重试并校验，稍后可继续。")
