from pydantic import BaseModel, Field, field_validator


class MemoryRecord(BaseModel):
    """一条短期记忆的元数据"""

    raw_content: str = Field(description="原始内容：切割后未经改写的原文片段")

    summary: str = Field(description="浓缩概括：一句话说清这条内容，用第一人称")

    timestamp: str = Field(description="时间：直接填入系统提供的当前时间，不要自己编造")

    emotional_impact: int = Field(
        ge=0, le=100, description="情感冲击打分 0-100"
    )
    motivation_match: int = Field(
        ge=0, le=100, description="动机吻合打分 0-100"
    )
    anomaly: int = Field(
        ge=0, le=100, description="反常程度打分 0-100"
    )
    interest_score: int = Field(
        ge=0, le=100, description="兴趣点打分 0-100"
    )
    repeat_count: int = Field(
        default=1,
        ge=1,
        description="重复次数：这条内容是第几次出现，新记忆填 1",
    )

    source: str = Field(
        default="event",
        description="来源：event = 自己经历的事，chat = 跟人聊过的话",
    )

    @field_validator("summary")
    @classmethod
    def require_summary(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("记忆摘要不能为空")
        return value.strip()
