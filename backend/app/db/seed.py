"""Load the dataset into Postgres. Idempotent: upserts by dataset id.

Run from backend/: uv run python -m app.db.seed
"""

import asyncio
import json

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Dish, Restaurant
from app.db.session import SessionLocal, engine


def _load(name: str) -> list[dict]:
    return json.loads((get_settings().dataset_dir / name).read_text())


async def load_dataset(session: AsyncSession) -> None:
    for model, rows in ((Restaurant, _load("restaurants.json")), (Dish, _load("dishes.json"))):
        stmt = insert(model).values(rows)
        update = {c: stmt.excluded[c] for c in rows[0] if c != "id"}
        await session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=update))


async def seed() -> None:
    async with SessionLocal() as s, s.begin():
        await load_dataset(s)

    async with SessionLocal() as s:
        n_r = await s.scalar(select(func.count()).select_from(Restaurant))
        n_d = await s.scalar(select(func.count()).select_from(Dish))
    await engine.dispose()
    print(f"seeded {n_r} restaurants, {n_d} dishes")


if __name__ == "__main__":
    asyncio.run(seed())
