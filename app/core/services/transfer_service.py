import asyncio
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.decorator import retry_on_transient_db_error
from app.core.repositories.transfer_repository import TransferRepository
from app.core.repositories.user_repository import UserRepository
from app.core.schemas.base import CursorPaginationResponse
from app.core.schemas.transfer import TransferSchema
from app.infrastructure.errors.exceptions import (
    ConflictError,
    InsufficientFundsError,
    SelfTransferError,
)


class TransferService:
    def __init__(self, session: AsyncSession, demo_delay: float) -> None:
        self.session = session
        self.transfer_repository = TransferRepository(session)
        self.user_repository = UserRepository(session)
        self._demo_delay: float = demo_delay

    def _validate_transfer(self, from_user_id: UUID, to_user_id: UUID) -> None:
        if from_user_id == to_user_id:
            raise SelfTransferError("Cannot transfer funds to yourself")

    async def get_transfers_history(
        self,
        user_id: UUID,
        limit: int,
        cursor_id: UUID | None = None,
        cursor_created_at: datetime | None = None,
    ) -> CursorPaginationResponse:
        return await self.transfer_repository.get_transfer_history_keyset(
            user_id=user_id,
            limit=limit,
            cursor_id=cursor_id,
            cursor_created_at=cursor_created_at,
        )

    async def _demo_pause(self) -> None:
        if self._demo_delay > 0:
            await asyncio.sleep(self._demo_delay)

    async def _create_or_get_existing(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
        amount: Decimal,
        idempotency_key: str,
    ) -> tuple[TransferSchema, bool]:
        transfer = await self.transfer_repository.create_transfer(
            to_user_id=to_user_id,
            from_user_id=from_user_id,
            amount=amount,
            idempotency_key=idempotency_key,
        )

        if transfer is None:
            existing = await self.transfer_repository.get_transfer_by_idempotency_key(
                idempotency_key=idempotency_key
            )

            if existing is None:
                raise RuntimeError(
                    f"Idempotency key {idempotency_key!r} conflicted on insert, "
                    "but the existing transfer was not found"
                )
            if not (
                existing.from_user_id == from_user_id
                and existing.to_user_id == to_user_id
                and existing.amount == amount
            ):
                raise ConflictError("Параметры операции не совпадают")

            return (existing, True)

        return (transfer, False)

    async def transfer_for_update(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
        amount: Decimal,
        idempotency_key: str,
    ) -> TransferSchema:

        self._validate_transfer(from_user_id, to_user_id)

        async with self.session.begin():
            transfer, already_existed = await self._create_or_get_existing(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                idempotency_key=idempotency_key,
            )

            if already_existed:
                return transfer

            balance = await self.user_repository.get_balance_for_update(
                user_id=from_user_id
            )

            if balance < amount:
                raise InsufficientFundsError(
                    f"Недостаточно средств: {balance} < {amount}"
                )

            await self.user_repository.deduct_balance(
                amount=amount, user_id=from_user_id
            )

            await self.user_repository.add_balance(
                amount=amount,
                user_id=to_user_id,
            )

            return transfer

    async def transfer_atomic_update(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
        amount: Decimal,
        idempotency_key: str,
    ) -> TransferSchema:
        self._validate_transfer(from_user_id, to_user_id)

        async with self.session.begin():
            transfer, already_existed = await self._create_or_get_existing(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                idempotency_key=idempotency_key,
            )

            if already_existed:
                return transfer

            success = await self.user_repository.deduct_balance_atomic(
                user_id=from_user_id, amount=amount
            )

            if not success:
                raise InsufficientFundsError("Недостаточно средств")

            await self.user_repository.add_balance(user_id=to_user_id, amount=amount)

            return transfer

    @retry_on_transient_db_error(max_attempts=15, delay=0.02)
    async def transfer_serializable_update(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
        amount: Decimal,
        idempotency_key: str,
    ) -> TransferSchema:
        self._validate_transfer(from_user_id, to_user_id)

        async with self.session.begin():
            await self.session.connection(
                execution_options={"isolation_level": "SERIALIZABLE"}
            )
            transfer, already_existed = await self._create_or_get_existing(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                idempotency_key=idempotency_key,
            )

            if already_existed:
                return transfer

            balance = await self.user_repository.get_balance(user_id=from_user_id)

            if balance < amount:
                raise InsufficientFundsError(
                    f"Недостаточно средств: {balance} < {amount}"
                )

            await self._demo_pause()

            await self.user_repository.deduct_balance(
                amount=amount, user_id=from_user_id
            )

            await self.user_repository.add_balance(
                amount=amount,
                user_id=to_user_id,
            )

            return transfer

    async def transfer_deadlock_prone(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
        amount: Decimal,
        idempotency_key: str,
    ) -> TransferSchema:
        self._validate_transfer(from_user_id, to_user_id)

        async with self.session.begin():
            transfer, already_existed = await self._create_or_get_existing(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                idempotency_key=idempotency_key,
            )

            if already_existed:
                return transfer

            await self.user_repository.get_balance_for_update(user_id=from_user_id)

            await self._demo_pause()

            await self.user_repository.get_balance_for_update(user_id=to_user_id)

            await self.user_repository.deduct_balance(
                user_id=from_user_id, amount=amount
            )

            await self.user_repository.add_balance(user_id=to_user_id, amount=amount)

            return transfer

    async def transfer_deadlock_free(
        self,
        from_user_id: UUID,
        to_user_id: UUID,
        amount: Decimal,
        idempotency_key: str,
    ) -> TransferSchema:

        self._validate_transfer(from_user_id, to_user_id)

        first_id, second_id = sorted([from_user_id, to_user_id])

        async with self.session.begin():
            transfer, already_existed = await self._create_or_get_existing(
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                amount=amount,
                idempotency_key=idempotency_key,
            )

            if already_existed:
                return transfer

            await self.user_repository.get_balance_for_update(user_id=first_id)

            await self._demo_pause()

            await self.user_repository.get_balance_for_update(user_id=second_id)

            from_user_balance = await self.user_repository.get_balance(
                user_id=from_user_id
            )
            if from_user_balance < amount:
                raise InsufficientFundsError(
                    f"Недостаточно средств: {from_user_balance} < {amount.quantize(Decimal('0.01'))}"
                )

            await self.user_repository.deduct_balance(
                user_id=from_user_id, amount=amount
            )
            await self.user_repository.add_balance(user_id=to_user_id, amount=amount)

            return transfer
