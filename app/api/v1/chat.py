from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.api.dependencies.dependencies import (
    CurrentUserDep,
    get_chat_service,
    get_message_service,
)
from app.api.dependencies.rate_limiter import limit_messages
from app.core.schemas.agent import AgentResponse, DecisionSchema
from app.core.schemas.chat import ChatCreate
from app.core.schemas.message import MessageCreate
from app.core.services.chat_service import ChatService
from app.core.services.message_service import MessageService
from app.utils.enums import DECISION_TO_STATUS

router = APIRouter()


@router.get("/{chat_id}")
async def get_chat_by_id(
    current_user: CurrentUserDep,
    chat_id: UUID,
    chat_service: ChatService = Depends(get_chat_service),
):
    return await chat_service.get_chat_by_id(chat_id=chat_id, user_id=current_user.id)


@router.post("", status_code=201)
async def create_chat(
    chat_dto: ChatCreate,
    current_user: CurrentUserDep,
    chat_service: Annotated[ChatService, Depends(get_chat_service)],
):
    return await chat_service.create_chat(user_id=current_user.id, title=chat_dto.title)


@router.get("/{chat_id}/messages")
async def get_chat_messages(
    chat_id: UUID,
    current_user: CurrentUserDep,
    message_service: Annotated[MessageService, Depends(get_message_service)],
    limit: int = Query(default=50, ge=1, le=100),
):
    return await message_service.get_chat_messages(
        user_id=current_user.id, chat_id=chat_id, limit=limit
    )


@router.get("/{chat_id}/messages/offset")
async def get_chat_messages_offset(
    chat_id: UUID,
    current_user: CurrentUserDep,
    message_service: Annotated[MessageService, Depends(get_message_service)],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
):
    return await message_service.get_chat_messages_offset(
        user_id=current_user.id, chat_id=chat_id, limit=limit, offset=offset
    )


@router.get("/{chat_id}/messages/keyset")
async def get_chat_messages_keyset(
    chat_id: UUID,
    current_user: CurrentUserDep,
    message_service: Annotated[MessageService, Depends(get_message_service)],
    limit: int = Query(default=50, ge=1, le=100),
    cursor_id: UUID | None = Query(default=None),
    cursor_created_at: datetime | None = Query(default=None),
):
    return await message_service.get_chat_messages_keyset(
        user_id=current_user.id,
        chat_id=chat_id,
        limit=limit,
        cursor_id=cursor_id,
        cursor_created_at=cursor_created_at,
    )


@router.post("/{chat_id}/actions/{action_id}/decision")
async def decide_action(
    decision_dto: DecisionSchema,
    chat_id: UUID,
    action_id: UUID,
    current_user: CurrentUserDep,
    message_service: Annotated[MessageService, Depends(get_message_service)],
) -> AgentResponse:
    return await message_service.resolve_action(
        user_id=current_user.id,
        chat_id=chat_id,
        action_id=action_id,
        decision=DECISION_TO_STATUS[decision_dto.decision],
    )


@router.post(
    "/{chat_id}/messages",
    dependencies=[Depends(limit_messages)],
    status_code=201,
)
async def create_chat_message(
    current_user: CurrentUserDep,
    chat_id: UUID,
    message_dto: MessageCreate,
    message_service: Annotated[MessageService, Depends(get_message_service)],
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    return await message_service.create_chat_message(
        chat_id=chat_id,
        user_id=current_user.id,
        content=message_dto.content,
        idempotency_key=idempotency_key,
    )
