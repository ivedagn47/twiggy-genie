from collections.abc import Sequence

from sqlalchemy import Row, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Dish, Restaurant
from app.schemas.commerce import SearchFilters


async def get_restaurant(session: AsyncSession, restaurant_id: str) -> Restaurant | None:
    return await session.get(Restaurant, restaurant_id)


async def get_dish(session: AsyncSession, dish_id: str) -> Dish | None:
    return await session.get(Dish, dish_id)


async def get_dishes(session: AsyncSession, dish_ids: Sequence[str]) -> dict[str, Dish]:
    rows = await session.scalars(select(Dish).where(Dish.id.in_(dish_ids)))
    return {d.id: d for d in rows}


async def menu(session: AsyncSession, restaurant_id: str) -> Sequence[Dish]:
    rows = await session.scalars(
        select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)
    )
    return rows.all()


async def search_dishes(
    session: AsyncSession, city: str, f: SearchFilters
) -> Sequence[Row[tuple[Dish, Restaurant]]]:
    """SQL-side filters: city, cuisine, text, price, rating, spice, allergens, open.
    Diet, ETA and the user's own rules are applied in the service."""
    stmt = (
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == city)
    )
    if f.open_only:
        stmt = stmt.where(Restaurant.is_open)
    if f.cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == f.cuisine.strip().lower())
    if f.q:
        like = f"%{f.q.strip()}%"
        stmt = stmt.where(
            or_(Restaurant.name.ilike(like), Restaurant.cuisine.ilike(like), Dish.name.ilike(like))
        )
    if f.min_price is not None:
        stmt = stmt.where(Dish.price >= f.min_price)
    if f.max_price is not None:
        stmt = stmt.where(Dish.price <= f.max_price)
    if f.min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= f.min_rating)
    if f.min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= f.min_spice)
    if f.max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= f.max_spice)
    if f.exclude_allergens:
        stmt = stmt.where(~Dish.allergens.overlap(f.exclude_allergens))
    return (await session.execute(stmt)).all()
