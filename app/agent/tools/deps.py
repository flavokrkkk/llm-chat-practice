from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.redis.cache import RedisCache


@dataclass(frozen=True)
class ToolDeps:
    """Долгоживущие зависимости инструментов агента."""

    session_factory: async_sessionmaker[AsyncSession]
    cache: RedisCache
    currency: str
    transfer_demo_delay: float
    confirmation_ttl_seconds: int
    max_amount_per_transfer: Decimal
