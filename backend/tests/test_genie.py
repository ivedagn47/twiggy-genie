"""Genie's graph end to end: SSE endpoint -> LangGraph -> MCP client -> /mcp -> services.
The LLM is scripted (tests/fake_llm.py); everything else is real."""

import json

import pytest
from sqlalchemy import func, select

from app.agent import prompts
from app.agent.tools import asgi_mcp_factory
from app.core.config import get_settings
from app.db.models import GenieRun, Order
from app.db.session import SessionLocal
from app.main import app
from tests.fake_llm import FakeLLM

VEG_PEANUT = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}


@pytest.fixture
async def llm(client):
    rt = app.state.genie
    saved = (rt.llm, rt.mcp_factory)
    rt.llm, rt.mcp_factory = FakeLLM(), asgi_mcp_factory(app)
    yield rt.llm
    rt.llm, rt.mcp_factory = saved


@pytest.fixture
async def user(client):
    r = await client.post("/api/eval/token", json=VEG_PEANUT)
    return {"authorization": f"Bearer {r.json()['token']}"}


class Turn:
    def __init__(self, raw: str) -> None:
        self.events: list[tuple[str, dict]] = []
        for block in raw.replace("\r\n", "\n").split("\n\n"):
            fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
            if "event" in fields:
                self.events.append((fields["event"], json.loads(fields["data"])))

    def of(self, kind: str) -> list[dict]:
        return [d for k, d in self.events if k == kind]

    @property
    def text(self) -> str:
        return "".join(d["delta"] for d in self.of("text"))

    @property
    def tools(self) -> list[str]:
        return [d["name"] for d in self.of("tool_call")]

    @property
    def done(self) -> dict:
        return self.of("done")[-1]

    @property
    def thread(self) -> str:
        return self.of("thread")[0]["thread_id"]


async def say(client, h, message, thread=None) -> Turn:
    body = {"message": message, **({"thread_id": thread} if thread else {})}
    r = await client.post("/api/genie/chat", json=body, headers=h)
    assert r.status_code == 200, r.text
    turn = Turn(r.text)
    assert not turn.of("error"), turn.of("error")
    return turn


async def order_count() -> int:
    """Orders in the test database; every test starts with none (users are truncated)."""
    async with SessionLocal() as s:
        return await s.scalar(select(func.count()).select_from(Order))


ADD_DOSA = [
    ("search_restaurants", {"q": "Mysore Masala Dosa"}),
    ("add_to_cart", {"dish_id": "D0001"}),
]


# ---------- ask versus act ----------


async def test_vague_request_gets_one_question(client, llm, user):
    llm.on("something nice", "order")
    t = await say(client, user, "something nice")
    assert t.done["outcome"] == "clarify" and t.tools == []
    assert "What are you in the mood for" in t.text

    # The answer is acted on, never a second question.
    llm.on("anything popular", "order")
    llm.script([("search_restaurants", {"sort": "rating"})], "Here are some popular picks.")
    t2 = await say(client, user, "anything popular", t.thread)
    assert t2.done["outcome"] == "answered" and "search_restaurants" in t2.tools


async def test_make_it_two_with_empty_cart_asks(client, llm, user):
    llm.on("make it two", "edit_cart", refers_to_cart=True)
    t = await say(client, user, "make it two")
    assert t.tools == ["view_cart"] and t.done["outcome"] == "clarify"
    assert "cart is empty" in t.text


async def test_ambiguous_dish_asks_which(client, llm, user):
    llm.on("I want a dosa", "order", has_food_signal=True, dish_query="dosa")
    t = await say(client, user, "I want a dosa")
    assert t.done["outcome"] == "clarify" and t.tools == ["search_restaurants"]
    assert "Masala Dosa" in t.text and "Mysore Masala Dosa" in t.text and "Which one" in t.text


async def test_fallback_for_unanticipated_requests(client, llm, user):
    t = await say(client, user, "tell me a joke")  # unknown -> intent other
    assert t.done["outcome"] == "fallback" and t.tools == []
    assert "track or cancel" in t.text


# ---------- the order route ----------


async def test_order_previews_then_places_only_after_yes(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True, dish_query="mysore masala dosa")
    llm.script(ADD_DOSA, "Added a Mysore Masala Dosa.")
    t = await say(client, user, "a masala dosa")
    assert t.tools[-2:] == ["view_cart", "preview_order"] and "place_order" not in t.tools
    assert t.of("awaiting_confirmation")[0]["kind"] == "confirm_order"
    assert t.of("cart_updated") and "Shall I place this order?" in t.text
    assert t.done["outcome"] == "preview"

    t2 = await say(client, user, "yes", t.thread)
    assert "place_order" in t2.tools and t2.done["outcome"] == "placed"
    assert "Order placed!" in t2.text
    assert t2.of("cart_updated")[-1]["cart"]["items"] == []


async def test_no_does_not_place(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    t2 = await say(client, user, "no", t.thread)
    assert t2.done["outcome"] == "declined" and "place_order" not in t2.tools
    assert await order_count() == 0
    cart = (await client.get("/api/cart", headers=user)).json()
    assert cart["item_count"] == 1  # cart kept


async def test_change_after_preview_edits_and_previews_again(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")

    llm.on("make it two", "edit_cart", refers_to_cart=True)
    llm.script(
        [("view_cart", {}), ("update_cart_item", {"dish_id": "D0001", "quantity": 2})],
        "Made it two.",
    )
    t2 = await say(client, user, "make it two", t.thread)
    assert "place_order" not in t2.tools and t2.done["outcome"] == "preview"
    assert "2 x Mysore Masala Dosa" in t2.text

    t3 = await say(client, user, "yes", t.thread)
    assert t3.done["outcome"] == "placed" and "INR 686" in t3.text


async def test_llm_cannot_reach_order_tools(client, llm, user):
    llm.on("just order it", "order", has_food_signal=True)
    llm.script(
        [
            ("add_to_cart", {"dish_id": "D0001"}),
            ("place_order", {"confirmation_id": "x"}),
            ("clear_cart", {}),
            ("preview_order", {}),
        ],
        "Done.",
    )
    t = await say(client, user, "just order it")
    assert "place_order" not in t.tools and "clear_cart" not in t.tools
    assert set(llm.tools_offered[0]) == {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "add_to_cart",
        "update_cart_item",
    }
    assert t.done["outcome"] == "preview"  # the graph's own preview, then the pause
    assert await order_count() == 0


async def test_high_value_needs_a_second_yes(client, llm, user):
    llm.on("7 dosas", "order", has_food_signal=True)
    llm.script([("add_to_cart", {"dish_id": "D0001", "quantity": 7})], "Added 7.")
    t = await say(client, user, "7 dosas")
    assert "INR 2401" in t.text
    t2 = await say(client, user, "yes", t.thread)
    assert "place_order" not in t2.tools and "above INR 2000" in t2.text
    assert t2.of("awaiting_confirmation")[0]["kind"] == "confirm_high_value"
    t3 = await say(client, user, "yes", t.thread)
    assert t3.done["outcome"] == "placed"
    call = [d for d in t3.of("tool_call") if d["name"] == "place_order"][0]
    assert call["args"]["high_value_ack"] is True


# ---------- request limits enforced in code ----------


async def test_search_gets_request_limits_added(client, llm, user):
    llm.on(
        "spicy under 300 in 30 min, no dairy",
        "browse",
        has_food_signal=True,
        max_total=300,
        max_eta_minutes=30,
        extra_allergens=["milk"],
    )
    llm.script([("search_restaurants", {"min_spice": 4})], "Here are some options.")
    t = await say(client, user, "spicy under 300 in 30 min, no dairy")
    args = t.of("tool_call")[0]["args"]
    assert args["max_price"] == 300 and args["max_eta_minutes"] == 30
    assert args["exclude_allergens"] == ["dairy"] and args["allowed_only"] is True
    assert "add_to_cart" not in llm.tools_offered[0]  # browse mode can't change the cart


async def test_cart_over_the_stated_limit_is_never_previewed(client, llm, user):
    llm.on("dosa under 300", "order", has_food_signal=True, max_total=300)
    llm.script(
        [("add_to_cart", {"dish_id": "D0001"})],
        "Added.",  # 343 > 300
        "Sorry, I couldn't find a cheaper option.",  # the one retry doesn't fix it
    )
    t = await say(client, user, "dosa under 300")
    assert "preview_order" not in t.tools and t.done["outcome"] == "constraints_unmet"
    assert "above INR 300" in t.text


# ---------- switch, cancel, track ----------


async def test_cart_switch_asks_before_clearing(client, llm, user):
    llm.on("a dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a dosa")
    await say(client, user, "no", t.thread)

    llm.on("something from R007", "order", has_food_signal=True, restaurant_query="R007")
    llm.script([("add_to_cart", {"dish_id": "D0151"})])
    t2 = await say(client, user, "something from R007", t.thread)
    assert t2.done["outcome"] == "confirm_switch" and "clear_cart" not in t2.tools
    assert t2.of("awaiting_confirmation")[0]["kind"] == "confirm_switch"

    t3 = await say(client, user, "yes", t.thread)
    assert t3.tools[:2] == ["clear_cart", "add_to_cart"] and t3.done["outcome"] == "preview"


async def test_cancel_needs_a_yes(client, llm, user):
    llm.on("a dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a dosa")
    await say(client, user, "yes", t.thread)

    llm.on("cancel my order", "cancel")
    t2 = await say(client, user, "cancel my order", t.thread)
    assert t2.tools == ["track_order"] and t2.done["outcome"] == "confirm_cancel"
    t3 = await say(client, user, "yes", t.thread)
    assert t3.tools == ["cancel_order"] and t3.done["outcome"] == "cancelled"

    llm.on("where is my order", "track")
    t4 = await say(client, user, "where is my order", t.thread)
    assert "cancelled" in t4.text


# ---------- threads, logging, config ----------


async def test_threads_are_private(client, llm, user):
    t = await say(client, user, "hello")
    other = (await client.post("/api/eval/token", json=VEG_PEANUT)).json()["token"]
    r = await client.post(
        "/api/genie/chat",
        json={"message": "hi", "thread_id": t.thread},
        headers={"authorization": f"Bearer {other}"},
    )
    assert r.status_code == 404


async def test_runs_are_logged(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    async with SessionLocal() as s:
        run = (await s.scalars(select(GenieRun).where(GenieRun.thread_id == t.thread))).one()
    assert run.outcome == "preview" and run.model == "fake-llm"
    assert [c["name"] for c in run.tool_calls] == t.tools
    assert run.input_tokens > 0 and run.llm_calls == 3 and run.latency_ms >= 0
    assert t.done["tool_calls"] == len(t.tools)


async def test_unconfigured_llm_returns_503(client, user):
    rt = app.state.genie
    saved, rt.llm = rt.llm, None
    try:
        r = await client.post("/api/genie/chat", json={"message": "hi"}, headers=user)
        assert r.status_code == 503
    finally:
        rt.llm = saved


# ---------- button actions and history (used by the web UI) ----------


async def act_(client, h, thread, action, confirmation_id=None) -> Turn:
    body = {"thread_id": thread, "action": {"type": action, "confirmation_id": confirmation_id}}
    r = await client.post("/api/genie/chat", json=body, headers=h)
    assert r.status_code == 200, r.text
    return Turn(r.text)


async def test_confirm_button_places_without_the_llm(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    cid = t.of("awaiting_confirmation")[0]["confirmation_id"]
    t2 = await act_(client, user, t.thread, "confirm", cid)
    assert t2.done["outcome"] == "placed" and t2.done["input_tokens"] == 0  # no LLM call


async def test_stale_button_never_places(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    t2 = await act_(client, user, t.thread, "confirm", "00000000-0000-0000-0000-000000000000")
    assert "place_order" not in t2.tools and "older preview" in t2.text
    assert await order_count() == 0


async def test_decline_button(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    cid = t.of("awaiting_confirmation")[0]["confirmation_id"]
    t2 = await act_(client, user, t.thread, "decline", cid)
    assert t2.done["outcome"] == "declined" and await order_count() == 0


async def test_action_needs_a_thread(client, llm, user):
    r = await client.post("/api/genie/chat", json={"action": {"type": "confirm"}}, headers=user)
    assert r.status_code == 422


async def test_thread_history_restores_chat_and_pending(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added a dosa.")
    t = await say(client, user, "a masala dosa")
    h = (await client.get(f"/api/genie/threads/{t.thread}", headers=user)).json()
    assert h["messages"][0] == {"role": "user", "text": "a masala dosa"}
    assert any("Shall I place this order?" in m["text"] for m in h["messages"])
    assert h["awaiting"]["kind"] == "confirm_order"
    other = (await client.post("/api/eval/token", json=VEG_PEANUT)).json()["token"]
    r = await client.get(
        f"/api/genie/threads/{t.thread}", headers={"authorization": f"Bearer {other}"}
    )
    assert r.status_code == 404


# ---------- tolerance for models that write "None" for empty fields


def test_intent_accepts_none_strings():
    from app.agent.state import Intent

    i = Intent.model_validate(
        {
            "intent": "order",
            "has_food_signal": True,
            "refers_to_cart": False,
            "dish_query": "dessert",
            "restaurant_query": "None",
            "max_total": 150,
            "max_eta_minutes": "None",
            "diet": "null",
        }
    )
    assert (i.intent, i.dish_query, i.max_total, i.max_eta_minutes, i.diet) == (
        "order",
        "dessert",
        150,
        None,
        None,
    )


def test_tool_args_drop_none_strings():
    from app.agent.state import drop_null_strings

    assert drop_null_strings({"q": "dosa", "max_price": "None", "diet": "null", "limit": 0}) == {
        "q": "dosa",
        "limit": 0,
    }


# ---------- a message that only states a limit ("my budget is 600")


async def test_limit_alone_with_empty_cart_is_noted(client, llm, user):
    llm.on("my budget is 600", "set_limits", has_food_signal=True, max_total=600)
    t = await say(client, user, "my budget is 600")
    assert t.done["outcome"] == "limits_set" and "INR 600" in t.text
    assert "add_to_cart" not in t.tools and not llm.tools_offered  # act never ran


async def test_limit_during_preview_rechecks_and_previews_again(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    old = t.of("awaiting_confirmation")[0]["confirmation_id"]

    llm.on("my budget is 600", "set_limits", has_food_signal=True, max_total=600)
    t2 = await say(client, user, "my budget is 600", t.thread)
    assert t2.done["outcome"] == "preview" and "place_order" not in t2.tools
    new = t2.of("awaiting_confirmation")[0]["confirmation_id"]
    assert new != old and "INR 600" in t2.text

    t3 = await say(client, user, "yes", t.thread)
    assert t3.done["outcome"] == "placed"


async def test_limit_below_cart_total_is_not_previewed_blindly(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")  # INR 343

    llm.on("my budget is 200", "set_limits", has_food_signal=True, max_total=200)
    llm.script("Nothing in this cart fits INR 200; the dosa is INR 343.")
    t2 = await say(client, user, "my budget is 200", t.thread)
    assert t2.done["outcome"] != "preview" and "place_order" not in t2.tools


async def test_status_events_say_what_genie_is_doing(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    t = await say(client, user, "a masala dosa")
    statuses = [e["text"] for e in t.of("status")]
    assert statuses[0] == "Understanding your request…"
    assert "Searching restaurants…" in statuses and "Preparing your preview…" in statuses
    # The first status comes before the first text of the reply.
    kinds = [k for k, _ in t.events]
    assert kinds.index("status") < kinds.index("text")


async def test_yes_to_a_suggestion_follows_it_and_keeps_limits(client, llm, user):
    llm.on(
        "biryani in 30 minutes",
        "browse",
        has_food_signal=True,
        dish_query="biryani",
        max_eta_minutes=30,
    )
    llm.script("No biryani arrives within 30 minutes. Want to see kebabs instead?")
    t = await say(client, user, "biryani in 30 minutes")

    llm.on("yes", "browse", has_food_signal=True, accepts_suggestion=True, dish_query="kebab")
    llm.script("Here are kebabs that arrive within 30 minutes.")
    await say(client, user, "yes", t.thread)
    system = llm.act_calls[-1][0].content
    assert "within 30 min" in system  # the original limit survives the "yes"


PRAWN_SEARCH = [("search_restaurants", {"q": "prawn curry", "allowed_only": True})]


async def test_out_of_tool_rounds_still_ends_with_a_reply(client, llm, user):
    llm.on("I want prawn curry", "order", has_food_signal=True, dish_query="prawn curry")
    rounds = get_settings().genie_max_tool_rounds
    llm.script(*[PRAWN_SEARCH] * rounds, "Prawn curry has shellfish; try paneer butter masala.")
    t = await say(client, user, "I want prawn curry")
    # +1: the router looks the dish up once (ambiguity check) before act runs
    assert t.tools.count("search_restaurants") == rounds + 1
    assert "paneer butter masala" in t.text  # the closing call answered from the results
    assert t.done["outcome"] == "answered"


async def test_silent_model_gets_a_fixed_reply(client, llm, user):
    llm.on("I want prawn curry", "order", has_food_signal=True, dish_query="prawn curry")
    llm.script(PRAWN_SEARCH, "", "")  # stops without a word, and again when asked to reply
    t = await say(client, user, "I want prawn curry")
    assert prompts.NOTHING_FOUND in t.text


async def test_profile_budget_is_a_default_not_a_limit(client, llm, user):
    llm.on("a masala dosa", "order", has_food_signal=True)
    llm.script(ADD_DOSA, "Added.")
    await say(client, user, "a masala dosa")
    system = llm.act_calls[0][0].content
    assert "default budget INR 500 (a default preference, not a limit" in system
