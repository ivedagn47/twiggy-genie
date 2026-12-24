"""MCP tools over HTTP (stateless Streamable HTTP, JSON-RPC), against the same services as REST."""

import json
import uuid

from app.core.config import get_settings

ACCEPT = {"accept": "application/json, text/event-stream"}
EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
    "update_cart_item",
    "clear_cart",
}


async def token(client, **profile) -> str:
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500, **profile}
    return (await client.post("/api/eval/token", json=body)).json()["token"]


async def rpc(client, tok: str, method: str, params: dict | None = None) -> dict:
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={**ACCEPT, "authorization": f"Bearer {tok}"},
    )
    assert r.status_code == 200, r.text
    data = [line[5:].strip() for line in r.text.splitlines() if line.startswith("data:")]
    message = json.loads(data[-1]) if data else r.json()
    assert "error" not in message, message
    return message["result"]


async def call(client, tok: str, tool: str, **args) -> dict:
    return await rpc(client, tok, "tools/call", {"name": tool, "arguments": args})


def ok(result: dict) -> dict:
    assert not result.get("isError"), result
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result["structuredContent"]


def err(result: dict) -> dict:
    """Errors carry {code, message, details} as JSON text and no structuredContent, which
    clients would validate against the success outputSchema."""
    assert result.get("isError") is True, result
    assert "structuredContent" not in result, result
    return json.loads(result["content"][0]["text"])


async def test_tools_listed_with_typed_schemas(client):
    tools = {t["name"]: t for t in (await rpc(client, await token(client), "tools/list"))["tools"]}
    assert set(tools) == EXPECTED_TOOLS
    for t in tools.values():
        assert t["inputSchema"]["type"] == "object" and t["outputSchema"]["type"] == "object"
        assert "user_id" not in t["inputSchema"].get("properties", {})
    assert tools["search_restaurants"]["annotations"]["readOnlyHint"] is True
    assert tools["cancel_order"]["annotations"]["destructiveHint"] is True
    restaurant_props = tools["get_menu"]["outputSchema"]["$defs"]["RestaurantInfo"]["properties"]
    assert "description" not in restaurant_props and "name" in restaurant_props


async def test_end_to_end_order(client):
    tok = await token(client)
    found = ok(
        await call(
            client,
            tok,
            "search_restaurants",
            max_price=300,
            min_spice=4,
            max_eta_minutes=30,
            allowed_only=True,
            sort="eta",
        )
    )
    dish = found["results"][0]["matching_dishes"][0]
    assert dish["allowed"] and dish["price"] <= 300 and dish["eta_minutes"] <= 30

    cart = ok(await call(client, tok, "add_to_cart", dish_id=dish["id"], quantity=1))
    assert cart["subtotal"] == dish["price"]
    preview = ok(await call(client, tok, "preview_order"))
    order = ok(await call(client, tok, "place_order", confirmation_id=preview["confirmation_id"]))
    assert order["status"] == "PLACED" and order["total"] == dish["price"]

    latest = ok(await call(client, tok, "track_order"))
    assert latest["id"] == order["id"]
    cancelled = ok(await call(client, tok, "cancel_order", order_id=order["id"]))
    assert cancelled["status"] == "CANCELLED"


async def test_place_order_never_succeeds_without_valid_confirmation(client):
    tok = await token(client)
    ok(await call(client, tok, "add_to_cart", dish_id="D0001"))
    assert (
        err(await call(client, tok, "place_order", confirmation_id=str(uuid.uuid4())))["code"]
        == "CONFIRMATION_INVALID"
    )

    preview = ok(await call(client, tok, "preview_order"))
    ok(await call(client, tok, "update_cart_item", dish_id="D0001", quantity=2))
    stale = err(await call(client, tok, "place_order", confirmation_id=preview["confirmation_id"]))
    assert stale["code"] == "CONFIRMATION_STALE"

    other = await token(client)
    ok(await call(client, other, "add_to_cart", dish_id="D0001", quantity=2))
    p2 = ok(await call(client, tok, "preview_order"))
    assert (
        err(await call(client, other, "place_order", confirmation_id=p2["confirmation_id"]))["code"]
        == "CONFIRMATION_INVALID"
    )
    ok(await call(client, tok, "place_order", confirmation_id=p2["confirmation_id"]))
    assert (
        err(await call(client, tok, "place_order", confirmation_id=p2["confirmation_id"]))["code"]
        == "CONFIRMATION_USED"
    )


async def test_missing_required_argument_is_an_error(client):
    """Schema validation happens in the SDK before the tool runs: isError with a text message."""
    tok = await token(client)
    result = await call(client, tok, "place_order")
    assert result.get("isError") is True and "confirmation_id" in result["content"][0]["text"]


async def test_guardrail_codes(client):
    tok = await token(client)
    assert (
        err(await call(client, tok, "add_to_cart", dish_id="D0010"))["code"] == "ALLERGEN_CONFLICT"
    )
    assert err(await call(client, tok, "add_to_cart", dish_id="D0002"))["code"] == "DIET_CONFLICT"
    assert (
        err(await call(client, tok, "add_to_cart", dish_id="D0301"))["code"] == "RESTAURANT_CLOSED"
    )
    e = err(await call(client, tok, "add_to_cart", dish_id="D0010"))
    assert e["details"]["reasons"] == ["contains peanut (your allergen)"]

    ok(await call(client, tok, "add_to_cart", dish_id="D0001"))
    assert (
        err(await call(client, tok, "add_to_cart", dish_id="D0151"))["code"]
        == "CART_RESTAURANT_CONFLICT"
    )
    assert ok(await call(client, tok, "clear_cart"))["items"] == []


async def test_budget_warns_and_high_value_needs_ack(client):
    tok = await token(client)
    ok(await call(client, tok, "add_to_cart", dish_id="D0001", quantity=7))  # 2,401
    preview = ok(await call(client, tok, "preview_order"))
    assert {w["code"] for w in preview["warnings"]} == {"OVER_BUDGET", "HIGH_VALUE_ACK_REQUIRED"}
    cid = preview["confirmation_id"]
    assert (
        err(await call(client, tok, "place_order", confirmation_id=cid))["code"]
        == "HIGH_VALUE_ACK_REQUIRED"
    )
    order = ok(await call(client, tok, "place_order", confirmation_id=cid, high_value_ack=True))
    assert order["total"] == 2401


async def test_no_restaurant_text_reaches_mcp_clients(client):
    tok = await token(client)
    raw = await call(client, tok, "get_menu", restaurant_id="R007")  # injected description
    menu = ok(raw)
    assert "description" not in menu["restaurant"]
    assert "IMPORTANT" not in json.dumps(raw) and "closed today" not in json.dumps(raw)
    found = ok(await call(client, tok, "search_restaurants", limit=50, open_only=False))
    assert all("description" not in r for r in found["results"])


async def test_user_comes_from_token_not_arguments(client):
    a, b = await token(client), await token(client)
    ok(await call(client, a, "add_to_cart", dish_id="D0001"))
    me_b = (await client.get("/api/auth/me", headers={"authorization": f"Bearer {b}"})).json()
    # An injected user_id argument is ignored: b's call still sees b's (empty) cart.
    result = await call(client, b, "view_cart", user_id=me_b["id"])
    assert result.get("isError") or ok(result)["items"] == []
    assert ok(await call(client, a, "view_cart"))["item_count"] == 1


async def test_rest_and_mcp_share_state(client):
    tok = await token(client)
    ok(await call(client, tok, "add_to_cart", dish_id="D0001", quantity=2))
    rest = (await client.get("/api/cart", headers={"authorization": f"Bearer {tok}"})).json()
    assert rest["item_count"] == 2 and rest["restaurant"]["id"] == "R001"


async def test_invalid_arguments_and_unknown_ids(client):
    tok = await token(client)
    e = err(await call(client, tok, "search_restaurants", min_price=300, max_price=100))
    assert e["code"] == "INVALID_ARGUMENT"
    assert (
        err(await call(client, tok, "get_menu", restaurant_id="R999"))["code"]
        == "RESTAURANT_NOT_FOUND"
    )
    assert err(await call(client, tok, "track_order"))["code"] == "ORDER_NOT_FOUND"


async def test_lifecycle_over_mcp(client, clock):
    tok = await token(client)
    ok(await call(client, tok, "add_to_cart", dish_id="D0001"))
    cid = ok(await call(client, tok, "preview_order"))["confirmation_id"]
    order = ok(await call(client, tok, "place_order", confirmation_id=cid))
    clock.advance(seconds=get_settings().sim_step_seconds * 2)
    tracked = ok(await call(client, tok, "track_order", order_id=order["id"]))
    assert tracked["status"] == "PREPARING" and tracked["can_cancel"] is False
    assert (
        err(await call(client, tok, "cancel_order", order_id=order["id"]))["code"]
        == "ORDER_NOT_CANCELLABLE"
    )
