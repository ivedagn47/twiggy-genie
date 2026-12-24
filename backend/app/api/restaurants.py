from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, SessionDep
from app.schemas.commerce import MenuOut, SearchFilters, SearchResults
from app.services import catalog

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get("")
async def search_restaurants(
    user: CurrentUser, session: SessionDep, filters: Annotated[SearchFilters, Query()]
) -> SearchResults:
    return await catalog.search(session, user, filters)


@router.get("/{restaurant_id}/menu")
async def get_menu(restaurant_id: str, user: CurrentUser, session: SessionDep) -> MenuOut:
    return await catalog.get_menu(session, user, restaurant_id)
