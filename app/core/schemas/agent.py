from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas.message import MessageSchema
from app.utils.enums import Decision


class AgentReply(BaseModel):
    type: Literal["message"] = "message"
    message: MessageSchema


class ConfirmationRequired(BaseModel):
    type: Literal["confirmation_required"] = "confirmation_required"
    action_id: UUID
    recipient: str
    amount: Decimal
    currency: str


AgentResponse = Annotated[
    AgentReply | ConfirmationRequired,
    Field(discriminator="type"),
]


class DecisionSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Decision
