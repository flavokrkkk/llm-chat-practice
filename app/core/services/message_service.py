import asyncio
import logging
import time
from datetime import datetime
from typing import Any
from uuid import UUID

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph.state import AgentContext, AgentGraph, AgentState
from app.agent.usage import sum_usage_after
from app.core.repositories.chat_repository import ChatRepository
from app.core.repositories.message_repository import MessageRepository
from app.core.repositories.pending_action_repository import PendingActionRepository
from app.core.schemas.agent import AgentReply, AgentResponse, ConfirmationRequired
from app.core.schemas.base import CursorPaginationResponse, PaginationResponse
from app.core.schemas.message import MessageSchema
from app.core.services.pending_action_service import PendingActionService
from app.infrastructure.config.config import AgentConfig
from app.infrastructure.errors.exceptions import (
    ConfirmationPendingError,
    ConflictError,
    LLMUnavailableError,
)
from app.utils.enums import PendingActionStatus

logger = logging.getLogger(__name__)


class MessageService:
    def __init__(
        self,
        session: AsyncSession,
        graph: AgentGraph,
        agent_config: AgentConfig,
        pending_actions: PendingActionService,
    ) -> None:
        self.message_repository = MessageRepository(session)
        self.pending_action_repository = PendingActionRepository(session)
        self.chat_repository = ChatRepository(session)
        self.pending_action_service = pending_actions
        self.session = session
        self.graph = graph
        self.agent_config = agent_config

    async def _replay_or_conflict(self, message_id: UUID) -> MessageSchema:
        reply = await self.message_repository.find_reply_to(message_id)

        if reply is not None:
            return reply

        raise ConflictError("Message is still being processed")

    async def _run_agent(
        self,
        graph_input: AgentState | Command[Any] | None,
        user_id: UUID,
        chat_id: UUID,
        message_id: UUID,
    ) -> AgentResponse:
        start_time = time.perf_counter()

        try:
            async with asyncio.timeout(self.agent_config.run_timeout_seconds):
                agent_response = await self.graph.ainvoke(
                    graph_input,
                    config={
                        "configurable": {"thread_id": str(chat_id)},
                        "recursion_limit": self.agent_config.recursion_limit,
                    },
                    context=AgentContext(
                        user_id=user_id, chat_id=chat_id, message_id=message_id
                    ),
                )
        except TimeoutError as exc:
            raise LLMUnavailableError("LLM timeout") from exc

        for m in agent_response["messages"]:
            if isinstance(m, ToolMessage) and m.status == "error":
                logger.warning("tool error: name=%s content=%s", m.name, m.text[:300])

        interrupts = agent_response.get("__interrupt__")

        if interrupts:
            return ConfirmationRequired.model_validate(interrupts[0].value)

        latency_ms = int((time.perf_counter() - start_time) * 1000)

        ai_message = agent_response["messages"][-1]

        tokens_in, tokens_out = sum_usage_after(
            messages=agent_response["messages"], message_id=str(message_id)
        )

        logger.info(
            "agent reply: chat_id=%s tokens_in=%s tokens_out=%s latency_ms=%d",
            chat_id,
            tokens_in,
            tokens_out,
            latency_ms,
        )

        async with self.session.begin():
            assistant_message = await self.message_repository.create_reply(
                chat_id=chat_id,
                content=ai_message.text,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency_ms,
                reply_to_id=message_id,
            )

        return AgentReply(message=assistant_message)

    async def get_chat_messages(
        self, user_id: UUID, chat_id: UUID, limit: int
    ) -> list[MessageSchema]:
        return await self.message_repository.get_chat_messages(
            user_id=user_id, chat_id=chat_id, limit=limit
        )

    async def get_chat_messages_offset(
        self, user_id: UUID, chat_id: UUID, limit: int, offset: int
    ) -> PaginationResponse:
        return await self.message_repository.get_chat_messages_offset(
            user_id=user_id, chat_id=chat_id, limit=limit, offset=offset
        )

    async def get_chat_messages_keyset(
        self,
        user_id: UUID,
        chat_id: UUID,
        limit: int,
        cursor_id: UUID | None = None,
        cursor_created_at: datetime | None = None,
    ) -> CursorPaginationResponse:
        return await self.message_repository.get_chat_messages_keyset(
            user_id=user_id,
            chat_id=chat_id,
            limit=limit,
            cursor_id=cursor_id,
            cursor_created_at=cursor_created_at,
        )

    async def resolve_action(
        self,
        user_id: UUID,
        chat_id: UUID,
        action_id: UUID,
        decision: PendingActionStatus,
    ) -> AgentResponse:

        pending_action = await self.pending_action_service.make_decision(
            action_id=action_id, user_id=user_id, chat_id=chat_id, decision=decision
        )

        return await self._run_agent(
            graph_input=Command(resume={"decision": decision.value}),
            chat_id=chat_id,
            message_id=pending_action.message_id,
            user_id=user_id,
        )

    async def create_chat_message(
        self,
        user_id: UUID,
        chat_id: UUID,
        content: str,
        idempotency_key: str | None,
    ) -> AgentResponse:

        async with self.session.begin():
            await self.chat_repository.get_chat_by_id(chat_id, user_id)

            if await self.pending_action_repository.has_pending(chat_id):
                raise ConfirmationPendingError(
                    "Confirm or reject the pending transfer first"
                )

            message, is_created = await self.message_repository.create_or_get_message(
                chat_id=chat_id,
                content=content,
                idempotency_key=idempotency_key,
            )

            if not is_created:
                return AgentReply(
                    message=await self._replay_or_conflict(message_id=message.id)
                )

        return await self._run_agent(
            graph_input={
                "messages": [HumanMessage(content=content, id=str(message.id))]
            },
            chat_id=chat_id,
            message_id=message.id,
            user_id=user_id,
        )
