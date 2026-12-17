import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=512)
    content: str = Field(min_length=1, max_length=200_000)


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: uuid.UUID
    kb_id: uuid.UUID
    title: str
    status: int
    chunk_count: int
    error_message: str | None
    created_at: datetime
