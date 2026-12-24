import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, OrderConfirmation, OrderEvent, OrderStatus


async def get_confirmation(
    session: AsyncSession, confirmation_id: uuid.UUID
) -> OrderConfirmation | None:
    return await session.get(OrderConfirmation, confirmation_id)


async def consume_confirmation(
    session: AsyncSession, confirmation_id: uuid.UUID, user_id: uuid.UUID, now: datetime
) -> bool:
    """Mark a confirmation used. Atomic, so two concurrent place_order calls can't both win."""
    result = await session.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.used_at.is_(None),
            OrderConfirmation.expires_at > now,
        )
        .values(used_at=now)
        .returning(OrderConfirmation.id)
    )
    return result.scalar_one_or_none() is not None


async def get_order(session: AsyncSession, order_id: uuid.UUID, user_id: uuid.UUID) -> Order | None:
    return await session.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))


async def latest_order(session: AsyncSession, user_id: uuid.UUID) -> Order | None:
    return await session.scalar(
        select(Order).where(Order.user_id == user_id).order_by(Order.placed_at.desc()).limit(1)
    )


async def list_orders(session: AsyncSession, user_id: uuid.UUID, limit: int) -> Sequence[Order]:
    rows = await session.scalars(
        select(Order).where(Order.user_id == user_id).order_by(Order.placed_at.desc()).limit(limit)
    )
    return rows.all()


async def add_events(
    session: AsyncSession, order_id: uuid.UUID, events: Sequence[tuple[OrderStatus, datetime]]
) -> None:
    if events:
        await session.execute(
            insert(OrderEvent)
            .values([{"order_id": order_id, "status": s, "at": at} for s, at in events])
            .on_conflict_do_nothing(constraint="uq_order_events_order_status")
        )


async def events(session: AsyncSession, order_id: uuid.UUID) -> Sequence[OrderEvent]:
    rows = await session.scalars(
        select(OrderEvent)
        .where(OrderEvent.order_id == order_id)
        .order_by(OrderEvent.at, OrderEvent.id)
    )
    return rows.all()
