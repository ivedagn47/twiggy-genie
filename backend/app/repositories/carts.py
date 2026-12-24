import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Cart, CartItem


async def get_cart(session: AsyncSession, user_id: uuid.UUID, *, lock: bool = False) -> Cart | None:
    stmt = select(Cart).where(Cart.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def get_or_create_cart(session: AsyncSession, user_id: uuid.UUID) -> Cart:
    """Locks the user's cart row so concurrent cart writes for one user are serialised."""
    await session.execute(insert(Cart).values(user_id=user_id).on_conflict_do_nothing())
    cart = await get_cart(session, user_id, lock=True)
    assert cart is not None
    return cart


async def items(session: AsyncSession, user_id: uuid.UUID) -> Sequence[CartItem]:
    rows = await session.scalars(
        select(CartItem).where(CartItem.user_id == user_id).order_by(CartItem.dish_id)
    )
    return rows.all()


async def get_item(session: AsyncSession, user_id: uuid.UUID, dish_id: str) -> CartItem | None:
    return await session.get(CartItem, (user_id, dish_id))


async def delete_item(session: AsyncSession, user_id: uuid.UUID, dish_id: str) -> None:
    await session.execute(
        delete(CartItem).where(CartItem.user_id == user_id, CartItem.dish_id == dish_id)
    )


async def clear(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(delete(CartItem).where(CartItem.user_id == user_id))
    cart = await get_cart(session, user_id)
    if cart is not None:
        cart.restaurant_id = None
