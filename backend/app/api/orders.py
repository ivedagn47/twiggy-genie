import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.schemas.commerce import OrderOut, OrderPreviewOut, PlaceOrderIn
from app.services import orders

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview")
async def preview_order(user: CurrentUser, session: SessionDep) -> OrderPreviewOut:
    return await orders.preview_order(session, user)


@router.post("", status_code=status.HTTP_201_CREATED)
async def place_order(body: PlaceOrderIn, user: CurrentUser, session: SessionDep) -> OrderOut:
    return await orders.place_order(session, user, body.confirmation_id, body.high_value_ack)


@router.get("")
async def list_orders(
    user: CurrentUser, session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[OrderOut]:
    return await orders.list_orders(session, user, limit)


@router.get("/{order_id}")
async def track_order(order_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> OrderOut:
    return await orders.track_order(session, user, order_id)


@router.post("/{order_id}/cancel")
async def cancel_order(order_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> OrderOut:
    return await orders.cancel_order(session, user, order_id)
