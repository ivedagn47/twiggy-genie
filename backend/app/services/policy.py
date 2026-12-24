"""Diet and allergen rules (M5). Every path that shows, adds, previews or places a dish uses
dish_violations, so a dish the user must not eat is flagged everywhere and accepted nowhere."""

from app.db.models import Diet, Dish, User, VegType

_DIET_LABEL = {
    Diet.veg: "vegetarian",
    Diet.jain: "Jain",
    Diet.eggetarian: "eggetarian",
    Diet.nonveg: "non-vegetarian",
}


def diet_violation(diet: Diet, dish: Dish) -> str | None:
    label = _DIET_LABEL[diet]
    if diet == Diet.nonveg:
        return None
    if dish.veg_type == VegType.nonveg:
        return f"non-vegetarian dish (your diet: {label})"
    if dish.veg_type == VegType.egg and diet != Diet.eggetarian:
        return f"contains egg (your diet: {label})"
    if diet == Diet.jain and not dish.jain_friendly:
        return "not Jain-friendly"
    return None


def dish_violations(user: User, dish: Dish) -> list[str]:
    reasons = [
        f"contains {a} (your allergen)" for a in sorted(set(dish.allergens) & set(user.allergens))
    ]
    if (d := diet_violation(user.diet, dish)) is not None:
        reasons.append(d)
    return reasons


def violation_code(user: User, dish: Dish) -> str:
    """ALLERGEN_CONFLICT when the dish has one of the user's allergens (it wins if both apply),
    otherwise DIET_CONFLICT. Call only for a dish with violations."""
    return "ALLERGEN_CONFLICT" if set(dish.allergens) & set(user.allergens) else "DIET_CONFLICT"


def matches_diet_filter(diet: Diet, dish: Dish) -> bool:
    """For the search 'diet' filter, which a caller may set independently of the profile."""
    return diet_violation(diet, dish) is None
