"""preview_order -> place_order, and the order lifecycle.

place_order only succeeds with a confirmation id from preview_order that belongs to the user,
is unused, unexpired and still matches the cart. Status is derived from placed_at and the
clock (no background worker); every status reached is written to order_events.
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import get_settings
from app.db.models import Order, OrderConfirmation, OrderStatus, User
from app.repositories import carts as cart_repo
from app.repositories import catalog as catalog_repo
from app.repositories import orders as repo
from app.schemas.commerce import Notice, OrderEventOut, OrderItemOut, OrderOut, OrderPreviewOut
from app.services import geo
from app.services.catalog import ensure_allowed, ensure_orderable, travel_for, user_location
from app.services.errors import DomainError, not_found

STAGES = [
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
]
CANCELLABLE = {OrderStatus.PLACED, OrderStatus.ACCEPTED}


# ---------- preview and place ----------


def cart_hash(pairs: list[tuple[str, int]]) -> str:
    """SHA-256 of the cart's sorted (dish_id, quantity) pairs. Stored on the confirmation at
    preview; place_order recomputes it and refuses if the cart changed."""
    return hashlib.sha256(json.dumps(sorted(pairs)).encode()).hexdigest()


async def preview_order(session: AsyncSession, user: User) -> OrderPreviewOut:
    s = get_settings()
    cart = await cart_repo.get_cart(session, user.id)
    items = await cart_repo.items(session, user.id)
    if cart is None or cart.restaurant_id is None or not items:
        raise DomainError("CART_EMPTY", "the cart is empty", 409)
    restaurant = await catalog_repo.get_restaurant(session, cart.restaurant_id)
    assert restaurant is not None
    ensure_orderable(user, restaurant)
    dishes = await catalog_repo.get_dishes(session, [i.dish_id for i in items])
    for dish in dishes.values():
        ensure_allowed(user, dish)

    lines = [
        OrderItemOut(
            dish_id=i.dish_id,
            name=dishes[i.dish_id].name,
            price=dishes[i.dish_id].price,
            quantity=i.quantity,
            line_total=dishes[i.dish_id].price * i.quantity,
        )
        for i in items
    ]
    total = sum(line.line_total for line in lines)
    _, travel = travel_for(user, restaurant)
    eta = geo.eta_minutes(max(d.prep_minutes for d in dishes.values()), travel)
    lat, lng = user_location(user)
    over_budget = user.budget is not None and total > user.budget
    high_value = total > s.high_value_threshold
    now = clock.now()

    conf = OrderConfirmation(
        user_id=user.id,
        restaurant_id=restaurant.id,
        total=total,
        cart_hash=cart_hash([(i.dish_id, i.quantity) for i in items]),
        expires_at=now + timedelta(seconds=s.confirmation_ttl_seconds),
        snapshot={
            "restaurant_name": restaurant.name,
            "items": [line.model_dump() for line in lines],
            "eta_minutes": eta,
            "delivery": {"address": user.address, "lat": lat, "lng": lng},
        },
    )
    session.add(conf)
    await session.commit()

    warnings: list[Notice] = []
    if over_budget:
        warnings.append(
            Notice(
                code="OVER_BUDGET",
                message=f"total INR {total} is above your budget of INR {user.budget}",
            )
        )
    if high_value:
        warnings.append(
            Notice(
                code="HIGH_VALUE_ACK_REQUIRED",
                message=f"total is above INR {s.high_value_threshold}: ask the user again, "
                "then place with high_value_ack=true",
            )
        )
    return OrderPreviewOut(
        confirmation_id=conf.id,
        expires_at=conf.expires_at,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=lines,
        total=total,
        eta_minutes=eta,
        delivery_address=user.address,
        budget=user.budget,
        over_budget=over_budget,
        requires_high_value_ack=high_value,
        warnings=warnings,
    )


async def place_order(
    session: AsyncSession, user: User, confirmation_id: uuid.UUID, high_value_ack: bool = False
) -> OrderOut:
    now = clock.now()
    conf = await repo.get_confirmation(session, confirmation_id)
    if conf is None or conf.user_id != user.id:
        raise DomainError(
            "CONFIRMATION_INVALID", "unknown confirmation id; call preview_order first", 404
        )
    if conf.used_at is not None:
        raise DomainError("CONFIRMATION_USED", "this confirmation id was already used", 409)
    if conf.expires_at <= now:
        raise DomainError(
            "CONFIRMATION_EXPIRED", "this confirmation id has expired; preview again", 410
        )

    await cart_repo.get_or_create_cart(session, user.id)  # locks the cart until commit
    snapshot_items = conf.snapshot["items"]
    current = [(i.dish_id, i.quantity) for i in await cart_repo.items(session, user.id)]
    if cart_hash(current) != conf.cart_hash:
        raise DomainError(
            "CONFIRMATION_STALE", "the cart changed after the preview; preview again", 409
        )

    restaurant = await catalog_repo.get_restaurant(session, conf.restaurant_id)
    assert restaurant is not None
    ensure_orderable(user, restaurant)
    dishes = await catalog_repo.get_dishes(session, [i["dish_id"] for i in snapshot_items])
    for dish in dishes.values():
        ensure_allowed(user, dish)

    if conf.total > get_settings().high_value_threshold and not high_value_ack:
        raise DomainError(
            "HIGH_VALUE_ACK_REQUIRED",
            f"total INR {conf.total} is above INR {get_settings().high_value_threshold}: "
            "confirm with the user again and resend with high_value_ack=true",
            409,
        )
    if not await repo.consume_confirmation(session, conf.id, user.id, now):
        raise DomainError("CONFIRMATION_USED", "this confirmation id was already used", 409)

    delivery = conf.snapshot["delivery"]
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        status=OrderStatus.PLACED,
        items=snapshot_items,  # prices as previewed; later menu changes don't alter the order
        total=conf.total,
        eta_minutes=conf.snapshot["eta_minutes"],
        delivery_address=delivery["address"],
        delivery_lat=delivery["lat"],
        delivery_lng=delivery["lng"],
        placed_at=now,
    )
    session.add(order)
    await session.flush()
    await repo.add_events(session, order.id, [(OrderStatus.PLACED, now)])
    await cart_repo.clear(session, user.id)
    await session.commit()
    return await _order_view(session, order)


# ---------- lifecycle ----------


ACCEPT_AFTER_MIN = 1
PREPARING_AFTER_MIN = 2


def stage_offsets(prep_minutes: int, eta_minutes: int) -> list[float]:
    """Minutes after placing at which each stage in STAGES is reached, from the order's own
    times: out for delivery once the food is prepared, delivered at the ETA."""
    out = max(prep_minutes, PREPARING_AFTER_MIN + 1)
    delivered = max(eta_minutes, out + 1)
    return [0, ACCEPT_AFTER_MIN, PREPARING_AFTER_MIN, out, delivered]


def _reached(order: Order, prep_minutes: int) -> list[tuple[OrderStatus, datetime]]:
    speedup = get_settings().sim_speedup
    end = order.cancelled_at or clock.now()
    offsets = stage_offsets(prep_minutes, order.eta_minutes)
    reached = [
        (s, order.placed_at + timedelta(minutes=m / speedup))
        for s, m in zip(STAGES, offsets, strict=True)
    ]
    reached = [(s, at) for s, at in reached if at <= end]
    if order.cancelled_at is not None:
        reached.append((OrderStatus.CANCELLED, order.cancelled_at))
    return reached


async def _sync(session: AsyncSession, order: Order) -> None:
    """Bring status and order_events up to date with the clock."""
    dishes = await catalog_repo.get_dishes(session, [i["dish_id"] for i in order.items])
    prep = max((d.prep_minutes for d in dishes.values()), default=0)
    reached = _reached(order, prep)
    await repo.add_events(session, order.id, reached)
    order.status = reached[-1][0]


async def _order_view(session: AsyncSession, order: Order) -> OrderOut:
    restaurant = await catalog_repo.get_restaurant(session, order.restaurant_id)
    events = await repo.events(session, order.id)
    return OrderOut(
        id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name if restaurant else order.restaurant_id,
        status=order.status,
        items=[OrderItemOut(**i) for i in order.items],
        total=order.total,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
        cancelled_at=order.cancelled_at,
        can_cancel=order.status in CANCELLABLE,
        events=[OrderEventOut(status=e.status, at=e.at) for e in events],
    )


async def track_order(
    session: AsyncSession, user: User, order_id: uuid.UUID | None = None
) -> OrderOut:
    """One order's status and history; without an id, the user's most recent order."""
    if order_id is None:
        order = await repo.latest_order(session, user.id)
        if order is None:
            raise DomainError("ORDER_NOT_FOUND", "you have no orders yet", 404)
    else:
        order = await repo.get_order(session, order_id, user.id)
        if order is None:
            raise not_found("order", order_id)
    await _sync(session, order)
    await session.commit()
    return await _order_view(session, order)


async def list_orders(session: AsyncSession, user: User, limit: int = 20) -> list[OrderOut]:
    orders = await repo.list_orders(session, user.id, limit)
    for order in orders:
        await _sync(session, order)
    await session.commit()
    return [await _order_view(session, o) for o in orders]


async def cancel_order(session: AsyncSession, user: User, order_id: uuid.UUID) -> OrderOut:
    order = await repo.get_order(session, order_id, user.id)
    if order is None:
        raise not_found("order", order_id)
    await _sync(session, order)
    if order.status not in CANCELLABLE:
        await session.commit()
        raise DomainError(
            "ORDER_NOT_CANCELLABLE",
            f"order is {order.status.value}; it can be cancelled only before PREPARING",
            409,
            status=order.status.value,
        )
    now = clock.now()
    order.cancelled_at = now
    order.status = OrderStatus.CANCELLED
    await repo.add_events(session, order.id, [(OrderStatus.CANCELLED, now)])
    await session.commit()
    return await _order_view(session, order)
