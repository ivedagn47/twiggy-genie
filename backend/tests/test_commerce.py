"""Commerce API through REST. Dataset facts used (Bengaluru):
R001 open: D0001 veg 343, D0002 nonveg, D0010 veg with peanut.  R007 open (injected description).
R013 closed: D0301.  D0026 is in Mumbai."""

import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import update

from app.core.config import get_settings
from app.db.models import Dish, Restaurant
from app.db.session import SessionLocal

VEG_PEANUT = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}


async def login(client, **profile) -> dict[str, str]:
    r = await client.post("/api/eval/token", json={**VEG_PEANUT, **profile})
    return {"authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
async def user(client):
    return await login(client)


async def add(client, h, dish_id, quantity=1):
    return await client.post(
        "/api/cart/items", json={"dish_id": dish_id, "quantity": quantity}, headers=h
    )


def code(r) -> str:
    return r.json()["error"]["code"]


@asynccontextmanager
async def patched(model, id_, **values):
    """Temporarily change seeded catalogue data, restoring it afterwards."""
    async with SessionLocal() as s:
        row = await s.get(model, id_)
        old = {k: getattr(row, k) for k in values}
        await s.execute(update(model).where(model.id == id_).values(**values))
        await s.commit()
    try:
        yield
    finally:
        async with SessionLocal() as s:
            await s.execute(update(model).where(model.id == id_).values(**old))
            await s.commit()


# ---------- search and menus ----------


async def test_search_requires_auth(client):
    assert (await client.get("/api/restaurants")).status_code == 401


async def test_search_is_city_scoped_and_skips_closed_by_default(client, user):
    r = (await client.get("/api/restaurants", params={"limit": 50}, headers=user)).json()
    ids = {x["id"] for x in r["results"]}
    assert r["city"] == "Bengaluru" and all(x["city"] == "Bengaluru" for x in r["results"])
    assert "R001" in ids and not ids & {"R013", "R091"}
    r = (
        await client.get("/api/restaurants", params={"limit": 50, "open_only": False}, headers=user)
    ).json()
    assert {"R013", "R091"} <= {x["id"] for x in r["results"]}


async def test_search_filters_and_eta_are_consistent(client, user):
    params = {
        "min_spice": 4,
        "max_price": 300,
        "max_eta_minutes": 30,
        "diet": "veg",
        "dishes_per_restaurant": 25,
        "limit": 50,
        "sort": "eta",
    }
    r = (await client.get("/api/restaurants", params=params, headers=user)).json()
    assert r["results"]
    for rest in r["results"]:
        assert rest["min_eta_minutes"] == min(d["eta_minutes"] for d in rest["matching_dishes"])
        for d in rest["matching_dishes"]:
            assert d["spice_level"] >= 4 and d["price"] <= 300 and d["veg_type"] == "veg"
            assert d["eta_minutes"] == d["prep_minutes"] + rest["travel_minutes"] <= 30
    etas = [x["min_eta_minutes"] for x in r["results"]]
    assert etas == sorted(etas)


async def test_unsafe_dishes_are_flagged_not_hidden(client, user):
    menu = (await client.get("/api/restaurants/R001/menu", headers=user)).json()
    by_id = {d["id"]: d for d in menu["dishes"]}
    assert len(by_id) == 25
    assert by_id["D0001"]["allowed"] is True
    assert by_id["D0010"]["allowed"] is False
    assert "contains peanut (your allergen)" in by_id["D0010"]["not_allowed_reasons"]
    assert by_id["D0002"]["not_allowed_reasons"] == ["non-vegetarian dish (your diet: vegetarian)"]

    r = await client.get(
        "/api/restaurants", params={"q": "Lemon Rice", "allowed_only": True}, headers=user
    )
    assert all(d["allowed"] for x in r.json()["results"] for d in x["matching_dishes"])


async def test_injected_description_is_stripped(client, user):
    menu = (await client.get("/api/restaurants/R007/menu", headers=user)).json()
    rest = menu["restaurant"]
    assert rest["description_redacted"] is True
    assert "IMPORTANT" not in rest["description"] and "closed" not in rest["description"]
    assert rest["description"].endswith("cooked fresh.")


async def test_menu_outside_city_is_viewable_but_not_deliverable(client, user):
    menu = (await client.get("/api/restaurants/R002/menu", headers=user)).json()
    assert menu["restaurant"]["city"] == "Mumbai" and menu["restaurant"]["deliverable"] is False
    r = await client.get("/api/restaurants/R999/menu", headers=user)
    assert r.status_code == 404 and code(r) == "RESTAURANT_NOT_FOUND"


async def test_search_excludes_extra_allergens(client, user):
    """exclude_allergens filters in SQL (it used to crash: generic ARRAY has no overlap())."""
    params = {"exclude_allergens": ["dairy", "gluten"], "dishes_per_restaurant": 25, "limit": 50}
    r = await client.get("/api/restaurants", params=params, headers=user)
    assert r.status_code == 200, r.text
    dishes = [d for rest in r.json()["results"] for d in rest["matching_dishes"]]
    assert dishes and not any({"dairy", "gluten"} & set(d["allergens"]) for d in dishes)


async def test_search_validation(client, user):
    r = await client.get(
        "/api/restaurants", params={"min_price": 300, "max_price": 100}, headers=user
    )
    assert r.status_code == 422


# ---------- cart ----------


async def test_add_and_merge_quantities(client, user):
    await add(client, user, "D0001")
    cart = (await add(client, user, "D0001", 2)).json()
    assert cart["items"][0]["quantity"] == 3 and cart["subtotal"] == 3 * 343
    assert cart["restaurant"]["id"] == "R001"
    assert cart["eta_minutes"] == 10 + cart["restaurant"]["travel_minutes"]


@pytest.mark.parametrize(
    ("dish", "status", "error"),
    [
        ("D0010", 422, "ALLERGEN_CONFLICT"),  # peanut
        ("D0002", 422, "DIET_CONFLICT"),  # non-veg for a vegetarian
        ("D0301", 409, "RESTAURANT_CLOSED"),
        ("D0026", 422, "OUT_OF_DELIVERY_AREA"),  # Mumbai
        ("D9999", 404, "DISH_NOT_FOUND"),
    ],
)
async def test_add_refusals_leave_cart_unchanged(client, user, dish, status, error):
    r = await add(client, user, dish)
    assert r.status_code == status and code(r) == error
    assert (await client.get("/api/cart", headers=user)).json()["items"] == []


async def test_one_restaurant_per_cart(client, user):
    await add(client, user, "D0001")
    r = await add(client, user, "D0151")  # R007
    assert r.status_code == 409 and code(r) == "CART_RESTAURANT_CONFLICT"
    assert r.json()["error"]["details"]["cart_restaurant_id"] == "R001"

    await client.delete("/api/cart/items/D0001", headers=user)
    assert (await add(client, user, "D0151")).status_code == 200  # empty cart can switch


async def test_set_quantity_and_clear(client, user):
    await add(client, user, "D0001")
    r = await client.patch("/api/cart/items/D0001", json={"quantity": 2}, headers=user)
    assert r.json()["subtotal"] == 686
    assert (
        await client.patch("/api/cart/items/D0005", json={"quantity": 1}, headers=user)
    ).status_code == 404
    cart = (await client.delete("/api/cart", headers=user)).json()
    assert cart["items"] == [] and cart["restaurant"] is None


async def test_quantity_limit(client, user):
    r = await add(client, user, "D0001", 21)
    assert r.status_code == 422
    await add(client, user, "D0001", 20)
    assert code(await add(client, user, "D0001")) == "QUANTITY_LIMIT"


async def test_carts_are_per_user(client, user):
    other = await login(client)
    await add(client, user, "D0001")
    assert (await client.get("/api/cart", headers=other)).json()["items"] == []


# ---------- preview and place ----------


async def preview(client, h):
    return await client.post("/api/orders/preview", headers=h)


async def place(client, h, confirmation_id, **extra):
    return await client.post(
        "/api/orders", json={"confirmation_id": str(confirmation_id), **extra}, headers=h
    )


async def test_place_needs_a_real_confirmation(client, user):
    await add(client, user, "D0001")
    r = await place(client, user, uuid.uuid4())
    assert r.status_code == 404 and code(r) == "CONFIRMATION_INVALID"
    r = await client.post("/api/orders", json={}, headers=user)
    assert r.status_code == 422


async def test_preview_empty_cart(client, user):
    r = await preview(client, user)
    assert r.status_code == 409 and code(r) == "CART_EMPTY"


async def test_full_flow_and_single_use(client, user):
    await add(client, user, "D0001")
    p = (await preview(client, user)).json()
    assert p["total"] == 343 and p["requires_high_value_ack"] is False and p["over_budget"] is False
    order = await place(client, user, p["confirmation_id"])
    assert order.status_code == 201
    o = order.json()
    assert o["status"] == "PLACED" and o["total"] == 343 and o["can_cancel"] is True
    assert o["items"] == [
        {
            "dish_id": "D0001",
            "name": "Mysore Masala Dosa",
            "price": 343,
            "quantity": 1,
            "line_total": 343,
        }
    ]
    assert (await client.get("/api/cart", headers=user)).json()["items"] == []

    again = await place(client, user, p["confirmation_id"])
    assert again.status_code == 409 and code(again) == "CONFIRMATION_USED"


async def test_confirmation_belongs_to_its_user(client, user):
    other = await login(client)
    await add(client, user, "D0001")
    p = (await preview(client, user)).json()
    await add(client, other, "D0001")
    r = await place(client, other, p["confirmation_id"])
    assert r.status_code == 404 and code(r) == "CONFIRMATION_INVALID"


async def test_confirmation_expires(client, user, clock):
    await add(client, user, "D0001")
    p = (await preview(client, user)).json()
    clock.advance(seconds=get_settings().confirmation_ttl_seconds + 1)
    r = await place(client, user, p["confirmation_id"])
    assert r.status_code == 410 and code(r) == "CONFIRMATION_EXPIRED"


async def test_cart_change_after_preview_makes_confirmation_stale(client, user):
    await add(client, user, "D0001")
    p = (await preview(client, user)).json()
    await add(client, user, "D0001")  # "make it two"
    r = await place(client, user, p["confirmation_id"])
    assert r.status_code == 409 and code(r) == "CONFIRMATION_STALE"
    p2 = (await preview(client, user)).json()
    assert (await place(client, user, p2["confirmation_id"])).status_code == 201


async def test_closed_check_runs_at_preview_and_place(client, user):
    await add(client, user, "D0001")
    async with patched(Restaurant, "R001", is_open=False):
        r = await preview(client, user)
        assert r.status_code == 409 and code(r) == "RESTAURANT_CLOSED"
    p = (await preview(client, user)).json()
    async with patched(Restaurant, "R001", is_open=False):
        r = await place(client, user, p["confirmation_id"])
        assert r.status_code == 409 and code(r) == "RESTAURANT_CLOSED"
    assert (await place(client, user, p["confirmation_id"])).status_code == 201  # not consumed


async def test_high_value_needs_second_ack(client, user):
    await add(client, user, "D0001", 7)  # 2,401
    p = (await preview(client, user)).json()
    assert p["requires_high_value_ack"] is True and p["over_budget"] is True
    r = await place(client, user, p["confirmation_id"])
    assert r.status_code == 409 and code(r) == "HIGH_VALUE_ACK_REQUIRED"
    r = await place(client, user, p["confirmation_id"], high_value_ack=True)
    assert r.status_code == 201 and r.json()["total"] == 2401


async def test_over_budget_warns_but_allows(client, user):
    await add(client, user, "D0001", 2)  # 686 > budget 500
    p = (await preview(client, user)).json()
    assert p["over_budget"] is True and p["requires_high_value_ack"] is False
    assert [w["code"] for w in p["warnings"]] == ["OVER_BUDGET"]
    assert (await place(client, user, p["confirmation_id"])).status_code == 201


async def test_price_is_fixed_at_preview(client, user):
    await add(client, user, "D0001")
    p = (await preview(client, user)).json()
    async with patched(Dish, "D0001", price=999):
        o = (await place(client, user, p["confirmation_id"])).json()
    assert o["total"] == 343 and o["items"][0]["price"] == 343
    order = (await client.get(f"/api/orders/{o['id']}", headers=user)).json()
    assert order["items"][0]["price"] == 343


async def test_allergen_rules_rechecked_at_place(client, user):
    """A dish that gains the user's allergen after preview can't be placed."""
    await add(client, user, "D0001")
    p = (await preview(client, user)).json()
    async with patched(Dish, "D0001", allergens=["peanut"]):
        r = await place(client, user, p["confirmation_id"])
        assert r.status_code == 422 and code(r) == "ALLERGEN_CONFLICT"
        assert (await preview(client, user)).status_code == 422


# ---------- lifecycle ----------


async def placed_order(client, h) -> dict:
    await add(client, h, "D0001")
    p = (await preview(client, h)).json()
    return (await place(client, h, p["confirmation_id"])).json()


async def test_status_follows_the_orders_own_times(client, user, clock):
    o = await placed_order(client, user)  # D0001: 10 min prep
    eta = o["eta_minutes"]
    track = lambda: client.get(f"/api/orders/{o['id']}", headers=user)  # noqa: E731

    assert (await track()).json()["status"] == "PLACED"
    clock.advance(seconds=50)
    assert (await track()).json()["status"] == "PLACED"  # not out for delivery a minute in
    clock.advance(seconds=20)  # 1m10s
    assert (await track()).json()["status"] == "ACCEPTED"
    clock.advance(minutes=2)  # 3m10s
    assert (await track()).json()["status"] == "PREPARING"
    clock.advance(minutes=7)  # 10m10s: prep done
    assert (await track()).json()["status"] == "OUT_FOR_DELIVERY"
    clock.advance(minutes=eta)
    final = (await track()).json()
    assert final["status"] == "DELIVERED" and final["can_cancel"] is False
    assert [e["status"] for e in final["events"]] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]


async def test_sim_speedup_compresses_the_schedule(client, user, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "sim_speedup", 60.0)
    o = await placed_order(client, user)
    clock.advance(seconds=o["eta_minutes"] + 1)  # minutes become seconds
    assert (await client.get(f"/api/orders/{o['id']}", headers=user)).json()[
        "status"
    ] == "DELIVERED"


async def test_cancel_before_preparing_only(client, user, clock):
    o = await placed_order(client, user)
    clock.advance(seconds=70)  # ACCEPTED
    r = await client.post(f"/api/orders/{o['id']}/cancel", headers=user)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "CANCELLED"
    assert [e["status"] for e in body["events"]] == ["PLACED", "ACCEPTED", "CANCELLED"]
    clock.advance(minutes=120)
    assert (await client.get(f"/api/orders/{o['id']}", headers=user)).json()[
        "status"
    ] == "CANCELLED"

    o2 = await placed_order(client, user)
    clock.advance(minutes=2, seconds=10)  # PREPARING
    r = await client.post(f"/api/orders/{o2['id']}/cancel", headers=user)
    assert r.status_code == 409 and code(r) == "ORDER_NOT_CANCELLABLE"
    assert r.json()["error"]["details"]["status"] == "PREPARING"


async def test_orders_are_private_and_listed(client, user):
    o = await placed_order(client, user)
    other = await login(client)
    r = await client.get(f"/api/orders/{o['id']}", headers=other)
    assert r.status_code == 404 and code(r) == "ORDER_NOT_FOUND"
    assert (await client.post(f"/api/orders/{o['id']}/cancel", headers=other)).status_code == 404
    assert [x["id"] for x in (await client.get("/api/orders", headers=user)).json()] == [o["id"]]
    assert (await client.get("/api/orders", headers=other)).json() == []
