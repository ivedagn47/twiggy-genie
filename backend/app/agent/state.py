"""Genie's graph state and the structured outputs the LLM fills in."""

from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field, model_validator

IntentKind = Literal[
    "order",
    "browse",
    "edit_cart",
    "view_cart",
    "checkout",
    "track",
    "cancel",
    "set_limits",
    "other",
]


NULL_STRINGS = {"none", "null", "nil", "n/a", ""}


def drop_null_strings(args: dict) -> dict:
    """Some models write the string "None" / "null" for an empty field. Treat those as absent."""
    return {
        k: v
        for k, v in args.items()
        if not (v is None or (isinstance(v, str) and v.strip().lower() in NULL_STRINGS))
    }


class Intent(BaseModel):
    """What the user's latest message asks for. Filled in by the understand node's LLM."""

    @model_validator(mode="before")
    @classmethod
    def _null_strings(cls, data: object) -> object:
        return drop_null_strings(data) if isinstance(data, dict) else data

    intent: IntentKind = Field(
        description=(
            "order: wants food added to the cart (find + add), including vague wishes with "
            "nothing specific ('something nice', 'I'm hungry', 'surprise me'). "
            "browse: only wants to see options, not order yet. "
            "edit_cart: change items already in the cart (quantity, remove, swap). "
            "view_cart: wants to see the cart. checkout: wants to order what's already in the cart. "
            "track: order status. cancel: cancel an order. "
            "set_limits: only states or changes a limit, with no dish or other request "
            "(e.g. 'my budget is 600', 'I'm vegetarian', 'needs to arrive in 20 min', "
            "'no dairy'). other: anything else."
        )
    )
    has_food_signal: bool = Field(
        description="True if the message names any food, dish, cuisine, diet, meal, price or delivery-time limit"
    )
    refers_to_cart: bool = Field(
        description="True if it refers to something already chosen, e.g. 'make it two', 'swap the paneer'"
    )
    accepts_suggestion: bool = Field(
        False,
        description=(
            "True if the message agrees to something Genie offered in its last reply "
            "('yes', 'sure, show me', 'ok do that'). Then fill intent and dish_query from "
            "what Genie offered, not from the user's original request."
        ),
    )
    dish_query: str | None = Field(
        None, description="A specific dish the user named, e.g. 'paneer biryani'"
    )
    restaurant_query: str | None = Field(None, description="A restaurant the user named")
    order_id: str | None = Field(None, description="An order id the user gave, if any")
    max_total: int | None = Field(None, description="Spending limit stated in this message, INR")
    max_eta_minutes: int | None = Field(
        None, description="Delivery time limit stated in this message"
    )
    extra_allergens: list[str] = Field(
        default_factory=list, description="Ingredients the user says to avoid in this message"
    )
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = Field(
        None, description="A diet the user states for this request, e.g. 'I am vegetarian' -> veg"
    )


class ReplyDecision(BaseModel):
    """How the user answered a yes/no question from Genie."""

    decision: Literal["yes", "no", "change"] = Field(
        description="yes: clearly agrees. no: clearly declines. change: asks for something different."
    )


class GenieState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    intent: dict | None
    constraints: dict  # max_total, max_eta_minutes, extra_allergens, diet: enforced in code
    clarified: bool  # one clarifying question already asked for the current request
    clarify: dict | None  # {reason, options}
    route: str | None
    pending: dict | None  # what a pause is waiting for: place, high_value, cancel, switch
    cart_changed: bool
    constraint_retry: bool
