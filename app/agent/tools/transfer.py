from decimal import Decimal
from typing import Annotated

from langchain_core.tools import BaseTool, ToolException, tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from pydantic import EmailStr, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph.state import AgentContext
from app.agent.tools.deps import ToolDeps
from app.core.schemas.transfer import TransferPayload
from app.core.services.pending_action_service import PendingActionService
from app.core.services.transfer_service import TransferService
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

TRANSFER_SERVICE_ERRORS = (
    NotFoundError,
    InsufficientFundsError,
    SelfTransferError,
    BadRequestError,
    AccountDisabledError,
)


def to_tool_exception(exc: Exception, deps: ToolDeps) -> ToolException:
    if isinstance(exc, BadRequestError):
        return ToolException(
            amount_error_message(deps.max_amount_per_transfer, deps.currency)
        )
    return ToolException(TRANSFER_ERRORS[type(exc)])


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

        try:
            tool_call_id = runtime.tool_call_id

            if tool_call_id is None:
                raise RuntimeError("create_transfer called without tool_call_id")

            try:
                async with deps.session_factory() as session:
                    prepared = await pending_actions(session).prepare_transfer(
                        message_id=runtime.context.message_id,
                        tool_call_id=tool_call_id,
                        chat_id=runtime.context.chat_id,
                        user_id=runtime.context.user_id,
                        recipient_email=recipient_email,
                        amount=amount,
                    )

            except TRANSFER_SERVICE_ERRORS as exc:
                raise to_tool_exception(exc, deps)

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
                raise RuntimeError(
                    f"Pending action {action_id} disappeared after resume"
                )

            if current.status == PendingActionStatus.REJECTED:
                return "Клиент отменил перевод."

            if current.status == PendingActionStatus.APPROVED:
                async with deps.session_factory() as session:
                    transfer_payload = TransferPayload.model_validate(current.payload)

                    sender_id = runtime.context.user_id

                    idempotency_key = f"agent:{runtime.context.chat_id}:{tool_call_id}"

                    try:
                        transfer = await TransferService(
                            session, demo_delay=deps.transfer_demo_delay
                        ).transfer_atomic_update(
                            from_user_id=sender_id,
                            to_user_id=transfer_payload.recipient_id,
                            amount=transfer_payload.amount,
                            idempotency_key=idempotency_key,
                        )
                    except TRANSFER_SERVICE_ERRORS as exc:
                        raise to_tool_exception(exc, deps)

                    return f"Перевод выполнен: {format_money(transfer.amount, deps.currency)} получателю {transfer_payload.recipient_masked_name}."

            raise RuntimeError(
                f"Unexpected pending action status after resume: {current.status}"
            )
        except ValidationError as exc:
            raise RuntimeError("Internal validation error in create_transfer") from exc

    return create_transfer
