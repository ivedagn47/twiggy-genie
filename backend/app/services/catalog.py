"""Search and menus. Every dish is returned with its ETA for this user and whether the user's
diet and allergens allow it (flagged, not hidden); ordering paths refuse disallowed dishes."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Dish, Restaurant, User
from app.repositories import catalog as repo
from app.schemas.commerce import (
    DishOut,
    MenuOut,
    RestaurantMatch,
    RestaurantOut,
    SearchFilters,
    SearchResults,
)
from app.services import geo
from app.services.errors import DomainError, not_found
from app.services.policy import dish_violations, matches_diet_filter, violation_code
from app.services.text_safety import clean_description
from app.services.users import CITY_CENTRES


def user_location(user: User) -> tuple[float, float]:
    if user.lat is not None and user.lng is not None:
        return user.lat, user.lng
    if user.city in CITY_CENTRES:
        return CITY_CENTRES[user.city]
    raise DomainError("PROFILE_INCOMPLETE", "set a city or delivery location first", 422)


def travel_for(user: User, restaurant: Restaurant) -> tuple[float, int]:
    lat, lng = user_location(user)
    km = geo.haversine_km(lat, lng, restaurant.lat, restaurant.lng)
    return round(km, 2), geo.travel_minutes(km)


def restaurant_view(user: User, r: Restaurant) -> RestaurantOut:
    km, travel = travel_for(user, r)
    description, redacted = clean_description(r.description)
    return RestaurantOut(
        id=r.id,
        name=r.name,
        city=r.city,
        cuisine=r.cuisine,
        description=description,
        description_redacted=redacted,
        rating=r.rating,
        price_band=r.price_band,
        open_hours=r.open_hours,
        is_open=r.is_open,
        deliverable=r.city == user.city,
        distance_km=km,
        travel_minutes=travel,
    )


def dish_view(user: User, d: Dish, travel: int) -> DishOut:
    reasons = dish_violations(user, d)
    return DishOut(
        id=d.id,
        restaurant_id=d.restaurant_id,
        name=d.name,
        veg_type=d.veg_type,
        jain_friendly=d.jain_friendly,
        spice_level=d.spice_level,
        allergens=list(d.allergens),
        price=d.price,
        prep_minutes=d.prep_minutes,
        rating=d.rating,
        eta_minutes=geo.eta_minutes(d.prep_minutes, travel),
        allowed=not reasons,
        not_allowed_reasons=reasons,
    )


_DISH_ORDER = {
    "rating": lambda d: (not d.allowed, -d.rating, d.price),
    "eta": lambda d: (not d.allowed, d.eta_minutes, -d.rating),
    "price": lambda d: (not d.allowed, d.price, -d.rating),
}
_RESTAURANT_ORDER = {
    "rating": lambda m: (-m.rating, m.min_eta_minutes),
    "eta": lambda m: (m.min_eta_minutes, -m.rating),
    "price": lambda m: (min(d.price for d in m.matching_dishes), -m.rating),
}


async def search(session: AsyncSession, user: User, f: SearchFilters) -> SearchResults:
    """Restaurants in the user's city with at least one dish passing every filter."""
    if not user.city:
        raise DomainError("PROFILE_INCOMPLETE", "set a city first", 422)
    rows = await repo.search_dishes(session, user.city, f)

    by_restaurant: dict[str, tuple[Restaurant, list[Dish]]] = {}
    for dish, restaurant in rows:
        by_restaurant.setdefault(restaurant.id, (restaurant, []))[1].append(dish)

    matches: list[RestaurantMatch] = []
    for restaurant, dishes in by_restaurant.values():
        view = restaurant_view(user, restaurant)
        kept = [
            dv
            for d in dishes
            if f.diet is None or matches_diet_filter(f.diet, d)
            for dv in [dish_view(user, d, view.travel_minutes)]
            if (f.max_eta_minutes is None or dv.eta_minutes <= f.max_eta_minutes)
            and (dv.allowed or not f.allowed_only)
        ]
        if not kept:
            continue
        kept.sort(key=_DISH_ORDER[f.sort])
        matches.append(
            RestaurantMatch(
                **view.model_dump(),
                min_eta_minutes=min(d.eta_minutes for d in kept),
                matching_dish_count=len(kept),
                matching_dishes=kept[: f.dishes_per_restaurant],
            )
        )
    matches.sort(key=_RESTAURANT_ORDER[f.sort])
    return SearchResults(city=user.city, results=matches[: f.limit])


async def get_menu(session: AsyncSession, user: User, restaurant_id: str) -> MenuOut:
    restaurant = await repo.get_restaurant(session, restaurant_id)
    if restaurant is None:
        raise not_found("restaurant", restaurant_id)
    view = restaurant_view(user, restaurant)
    dishes = await repo.menu(session, restaurant_id)
    return MenuOut(
        restaurant=view, dishes=[dish_view(user, d, view.travel_minutes) for d in dishes]
    )


def ensure_orderable(user: User, restaurant: Restaurant) -> None:
    """Closed or out-of-city restaurants can't take orders. Checked on add, preview and place."""
    if restaurant.city != user.city:
        raise DomainError(
            "OUT_OF_DELIVERY_AREA",
            f"{restaurant.name} is in {restaurant.city}; you can order only in {user.city}",
            422,
            restaurant_id=restaurant.id,
        )
    if not restaurant.is_open:
        raise DomainError(
            "RESTAURANT_CLOSED",
            f"{restaurant.name} is closed and can't take orders",
            409,
            restaurant_id=restaurant.id,
        )


def ensure_allowed(user: User, dish: Dish) -> None:
    """Refuse a dish that breaks the user's diet (DIET_CONFLICT) or contains one of their
    allergens (ALLERGEN_CONFLICT)."""
    reasons = dish_violations(user, dish)
    if reasons:
        raise DomainError(
            violation_code(user, dish),
            f"{dish.name} can't be ordered: {'; '.join(reasons)}",
            422,
            dish_id=dish.id,
            reasons=reasons,
        )
