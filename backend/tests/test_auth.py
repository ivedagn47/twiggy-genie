from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.core.config import get_settings
from app.core.security import hash_token
from app.db.models import AuthToken
from app.db.session import SessionLocal

SIGNUP = {
    "email": "Asha@Example.com",
    "password": "correct horse",
    "diet": "veg",
    "allergens": ["Peanuts", "tree nuts"],
    "city": "bangalore",
    "budget": 400,
}
MCP_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {"accept": "application/json, text/event-stream"}


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


async def signup(client, **overrides) -> dict:
    r = await client.post("/api/auth/signup", json={**SIGNUP, **overrides})
    assert r.status_code == 201, r.text
    client.cookies.clear()  # each test chooses its own credentials explicitly
    return r.json()


async def test_signup_normalises_profile_and_hashes_password(client):
    body = await signup(client)
    user = body["user"]
    assert body["token"].startswith("tg_")
    assert user["email"] == "asha@example.com"
    assert user["city"] == "Bengaluru"
    assert user["allergens"] == ["peanut", "tree_nut"]
    assert user["lat"] is not None  # defaults to the city centre

    r = await client.get("/api/auth/me", headers=bearer(body["token"]))
    assert r.status_code == 200 and r.json()["id"] == user["id"]
    assert "password" not in str(r.json())


async def test_signup_sets_httponly_cookie_that_authenticates(client):
    r = await client.post("/api/auth/signup", json=SIGNUP)
    cookie = r.headers["set-cookie"]
    assert get_settings().cookie_name in cookie
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert (await client.get("/api/auth/me")).status_code == 200  # cookie only, no header
    client.cookies.clear()


async def test_duplicate_email_rejected_case_insensitively(client):
    await signup(client)
    r = await client.post("/api/auth/signup", json={**SIGNUP, "email": "ASHA@example.com"})
    assert r.status_code == 409


async def test_signup_validation(client):
    for bad in ({"password": "short"}, {"city": "Atlantis"}, {"diet": "carnivore"}):
        r = await client.post("/api/auth/signup", json={**SIGNUP, **bad})
        assert r.status_code == 422, bad


async def test_login(client):
    await signup(client)
    ok = await client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse"}
    )
    assert ok.status_code == 200 and ok.json()["token"].startswith("tg_")
    client.cookies.clear()

    wrong = await client.post(
        "/api/auth/login", json={"email": "asha@example.com", "password": "wrong password"}
    )
    unknown = await client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "correct horse"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # no hint about which part was wrong


async def test_missing_malformed_and_unknown_tokens_rejected(client):
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.get("/api/auth/me", headers={"authorization": "Basic abc"})
    assert r.status_code == 401
    r = await client.get("/api/auth/me", headers=bearer("tg_not-a-real-token"))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


async def test_logout_revokes_token_and_is_idempotent(client):
    token = (await signup(client))["token"]
    other = (
        await client.post(
            "/api/auth/login", json={"email": "asha@example.com", "password": "correct horse"}
        )
    ).json()["token"]
    client.cookies.clear()

    r = await client.post("/api/auth/logout", headers=bearer(token))
    assert r.status_code == 204
    assert (await client.get("/api/auth/me", headers=bearer(token))).status_code == 401
    assert (await client.post("/api/auth/logout", headers=bearer(token))).status_code == 204
    # Other sessions of the same user stay valid.
    assert (await client.get("/api/auth/me", headers=bearer(other))).status_code == 200


async def test_expired_token_rejected(client):
    token = (await signup(client))["token"]
    async with SessionLocal() as s:
        await s.execute(
            update(AuthToken)
            .where(AuthToken.token_hash == hash_token(token))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await s.commit()
    assert (await client.get("/api/auth/me", headers=bearer(token))).status_code == 401


async def test_eval_token_creates_fresh_user_with_profile(client):
    profile = {"diet": "jain", "allergens": ["dairy"], "city": "Mumbai", "budget": 500}
    t1 = (await client.post("/api/eval/token", json=profile)).json()["token"]
    t2 = (await client.post("/api/eval/token", json=profile)).json()["token"]

    me1 = (await client.get("/api/auth/me", headers=bearer(t1))).json()
    me2 = (await client.get("/api/auth/me", headers=bearer(t2))).json()
    assert me1["id"] != me2["id"]
    assert (me1["diet"], me1["allergens"], me1["city"], me1["budget"]) == (
        "jain",
        ["dairy"],
        "Mumbai",
        500,
    )
    assert me1["email"] is None


async def test_eval_token_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_eval_token", False)
    r = await client.post("/api/eval/token", json={"diet": "veg", "city": "Pune"})
    assert r.status_code == 404


async def test_mcp_requires_valid_bearer_token(client):
    r = await client.post("/mcp", json=MCP_INIT, headers=MCP_HEADERS)
    assert r.status_code == 401

    token = (await client.post("/api/eval/token", json={"diet": "veg", "city": "Pune"})).json()[
        "token"
    ]
    r = await client.post("/mcp", json=MCP_INIT, headers={**MCP_HEADERS, **bearer(token)})
    assert r.status_code == 200 and '"result"' in r.text

    await client.post("/api/auth/logout", headers=bearer(token))
    r = await client.post("/mcp", json=MCP_INIT, headers={**MCP_HEADERS, **bearer(token)})
    assert r.status_code == 401


async def test_unknown_paths_still_404(client):
    assert (await client.get("/nope")).status_code == 404


async def test_update_profile(client):
    token = (await signup(client))["token"]
    h = bearer(token)
    r = await client.patch(
        "/api/auth/me",
        json={"diet": "jain", "allergens": ["Peanuts", "milk"], "city": "Mumbai", "budget": 800},
        headers=h,
    )
    assert r.status_code == 200
    me = r.json()
    assert (me["diet"], me["allergens"], me["city"], me["budget"]) == (
        "jain",
        ["dairy", "peanut"],
        "Mumbai",
        800,
    )
    assert round(me["lat"], 2) == 19.08  # moved to the new city's centre
    assert (
        await client.patch("/api/auth/me", json={"city": "Atlantis"}, headers=h)
    ).status_code == 422
    assert (await client.patch("/api/auth/me", json={"budget": 900})).status_code == 401
