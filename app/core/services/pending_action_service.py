from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.repositories.pending_action_repository import PendingActionRepository
from app.core.repositories.user_repository import UserRepository
from app.core.schemas.pending_action import PendingActionSchema
from app.core.schemas.transfer import TransferPayload
from app.infrastructure.errors.auth_exceptions import AccountDisabledError
from app.infrastructure.errors.exceptions import (
    ActionExpiredError,
    BadRequestError,
    ConflictError,
    InsufficientFundsError,
    NotFoundError,
    SelfTransferError,
)
from app.utils.enums import PendingActionKind, PendingActionStatus
from app.utils.mask import mask_name


class PendingActionService:
    def __init__(
        self,
        session: AsyncSession,
        confirmation_ttl_seconds: int,
        max_amount_per_transfer: Decimal,
    ) -> None:
        self.pending_action_repository = PendingActionRepository(session)
        self.session = session
        self.user_repository = UserRepository(session)
        self.confirmation_ttl_seconds = confirmation_ttl_seconds
        self.max_amount_per_transfer = max_amount_per_transfer

    def _validate_amount(self, amount: Decimal) -> None:
        if amount <= 0:
            raise BadRequestError("The amount must be greater than ZERO.")

        if amount > self.max_amount_per_transfer:
            raise BadRequestError(
                "The amount exceeds the permitted limit for transfers."
            )

        if amount != round(amount, 2):
            raise BadRequestError(
                "The amount must contain a maximum of 2 decimal places."
            )

    async def find_action_by_id(self, action_id: UUID) -> PendingActionSchema | None:
        return await self.pending_action_repository.find_by_id(action_id)

    async def make_decision(
        self,
        action_id: UUID,
        user_id: UUID,
        chat_id: UUID,
        decision: PendingActionStatus,
    ) -> PendingActionSchema:

        if decision not in (
            PendingActionStatus.APPROVED,
            PendingActionStatus.REJECTED,
        ):
            raise ValueError("The action status must be APPROVED or REJECTED.")

        async with self.session.begin():
            pending_action = await self.pending_action_repository.change_status(
                action_id=action_id, user_id=user_id, chat_id=chat_id, decision=decision
            )

            if pending_action is not None:
                return pending_action

            action = await self.pending_action_repository.find_by_id(action_id)

            if action is None or action.user_id != user_id:
                raise NotFoundError("Action not found.")

            if action.status != PendingActionStatus.PENDING:
                raise ConflictError(
                    "The action has already been confirmed or rejected."
                )

            if action.expires_at <= datetime.now(UTC):
                raise ActionExpiredError("Expired.")

            raise RuntimeError("Pending action not updated, but no reason found")

    async def prepare_transfer(
        self,
        tool_call_id: str,
        user_id: UUID,
        chat_id: UUID,
        message_id: UUID,
        recipient_email: str,
        amount: Decimal,
    ) -> PendingActionSchema:

        self._validate_amount(amount)

        async with self.session.begin():
            recipient = await self.user_repository.find_user_by_email(recipient_email)
            sender = await self.user_repository.find_user_by_id(user_id)

            if sender is None:
                raise NotFoundError("Sender not found.")

            if not sender.is_active:
                raise AccountDisabledError("Account is disabled.")

            if recipient is None or not recipient.is_active:
                raise NotFoundError("Recipient not found.")

            if recipient.id == user_id:
                raise SelfTransferError("Cannot transfer funds to yourself")

            if sender.balance < amount:
                raise InsufficientFundsError(
                    "The sender does not have sufficient funds to complete the transaction."
                )

            transfer_payload = TransferPayload(
                recipient_email=recipient.email,
                recipient_id=recipient.id,
                recipient_masked_name=mask_name(recipient.full_name),
                amount=amount,
            )

            (
                pending_action,
                _,
            ) = await self.pending_action_repository.create_or_get(
                tool_call_id=tool_call_id,
                chat_id=chat_id,
                user_id=user_id,
                message_id=message_id,
                kind=PendingActionKind.TRANSFER,
                payload=transfer_payload.model_dump(mode="json"),
                ttl_seconds=self.confirmation_ttl_seconds,
            )

            return pending_action
