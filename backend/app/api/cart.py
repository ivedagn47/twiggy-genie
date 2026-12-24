from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep
from app.schemas.commerce import AddToCartIn, CartOut, SetQuantityIn
from app.services import cart

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("")
async def view_cart(user: CurrentUser, session: SessionDep) -> CartOut:
    return await cart.view_cart(session, user)


@router.post("/items")
async def add_to_cart(body: AddToCartIn, user: CurrentUser, session: SessionDep) -> CartOut:
    return await cart.add_to_cart(session, user, body.dish_id, body.quantity)


@router.patch("/items/{dish_id}")
async def set_quantity(
    dish_id: str, body: SetQuantityIn, user: CurrentUser, session: SessionDep
) -> CartOut:
    return await cart.set_quantity(session, user, dish_id, body.quantity)


@router.delete("/items/{dish_id}")
async def remove_item(dish_id: str, user: CurrentUser, session: SessionDep) -> CartOut:
    return await cart.set_quantity(session, user, dish_id, 0)


@router.delete("")
async def clear_cart(user: CurrentUser, session: SessionDep) -> CartOut:
    return await cart.clear_cart(session, user)
