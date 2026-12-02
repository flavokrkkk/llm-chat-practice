from decimal import Decimal
from typing import Annotated

from langchain_core.tools import BaseTool, ToolException, tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from pydantic import EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph.state import AgentContext
from app.agent.tools.deps import ToolDeps
from app.core.services.pending_action_service import PendingActionService
from app.infrastructure.errors.auth_exceptions import AccountDisabledError
from app.infrastructure.errors.exception_constants import TRANSFER_ERRORS
from app.infrastructure.errors.exceptions import (
    BadRequestError,
    InsufficientFundsError,
    NotFoundError,
    SelfTransferError,
)
from app.utils.enums import PendingActionStatus

from .formatting import format_money


def amount_error_message(limit: Decimal, currency: str) -> str:
    return (
        "Некорректная сумма перевода: она должна быть больше нуля, "
        f"не больше {format_money(limit, currency)} "
        "и содержать не больше двух знаков после запятой."
    )


def make_create_transfer(deps: ToolDeps) -> BaseTool:

    def pending_actions(session: AsyncSession) -> PendingActionService:
        return PendingActionService(
            session=session,
            confirmation_ttl_seconds=deps.confirmation_ttl_seconds,
            max_amount_per_transfer=deps.max_amount_per_transfer,
        )

    @tool
    async def create_transfer(
        runtime: ToolRuntime[AgentContext],
        recipient_email: EmailStr,
        amount: Annotated[Decimal, Field(gt=0, decimal_places=2)],
    ) -> str:
        """Подготовить перевод другому клиенту банка.

        Перевод НЕ выполняется сразу: клиент увидит карточку и должен
        подтвердить её в интерфейсе. Не говорите клиенту, что перевод выполнен,
        пока не получите результат этого инструмента.

        recipient_email — точный email получателя, который назвал клиент.
        amount — сумма перевода в тенге, не больше двух знаков после запятой.
        """

        tool_call_id = runtime.tool_call_id

        if tool_call_id is None:
            raise RuntimeError("create_transfer called without tool_call_id")

        try:
            async with deps.session_factory() as session:
                prepared = await pending_actions(session).prepare_transfer(
                    tool_call_id=tool_call_id,
                    chat_id=runtime.context.chat_id,
                    user_id=runtime.context.user_id,
                    recipient_email=recipient_email,
                    amount=amount,
                )

        except (
            NotFoundError,
            InsufficientFundsError,
            SelfTransferError,
            BadRequestError,
            AccountDisabledError,
        ) as exc:
            if isinstance(exc, BadRequestError):
                message = amount_error_message(
                    deps.max_amount_per_transfer, deps.currency
                )
            else:
                message = TRANSFER_ERRORS[type(exc)]

            raise ToolException(message) from exc

        action_id = prepared.id

        interrupt(
            {
                "action_id": str(action_id),
                "recipient": prepared.payload["recipient_masked_name"],
                "amount": prepared.payload["amount"],
                "currency": deps.currency,
            }
        )

        async with deps.session_factory() as session:
            current = await pending_actions(session).find_action_by_id(
                action_id=action_id
            )

        if current is None:
            raise RuntimeError(f"Pending action {action_id} disappeared after resume")

        if current.status == PendingActionStatus.REJECTED:
            return "Клиент отменил перевод."

        if current.status == PendingActionStatus.APPROVED:
            return "Перевод выполнен: ..."

        raise RuntimeError(
            f"Unexpected pending action status after resume: {current.status}"
        )

    return create_transfer
