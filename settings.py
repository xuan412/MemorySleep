"""模型设置的读取、保存和连接测试。"""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from dotenv import dotenv_values
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from openai import OpenAI
from pydantic import BaseModel, Field

import config
import embeddings

class Ping(BaseModel):
    ok: bool = Field(description="固定返回 true")


def _usable(value) -> bool:
    text = str(value or "").strip()
    return bool(text) and not text.startswith("your_") and "your-chat-endpoint" not in text


def _mask(value: str) -> str:
    if not _usable(value):
        return ""
    if len(value) <= 8:
        return "已保存"
    return f"{value[:4]}...{value[-4:]}"


def _clean(value, label: str) -> str:
    text = str(value or "").strip()
    if "\n" in text or "\r" in text:
        raise ValueError(f"{label}不能包含换行。")
    return text


def _check_url(value: str, label: str) -> str:
    value = _clean(value, label).rstrip("/")
    if not value.startswith(("http://", "https://")):
        raise ValueError(f"{label}需要以 http:// 或 https:// 开头。")
    return value


def _pick(value, current, label: str) -> str:
    """留空时沿用当前配置，和 API Key 的处理一致。"""
    return _clean(value, label) or str(current or "").strip()


def _env_value(value: str) -> str:
    """值里出现空格或 # 时用双引号包起来，避免被当成分隔符或注释。"""
    if any(ch in value for ch in ' #\t"\''):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _write_env(updates: dict) -> None:
    path = Path(config.ENV_FILE)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pending = dict(updates)
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                output.append(f"{key}={_env_value(pending.pop(key))}")
                continue
        output.append(line)

    if pending:
        if output and output[-1].strip():
            output.append("")
        output.extend(f"{key}={_env_value(value)}" for key, value in pending.items())

    text = "\n".join(output).rstrip() + "\n"
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.close()
            os.replace(temporary, path)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def _chat_values(payload: dict) -> tuple:
    base_url = _pick(payload.get("base_url"), config.BASE_URL, "聊天接口地址")
    model = _pick(payload.get("model"), config.MODEL_NAME, "聊天模型名称")
    api_key = _pick(payload.get("api_key"), config.API_KEY, "聊天 API Key")
    if not _usable(base_url):
        raise ValueError("聊天接口地址不能为空。")
    if not _usable(model):
        raise ValueError("聊天模型名称不能为空。")
    if not _usable(api_key):
        raise ValueError("聊天 API Key 不能为空。")
    return _check_url(base_url, "聊天接口地址"), model, api_key


def _embedding_values(payload: dict) -> tuple:
    base_url = _pick(payload.get("base_url"), config.EMBEDDING_BASE_URL, "向量接口地址")
    model = _pick(payload.get("model"), config.EMBEDDING_MODEL, "向量模型名称")
    api_key = _pick(payload.get("api_key"), config.EMBEDDING_API_KEY, "向量 API Key")
    if not _usable(base_url):
        raise ValueError("向量接口地址不能为空。")
    if not _usable(model):
        raise ValueError("向量模型名称不能为空。")
    if not _usable(api_key):
        raise ValueError("向量 API Key 不能为空。")
    return _check_url(base_url, "向量接口地址"), model, api_key


def public() -> dict:
    chat_configured = all(_usable(value) for value in (config.BASE_URL, config.MODEL_NAME, config.API_KEY))
    embedding_configured = all(
        _usable(value)
        for value in (config.EMBEDDING_BASE_URL, config.EMBEDDING_MODEL, config.EMBEDDING_API_KEY)
    )
    return {
        "chat": {
            "base_url": config.BASE_URL or "",
            "model": config.MODEL_NAME or "",
            "api_key_set": _usable(config.API_KEY),
            "api_key_hint": _mask(config.API_KEY or ""),
            "configured": chat_configured,
        },
        "embedding": {
            "base_url": config.EMBEDDING_BASE_URL or "",
            "model": config.EMBEDDING_MODEL or "",
            "api_key_set": _usable(config.EMBEDDING_API_KEY),
            "api_key_hint": _mask(config.EMBEDDING_API_KEY or ""),
            "configured": embedding_configured,
        },
        "env_exists": Path(config.ENV_FILE).exists(),
    }


def save(payload: dict) -> dict:
    chat = payload.get("chat") or {}
    embedding = payload.get("embedding") or {}
    if not isinstance(chat, dict) or not isinstance(embedding, dict):
        raise ValueError("设置格式不对。")

    chat_base, chat_model, chat_key = _chat_values(chat)
    embed_base, embed_model, embed_key = _embedding_values(embedding)

    _write_env({
        "API_KEY": chat_key,
        "MODEL_NAME": chat_model,
        "BASE_URL": chat_base,
        "EMBEDDING_API_KEY": embed_key,
        "EMBEDDING_MODEL": embed_model,
        "EMBEDDING_BASE_URL": embed_base,
    })
    config.reload()
    embeddings.get_client.cache_clear()
    return public()


def test(payload: dict) -> dict:
    kind = str(payload.get("kind") or "").strip()
    if kind == "chat":
        return _test_chat(payload)
    if kind == "embedding":
        return _test_embedding(payload)
    raise ValueError("未知的测试类型。")


def _test_chat(payload: dict) -> dict:
    base_url, model_name, api_key = _chat_values(payload)
    model = ChatOpenAI(
        model=model_name,
        api_key=api_key,
        base_url=base_url,
        temperature=config.MODEL_TEMPERATURE,
        timeout=20,
    )
    model.invoke([HumanMessage(content="只回复 OK")])

    try:
        structured = model.with_structured_output(
            Ping,
            method=config.STRUCTURED_OUTPUT_METHOD,
            tool_choice=config.STRUCTURED_TOOL_CHOICE,
        )
        result = structured.invoke("请调用工具，把 ok 设为 true。")
        ok = bool(result.ok) if isinstance(result, Ping) else bool(
            isinstance(result, dict) and result.get("ok")
        )
        if not ok:
            raise ValueError("工具调用返回了空结果。")
    except Exception as exc:
        return {
            "ok": False,
            "message": f"聊天接口可用，但工具调用失败：{exc}。这个模型可能不能用于记忆抽取和检索规划。",
        }
    return {"ok": True, "message": "聊天接口可用，工具调用正常。"}


def _test_embedding(payload: dict) -> dict:
    base_url, model_name, api_key = _embedding_values(payload)
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=20)
    response = client.embeddings.create(model=model_name, input="连接测试")
    dimension = len(response.data[0].embedding)
    return {"ok": True, "message": f"向量接口可用，返回维度 {dimension}。"}
