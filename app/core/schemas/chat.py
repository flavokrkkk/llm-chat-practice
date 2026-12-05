from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .base import BaseSchema
from .message import MessageSchema


class ChatCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=255)


class ChatSchema(BaseSchema):
    id: UUID
    user_id: UUID
    title: str
    created_at: datetime


class ChatWithMessagesSchema(BaseModel):
    id: UUID
    title: str
    user_id: UUID
    created_at: datetime
    last_messages: list[MessageSchema]
