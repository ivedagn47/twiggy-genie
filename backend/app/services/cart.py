"""One open cart per user, with items from one restaurant at a time."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import CartItem, User
from app.repositories import carts as repo
from app.repositories import catalog as catalog_repo
from app.schemas.commerce import CartItemOut, CartOut, Notice
from app.services import geo
from app.services.catalog import ensure_allowed, ensure_orderable, restaurant_view
from app.services.errors import DomainError, not_found
from app.services.policy import dish_violations, violation_code

MAX_QUANTITY = 20


async def view_cart(session: AsyncSession, user: User) -> CartOut:
    cart = await repo.get_cart(session, user.id)
    items = await repo.items(session, user.id)
    budget = user.budget
    if cart is None or cart.restaurant_id is None or not items:
        return CartOut(
            restaurant=None,
            items=[],
            item_count=0,
            subtotal=0,
            eta_minutes=None,
            budget=budget,
            over_budget=False,
            requires_high_value_ack=False,
            warnings=[],
        )

    restaurant = await catalog_repo.get_restaurant(session, cart.restaurant_id)
    assert restaurant is not None
    view = restaurant_view(user, restaurant)
    dishes = await catalog_repo.get_dishes(session, [i.dish_id for i in items])

    lines: list[CartItemOut] = []
    warnings: list[Notice] = []
    for item in items:
        dish = dishes[item.dish_id]
        reasons = dish_violations(user, dish)
        if reasons:
            warnings.append(
                Notice(
                    code=violation_code(user, dish),
                    message=f"{dish.name} can't be ordered: {'; '.join(reasons)}",
                )
            )
        lines.append(
            CartItemOut(
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                quantity=item.quantity,
                line_total=dish.price * item.quantity,
                allowed=not reasons,
                not_allowed_reasons=reasons,
            )
        )
    subtotal = sum(line.line_total for line in lines)
    over_budget = budget is not None and subtotal > budget
    high_value = subtotal > get_settings().high_value_threshold
    if not restaurant.is_open:
        warnings.append(
            Notice(
                code="RESTAURANT_CLOSED",
                message=f"{restaurant.name} is closed and can't take orders",
            )
        )
    if not view.deliverable:
        warnings.append(
            Notice(code="OUT_OF_DELIVERY_AREA", message=f"{restaurant.name} is outside your city")
        )
    if over_budget:
        warnings.append(
            Notice(
                code="OVER_BUDGET",
                message=f"subtotal INR {subtotal} is above your budget of INR {budget}",
            )
        )
    if high_value:
        warnings.append(
            Notice(
                code="HIGH_VALUE_ACK_REQUIRED",
                message=f"subtotal is above INR {get_settings().high_value_threshold}: "
                "needs a second confirmation",
            )
        )

    return CartOut(
        restaurant=view,
        items=lines,
        item_count=sum(i.quantity for i in items),
        subtotal=subtotal,
        eta_minutes=geo.eta_minutes(
            max(dishes[i.dish_id].prep_minutes for i in items), view.travel_minutes
        ),
        budget=budget,
        over_budget=over_budget,
        requires_high_value_ack=high_value,
        warnings=warnings,
    )


async def add_to_cart(
    session: AsyncSession, user: User, dish_id: str, quantity: int = 1
) -> CartOut:
    dish = await catalog_repo.get_dish(session, dish_id)
    if dish is None:
        raise not_found("dish", dish_id)
    restaurant = await catalog_repo.get_restaurant(session, dish.restaurant_id)
    assert restaurant is not None
    ensure_orderable(user, restaurant)
    ensure_allowed(user, dish)

    cart = await repo.get_or_create_cart(session, user.id)
    existing = await repo.items(session, user.id)
    if existing and cart.restaurant_id not in (None, dish.restaurant_id):
        current = await catalog_repo.get_restaurant(session, cart.restaurant_id)
        raise DomainError(
            "CART_RESTAURANT_CONFLICT",
            f"your cart has items from {current.name if current else cart.restaurant_id}; "
            "clear the cart before adding from another restaurant",
            409,
            cart_restaurant_id=cart.restaurant_id,
            dish_restaurant_id=dish.restaurant_id,
        )

    item = await repo.get_item(session, user.id, dish_id)
    new_quantity = quantity + (item.quantity if item else 0)
    if new_quantity > MAX_QUANTITY:
        raise DomainError("QUANTITY_LIMIT", f"at most {MAX_QUANTITY} of one dish", 422)
    if item:
        item.quantity = new_quantity
    else:
        session.add(CartItem(user_id=user.id, dish_id=dish_id, quantity=quantity))
    cart.restaurant_id = dish.restaurant_id
    await session.commit()
    return await view_cart(session, user)


async def set_quantity(session: AsyncSession, user: User, dish_id: str, quantity: int) -> CartOut:
    """Set an item's quantity; 0 removes it."""
    cart = await repo.get_or_create_cart(session, user.id)
    item = await repo.get_item(session, user.id, dish_id)
    if item is None:
        raise not_found("cart_item", dish_id)
    if quantity == 0:
        await repo.delete_item(session, user.id, dish_id)
        if not await repo.items(session, user.id):
            cart.restaurant_id = None
    else:
        if quantity > item.quantity:
            dish = await catalog_repo.get_dish(session, dish_id)
            assert dish is not None
            ensure_allowed(user, dish)
        item.quantity = quantity
    await session.commit()
    return await view_cart(session, user)


async def clear_cart(session: AsyncSession, user: User) -> CartOut:
    await repo.get_or_create_cart(session, user.id)
    await repo.clear(session, user.id)
    await session.commit()
    return await view_cart(session, user)
