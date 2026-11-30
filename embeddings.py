"""用配置的 embedding 服务把文本转为向量。"""

from functools import lru_cache

from openai import OpenAI

import config


@lru_cache(maxsize=1)
def get_client() -> OpenAI:
    if not config.EMBEDDING_API_KEY:
        raise ValueError("请在 .env 里配置 EMBEDDING_API_KEY。")
    return OpenAI(
        api_key=config.EMBEDDING_API_KEY,
        base_url=config.EMBEDDING_BASE_URL,
    )


def embed(text: str) -> list:
    response = get_client().embeddings.create(
        model=config.EMBEDDING_MODEL,
        input=text,
    )
    return response.data[0].embedding
