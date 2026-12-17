import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeBaseCreate(BaseModel):
    """注意：这里没有 tenant_id —— 租户来自凭证，不接受客户端声明。"""

    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=1000)


class KnowledgeBaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kb_id: uuid.UUID
    tenant_id: str
    name: str
    description: str
    created_at: datetime
