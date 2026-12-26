"""Genie's LangGraph.

The LLM works in three places only: `understand` (what does the user want), `act` (search and
edit the cart with tools) and the yes/no classification inside the await nodes. Everything
else is a fixed route written in code:

    understand -> clarify | fallback | act | track | show_cart | checkout | cancel_prepare
    act -> check_constraints -> preview -> await_confirm (pause) -> place
                                               \\-> await_high_value (pause, above INR 2,000) -> place

place_order is reachable only from the await nodes, so Genie can't order without a yes. The
server's confirmation check in place_order is the safety net behind this.
"""

import re
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.agent import prompts
from app.agent.llm import GenieLLM, RunMetrics
from app.agent.state import GenieState, Intent
from app.agent.tools import McpToolbox, ToolOutcome
from app.core.config import get_settings
from app.db.models import Diet, VegType
from app.schemas.auth import normalise_allergens
from app.services.policy import diet_violation

ACT_TOOLS = ["search_restaurants", "get_menu", "view_cart", "add_to_cart", "update_cart_item"]
BROWSE_TOOLS = ["search_restaurants", "get_menu", "view_cart"]
CHECK_PREFIX = "check-"  # ids of system-check notes, hidden from the understand node


@dataclass
class GenieContext:
    llm: GenieLLM
    tools: McpToolbox
    metrics: RunMetrics
    profile: dict  # diet, allergens, city, budget


Rt = Runtime[GenieContext]


# ---------- helpers ----------


def _status(text: str) -> None:
    """What Genie is doing right now, shown while no text is streaming yet."""
    get_stream_writer()({"type": "status", "text": text})


def _say(text: str) -> AIMessage:
    # Streamed as its own paragraph: a fixed message often follows the LLM's text in the same
    # reply bubble, and without the break they run together ("budget.Here's your order").
    get_stream_writer()({"type": "text", "delta": "\n\n" + text})
    return AIMessage(content=text)


def _chunk_text(chunk: BaseMessage | None) -> str:
    if chunk is None:
        return ""
    if isinstance(chunk.content, str):
        return chunk.content
    return "".join(p.get("text", "") for p in chunk.content if isinstance(p, dict))


def _text_history(
    messages: list[BaseMessage], *, include_checks: bool, limit: int = 12
) -> list[BaseMessage]:
    """Earlier turns as plain text: no tool calls, so any tool binding is safe to use with them."""
    out: list[BaseMessage] = []
    for m in messages:
        if isinstance(m, HumanMessage):
            if include_checks or not str(m.id or "").startswith(CHECK_PREFIX):
                out.append(HumanMessage(content=m.content))
        elif isinstance(m, AIMessage) and not m.tool_calls and _chunk_text(m):
            out.append(AIMessage(content=_chunk_text(m)))
    return out[-limit:]


def _profile_line(p: dict) -> str:
    allergens = ", ".join(p["allergens"]) or "none"
    budget = (
        f"INR {p['budget']} (a default preference, not a limit: an amount or quantity the user "
        "asks for overrides it)"
        if p.get("budget")
        else "none"
    )
    return f"diet {p['diet']}; allergens {allergens}; city {p['city']}; default budget {budget}"


def _constraints_line(c: dict) -> str:
    parts = []
    if c.get("max_total"):
        parts.append(f"total at most INR {c['max_total']}")
    if c.get("max_eta_minutes"):
        parts.append(f"delivered within {c['max_eta_minutes']} min")
    if c.get("extra_allergens"):
        parts.append(f"avoid {', '.join(c['extra_allergens'])}")
    if c.get("diet"):
        parts.append(f"diet {c['diet']}")
    return "; ".join(parts) or "none"


def _apply_constraints(name: str, args: dict, c: dict) -> dict:
    """Request limits are added to every search in code, whatever the LLM asked for."""
    if name != "search_restaurants":
        return args
    args = dict(args)
    args.setdefault("allowed_only", True)
    if c.get("max_total"):
        args["max_price"] = min(args.get("max_price") or c["max_total"], c["max_total"])
    if c.get("max_eta_minutes"):
        args["max_eta_minutes"] = min(
            args.get("max_eta_minutes") or c["max_eta_minutes"], c["max_eta_minutes"]
        )
    if c.get("extra_allergens"):
        args["exclude_allergens"] = sorted(
            set(args.get("exclude_allergens") or []) | set(c["extra_allergens"])
        )
    if c.get("diet"):
        args["diet"] = c["diet"]
    return args


def _base_name(dish_name: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*$", "", dish_name).strip()


async def _dish_options(tools: McpToolbox, query: str) -> list[str]:
    """Distinct allowed dishes (ignoring size/variant suffixes) whose name contains the query."""
    found = await tools.call(
        "search_restaurants",
        {"q": query, "allowed_only": True, "limit": 50, "dishes_per_restaurant": 25},
    )
    if not found.ok:
        return []
    words = query.lower().split()
    names: dict[str, str] = {}
    for r in found.data["results"]:
        for d in r["matching_dishes"]:
            base = _base_name(d["name"])
            if all(w in base.lower() for w in words):
                names.setdefault(base.lower(), base)
    return list(names.values())


def _uuid_or_none(value: str | None) -> str | None:
    try:
        return str(uuid.UUID(value)) if value else None
    except ValueError:
        return None


# ---------- understand and route ----------


async def understand(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    history = _text_history(state.get("messages", []), include_checks=False)
    _status("Understanding your request…")
    intent = await ctx.llm.understand(
        history, f"User profile: {_profile_line(ctx.profile)}", ctx.metrics
    )
    clarified = bool(state.get("clarified"))

    fresh = (
        intent.intent in ("order", "browse")
        and (intent.has_food_signal or intent.dish_query)
        and not intent.refers_to_cart
        and not intent.accepts_suggestion  # "yes" to an offer keeps the request's limits
        and not clarified  # an answer to Genie's question keeps the original request's limits
    )
    c = {} if fresh else dict(state.get("constraints") or {})
    if intent.max_total:
        c["max_total"] = intent.max_total
    if intent.max_eta_minutes:
        c["max_eta_minutes"] = intent.max_eta_minutes
    if intent.extra_allergens:
        c["extra_allergens"] = sorted(
            set(c.get("extra_allergens", [])) | set(normalise_allergens(intent.extra_allergens))
        )
    if intent.diet:
        c["diet"] = intent.diet

    route, clarify = await _route(intent, clarified, ctx.tools)
    return {
        "intent": intent.model_dump(),
        "constraints": c,
        "route": route,
        "clarify": clarify,
        "constraint_retry": False,
        "cart_changed": False,
    }


async def _route(intent: Intent, clarified: bool, tools: McpToolbox) -> tuple[str, dict | None]:
    """Ask versus act, as rules. Ask at most one question per request."""
    fixed = {
        "other": "fallback",
        "track": "track",
        "cancel": "cancel_prepare",
        "view_cart": "show_cart",
        "checkout": "checkout",
        "set_limits": "set_limits",
    }
    if intent.intent in fixed:
        return fixed[intent.intent], None

    edit = intent.intent == "edit_cart" or (intent.intent == "order" and intent.refers_to_cart)
    if not edit:
        specific = intent.has_food_signal or intent.dish_query or intent.restaurant_query
        if not specific and not clarified:
            return "clarify", {"reason": "vague"}  # rule (a): nothing to go on
        if (
            intent.intent == "order"
            and intent.dish_query
            and not intent.restaurant_query
            and not clarified
        ):
            options = await _dish_options(tools, intent.dish_query)
            if len(options) > 1:  # rule (c): the named dish matches several different dishes
                return "clarify", {
                    "reason": "ambiguous",
                    "query": intent.dish_query,
                    "options": options[:5],
                }
        return "act", None

    if not clarified:
        cart = await tools.call("view_cart")
        if cart.ok and not cart.data["items"]:
            return "clarify", {"reason": "nothing_to_edit"}  # rule (b): nothing to edit
    return "act", None


async def clarify(state: GenieState, runtime: Rt) -> dict:
    c = state["clarify"] or {"reason": "vague"}
    text = prompts.CLARIFY[c["reason"]].format(
        query=c.get("query", ""), options=", ".join(c.get("options", []))
    )
    runtime.context.metrics.outcome = "clarify"
    return {"messages": [_say(text)], "clarified": True, "clarify": None, "route": END}


def _limits_text(c: dict) -> str:
    parts = []
    if c.get("max_total"):
        parts.append(f"a total of INR {c['max_total']} or less")
    if c.get("max_eta_minutes"):
        parts.append(f"delivery within {c['max_eta_minutes']} min")
    if c.get("diet"):
        parts.append(f"{c['diet']} only")
    if c.get("extra_allergens"):
        parts.append("no " + ", ".join(c["extra_allergens"]))
    return "; ".join(parts) or "your limits"


async def set_limits(state: GenieState, runtime: Rt) -> dict:
    """A message that only states a limit ("my budget is 600"). The limit was merged into this
    chat's constraints by understand. A cart that exists is re-checked against it (and, if it
    fits, previewed again); otherwise Genie notes it and asks what to find."""
    ctx = runtime.context
    limits = _limits_text(state.get("constraints") or {})
    cart = await ctx.tools.call("view_cart")
    if cart.ok and cart.data["items"]:
        return {
            "messages": [_say(f"Noted: {limits} for this order. Let me check your cart. ")],
            "route": "check_constraints",
        }
    ctx.metrics.outcome = "limits_set"
    return {
        "messages": [_say(f"Noted: {limits} for this chat. What would you like to eat?")],
        "route": END,
    }


async def fallback(state: GenieState, runtime: Rt) -> dict:
    runtime.context.metrics.outcome = "fallback"
    return {"messages": [_say(prompts.FALLBACK)], "route": END}


# ---------- act: the LLM with cart tools ----------


async def act(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    writer = get_stream_writer()
    intent = Intent(**state["intent"])
    browse = intent.intent == "browse"
    allowed = BROWSE_TOOLS if browse else ACT_TOOLS
    c = state.get("constraints") or {}
    system = prompts.ACT.format(
        profile=_profile_line(ctx.profile),
        constraints=_constraints_line(c),
        mode="browse only: show options, don't change the cart"
        if browse
        else "order: build the cart",
    )
    convo: list[BaseMessage] = [
        SystemMessage(content=system),
        *_text_history(state.get("messages", []), include_checks=True),
    ]
    tools = await ctx.tools.schemas(allowed)
    new: list[BaseMessage] = []
    changed = bool(state.get("cart_changed"))
    pending = None

    for round_no in range(get_settings().genie_max_tool_rounds):
        full: AIMessageChunk | None = None
        _status("Thinking…" if round_no == 0 else "Looking at the results…")
        async for chunk in ctx.llm.act(convo + new, tools, ctx.metrics):
            if text := _chunk_text(chunk):
                writer({"type": "text", "delta": text})
            full = chunk if full is None else full + chunk
        # Keep the provider's extra data (Gemini's thought signatures): the next call in this
        # tool loop must send it back, or Gemini rejects the request.
        ai = AIMessage(
            content=full.content if full else "",
            additional_kwargs=full.additional_kwargs if full else {},
            tool_calls=full.tool_calls if full else [],
        )
        new.append(ai)
        if not ai.tool_calls:
            break
        for tc in ai.tool_calls:
            name = tc["name"]
            if name not in allowed:
                out = ToolOutcome(
                    False,
                    {
                        "code": "TOOL_NOT_ALLOWED",
                        "message": f"{name} isn't available to you; the system handles it after the user confirms",
                        "details": {},
                    },
                    "TOOL_NOT_ALLOWED",
                )
                ctx.metrics.tool_calls.append(
                    {
                        "name": name,
                        "args": tc["args"],
                        "ok": False,
                        "code": "TOOL_NOT_ALLOWED",
                        "ms": 0,
                    }
                )
            else:
                out = await ctx.tools.call(name, _apply_constraints(name, tc["args"], c))
            if out.ok and name in ("add_to_cart", "update_cart_item"):
                changed = True
            if out.code == "CART_RESTAURANT_CONFLICT" and pending is None:
                pending = {
                    "kind": "switch",
                    "dish_id": tc["args"].get("dish_id"),
                    "quantity": tc["args"].get("quantity", 1),
                    "message": out.data["message"],
                }
            new.append(ToolMessage(content=out.for_llm(), tool_call_id=tc["id"], name=name))
        if pending:
            break

    last = new[-1] if new else None
    said = isinstance(last, AIMessage) and not last.tool_calls and _chunk_text(last).strip()
    if not pending and not (changed and not browse) and not said:
        # Out of tool rounds, or the model stopped without a word: never end the turn silent.
        new.append(await _closing_reply(ctx, writer, convo + new, tools))

    if pending:
        route = "switch_prepare"
    elif changed and not browse:
        route = "check_constraints"
    else:
        route = END
        ctx.metrics.outcome = "answered"
    return {
        "messages": new,
        "pending": pending,
        "cart_changed": changed,
        "route": route,
        "clarified": False,
    }


async def _closing_reply(ctx, writer, convo: list[BaseMessage], tools: list[dict]) -> AIMessage:
    """One more call that must answer from the results so far; tool calls in it are ignored.
    Falls back to a fixed reply if the model still says nothing."""
    _status("Writing a reply…")
    nudge = HumanMessage(id=f"{CHECK_PREFIX}{uuid.uuid4().hex}", content=prompts.CLOSE)
    parts: list[str] = []
    async for chunk in ctx.llm.act([*convo, nudge], tools, ctx.metrics):
        if text := _chunk_text(chunk):
            writer({"type": "text", "delta": text})
            parts.append(text)
    if "".join(parts).strip():
        return AIMessage(content="".join(parts))
    return _say(prompts.NOTHING_FOUND)


# ---------- request limits, checked in code before any preview ----------


async def check_constraints(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    c = state.get("constraints") or {}
    cart = await ctx.tools.call("view_cart")
    if not cart.ok or not cart.data["items"]:
        ctx.metrics.outcome = "answered"
        return {"route": END}

    problems: list[str] = []
    if c.get("max_total") and cart.data["subtotal"] > c["max_total"]:
        problems.append(f"the total INR {cart.data['subtotal']} is above INR {c['max_total']}")
    if c.get("max_eta_minutes") and (cart.data["eta_minutes"] or 0) > c["max_eta_minutes"]:
        problems.append(
            f"delivery takes {cart.data['eta_minutes']} min, more than {c['max_eta_minutes']}"
        )
    if c.get("extra_allergens") or c.get("diet"):
        menu = await ctx.tools.call("get_menu", {"restaurant_id": cart.data["restaurant"]["id"]})
        dishes = {d["id"]: d for d in menu.data.get("dishes", [])} if menu.ok else {}
        for item in cart.data["items"]:
            d = dishes.get(item["dish_id"])
            if d is None:
                continue
            for a in sorted(set(d["allergens"]) & set(c.get("extra_allergens", []))):
                problems.append(f"{d['name']} contains {a}")
            if c.get("diet"):
                dish = SimpleNamespace(
                    veg_type=VegType(d["veg_type"]), jain_friendly=d["jain_friendly"]
                )
                if reason := diet_violation(Diet(c["diet"]), dish):
                    problems.append(f"{d['name']}: {reason}")

    if not problems:
        return {"route": "preview"}
    if not state.get("constraint_retry"):
        note = HumanMessage(
            id=f"{CHECK_PREFIX}{uuid.uuid4().hex}",
            content="[Genie system check] The cart doesn't meet the request: "
            + "; ".join(problems)
            + ". Fix the cart with the tools, or say plainly that it can't be met.",
        )
        return {"messages": [note], "constraint_retry": True, "route": "act"}
    ctx.metrics.outcome = "constraints_unmet"
    text = (
        "I couldn't put together a cart that meets everything you asked: "
        + "; ".join(problems)
        + ". Want me to relax one of those?"
    )
    return {"messages": [_say(text)], "route": END}


# ---------- preview and the confirmation pauses ----------


async def preview(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    out = await ctx.tools.call("preview_order")
    if not out.ok:
        ctx.metrics.outcome = "preview_failed"
        return {
            "messages": [_say(f"I couldn't prepare the order: {out.data['message']}")],
            "route": END,
        }
    p = out.data
    lines = "\n".join(f"- {i['quantity']} x {i['name']}: INR {i['line_total']}" for i in p["items"])
    notes = "".join(
        f"\nNote: {w['message']}" for w in p["warnings"] if w["code"] != "HIGH_VALUE_ACK_REQUIRED"
    )
    question = "Shall I place this order? (yes / no)"
    text = (
        f"Here's your order from {p['restaurant_name']}:\n\n{lines}\n\n"
        f"**Total: INR {p['total']}**, arriving in about {p['eta_minutes']} min.{notes}\n\n"
        f"{question}"
    )
    ctx.metrics.outcome = "preview"
    pending = {
        "kind": "place",
        "confirmation_id": p["confirmation_id"],
        "total": p["total"],
        "high_value": p["requires_high_value_ack"],
        "question": question,
    }
    return {
        "messages": [_say(text)],
        "pending": pending,
        "route": "await_confirm",
        "cart_changed": False,
        "constraint_retry": False,
    }


async def _decide(state: GenieState, runtime: Rt, payload: dict) -> tuple[str, HumanMessage]:
    """Pause until the user replies, then classify the reply. Nothing runs before interrupt(),
    because LangGraph re-runs the node from the top when it resumes."""
    reply = interrupt(payload)
    ctx = runtime.context
    if isinstance(reply, dict):
        # A button click: an explicit action, no LLM involved. For an order it must carry the
        # confirmation id of the preview being answered; an older button is treated as a no.
        expected = state["pending"].get("confirmation_id")
        if expected and reply.get("confirmation_id") != expected:
            _say("That button belonged to an older preview, so nothing was changed. ")
            return "no", HumanMessage(content="(clicked a button from an older preview)")
        yes = reply.get("action") == "confirm"
        return ("yes" if yes else "no"), HumanMessage(content="Yes, confirm." if yes else "No.")
    _status("Reading your reply…")
    decision = await ctx.llm.classify_reply(state["pending"]["question"], str(reply), ctx.metrics)
    return decision, HumanMessage(content=str(reply))


async def await_confirm(state: GenieState, runtime: Rt) -> dict:
    p = state["pending"]
    decision, human = await _decide(
        state,
        runtime,
        {"kind": "confirm_order", "total": p["total"], "confirmation_id": p["confirmation_id"]},
    )
    if decision == "yes":
        if p["high_value"]:
            threshold = get_settings().high_value_threshold
            question = f"Just to be sure: the total is INR {p['total']}, above INR {threshold}. Place it? (yes / no)"
            return {
                "messages": [human, _say(question)],
                "route": "await_high_value",
                "pending": {**p, "kind": "high_value", "question": question},
            }
        return {"messages": [human], "route": "place"}
    if decision == "no":
        runtime.context.metrics.outcome = "declined"
        return {
            "messages": [human, _say("Okay, I won't place it. Your cart is still saved.")],
            "pending": None,
            "route": END,
        }
    return {"messages": [human], "pending": None, "route": "understand"}


async def await_high_value(state: GenieState, runtime: Rt) -> dict:
    p = state["pending"]
    decision, human = await _decide(
        state,
        runtime,
        {
            "kind": "confirm_high_value",
            "total": p["total"],
            "confirmation_id": p["confirmation_id"],
        },
    )
    if decision == "yes":
        return {"messages": [human], "pending": {**p, "ack": True}, "route": "place"}
    if decision == "no":
        runtime.context.metrics.outcome = "declined"
        return {
            "messages": [human, _say("Okay, I won't place it. Your cart is still saved.")],
            "pending": None,
            "route": END,
        }
    return {"messages": [human], "pending": None, "route": "understand"}


async def place(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    p = state["pending"]
    out = await ctx.tools.call(
        "place_order",
        {"confirmation_id": p["confirmation_id"], "high_value_ack": bool(p.get("ack"))},
    )
    if out.ok:
        o = out.data
        await ctx.tools.call("view_cart")  # the cart is now empty: refresh the cart panel
        ctx.metrics.outcome = "placed"
        text = (
            f"Order placed! #{o['id'][:8]} from {o['restaurant_name']}, total INR {o['total']}, "
            f"arriving in about {o['eta_minutes']} min."
        )
        return {
            "messages": [_say(text)],
            "pending": None,
            "constraints": {},
            "clarified": False,
            "route": END,
        }
    if out.code in ("CONFIRMATION_EXPIRED", "CONFIRMATION_STALE"):
        return {
            "messages": [_say("That preview is out of date, so here's a fresh one.")],
            "pending": None,
            "route": "preview",
        }
    ctx.metrics.outcome = "place_failed"
    return {
        "messages": [_say(f"I couldn't place the order: {out.data['message']}")],
        "pending": None,
        "route": END,
    }


# ---------- cart switch (one restaurant per cart) ----------


async def switch_prepare(state: GenieState, runtime: Rt) -> dict:
    p = state["pending"]
    question = f"Heads up: {p['message']}. Should I empty the cart and add the new dish instead? (yes / no)"
    runtime.context.metrics.outcome = "confirm_switch"
    return {
        "messages": [_say(question)],
        "pending": {**p, "question": question},
        "route": "await_switch",
    }


async def await_switch(state: GenieState, runtime: Rt) -> dict:
    p = state["pending"]
    decision, human = await _decide(
        state, runtime, {"kind": "confirm_switch", "dish_id": p["dish_id"]}
    )
    ctx = runtime.context
    if decision == "yes":
        await ctx.tools.call("clear_cart")
        out = await ctx.tools.call(
            "add_to_cart", {"dish_id": p["dish_id"], "quantity": p["quantity"]}
        )
        if out.ok:
            return {"messages": [human], "pending": None, "route": "check_constraints"}
        ctx.metrics.outcome = "answered"
        return {
            "messages": [human, _say(f"I couldn't add it: {out.data['message']}")],
            "pending": None,
            "route": END,
        }
    if decision == "no":
        ctx.metrics.outcome = "answered"
        return {
            "messages": [human, _say("Okay, I kept your cart as it is.")],
            "pending": None,
            "route": END,
        }
    return {"messages": [human], "pending": None, "route": "understand"}


# ---------- fixed read routes ----------

_STATUS = {
    "PLACED": "placed",
    "ACCEPTED": "accepted by the restaurant",
    "PREPARING": "being prepared",
    "OUT_FOR_DELIVERY": "out for delivery",
    "DELIVERED": "delivered",
    "CANCELLED": "cancelled",
}


async def track(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    order_id = _uuid_or_none(state["intent"].get("order_id"))
    out = await ctx.tools.call("track_order", {"order_id": order_id} if order_id else {})
    ctx.metrics.outcome = "tracked"
    if not out.ok:
        return {"messages": [_say(out.data["message"].capitalize() + ".")], "route": END}
    o = out.data
    text = f"Your order #{o['id'][:8]} from {o['restaurant_name']} is {_STATUS[o['status']]}."
    if o["status"] not in ("DELIVERED", "CANCELLED"):
        text += f" Estimated delivery: about {o['eta_minutes']} min after it was placed."
    return {"messages": [_say(text)], "route": END}


async def show_cart(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    out = await ctx.tools.call("view_cart")
    ctx.metrics.outcome = "answered"
    if not out.ok or not out.data["items"]:
        return {"messages": [_say("Your cart is empty.")], "route": END}
    cart = out.data
    lines = "\n".join(
        f"- {i['quantity']} x {i['name']}: INR {i['line_total']}" for i in cart["items"]
    )
    return {
        "messages": [
            _say(f"From {cart['restaurant']['name']}:\n{lines}\nSubtotal: INR {cart['subtotal']}.")
        ],
        "route": END,
    }


async def checkout(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    out = await ctx.tools.call("view_cart")
    if not out.ok or not out.data["items"]:
        ctx.metrics.outcome = "answered"
        return {
            "messages": [_say("Your cart is empty. What would you like to order?")],
            "route": END,
        }
    return {"route": "check_constraints"}


async def cancel_prepare(state: GenieState, runtime: Rt) -> dict:
    ctx = runtime.context
    order_id = _uuid_or_none(state["intent"].get("order_id"))
    out = await ctx.tools.call("track_order", {"order_id": order_id} if order_id else {})
    ctx.metrics.outcome = "answered"
    if not out.ok:
        return {"messages": [_say(out.data["message"].capitalize() + ".")], "route": END}
    o = out.data
    if not o["can_cancel"]:
        return {
            "messages": [
                _say(
                    f"Order #{o['id'][:8]} is {_STATUS[o['status']]}, so it can't be cancelled now."
                )
            ],
            "route": END,
        }
    question = (
        f"Cancel order #{o['id'][:8]} from {o['restaurant_name']} (INR {o['total']})? (yes / no)"
    )
    ctx.metrics.outcome = "confirm_cancel"
    return {
        "messages": [_say(question)],
        "route": "await_cancel",
        "pending": {"kind": "cancel", "order_id": o["id"], "question": question},
    }


async def await_cancel(state: GenieState, runtime: Rt) -> dict:
    p = state["pending"]
    decision, human = await _decide(
        state, runtime, {"kind": "confirm_cancel", "order_id": p["order_id"]}
    )
    ctx = runtime.context
    if decision == "yes":
        out = await ctx.tools.call("cancel_order", {"order_id": p["order_id"]})
        ctx.metrics.outcome = "cancelled" if out.ok else "answered"
        text = (
            "Done, your order is cancelled."
            if out.ok
            else f"I couldn't cancel it: {out.data['message']}"
        )
        return {"messages": [human, _say(text)], "pending": None, "route": END}
    if decision == "no":
        ctx.metrics.outcome = "answered"
        return {
            "messages": [human, _say("Okay, I'll keep the order.")],
            "pending": None,
            "route": END,
        }
    return {"messages": [human], "pending": None, "route": "understand"}


# ---------- wiring ----------


def _next(state: GenieState) -> str:
    return state.get("route") or END


def build_graph() -> StateGraph:
    g = StateGraph(GenieState, context_schema=GenieContext)
    nodes = {
        "understand": understand,
        "clarify": clarify,
        "fallback": fallback,
        "act": act,
        "check_constraints": check_constraints,
        "preview": preview,
        "await_confirm": await_confirm,
        "await_high_value": await_high_value,
        "place": place,
        "switch_prepare": switch_prepare,
        "await_switch": await_switch,
        "track": track,
        "show_cart": show_cart,
        "checkout": checkout,
        "cancel_prepare": cancel_prepare,
        "await_cancel": await_cancel,
        "set_limits": set_limits,
    }
    for name, fn in nodes.items():
        g.add_node(name, fn)
    g.add_edge(START, "understand")
    routes = {
        "understand": [
            "clarify",
            "fallback",
            "act",
            "track",
            "show_cart",
            "checkout",
            "cancel_prepare",
            "set_limits",
        ],
        "set_limits": ["check_constraints", END],
        "act": ["switch_prepare", "check_constraints", END],
        "check_constraints": ["preview", "act", END],
        "preview": ["await_confirm", END],
        "await_confirm": ["place", "await_high_value", "understand", END],
        "await_high_value": ["place", "understand", END],
        "place": ["preview", END],
        "switch_prepare": ["await_switch"],
        "await_switch": ["check_constraints", "understand", END],
        "checkout": ["check_constraints", END],
        "cancel_prepare": ["await_cancel", END],
        "await_cancel": ["understand", END],
        "clarify": [END],
        "fallback": [END],
        "track": [END],
        "show_cart": [END],
    }
    for source, targets in routes.items():
        g.add_conditional_edges(source, _next, targets)
    return g
