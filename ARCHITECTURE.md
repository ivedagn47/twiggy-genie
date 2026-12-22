# Architecture

> Status: design as agreed for setup. Sections will be filled in as each piece is implemented.

```
Next.js (display only) ──HTTP + SSE──▶ FastAPI
                                        ├── Commerce API, auth, order simulator
                                        ├── /mcp  MCP server (Streamable HTTP, bearer token per user)
                                        └── Genie agent (LangGraph) ──calls──▶ the same MCP tools
                                                   │
                                              Postgres (Neon)
```

| Piece | Stack | Job |
|---|---|---|
| Frontend | Next.js, Tailwind | Login, chat, tool-call trace, live cart panel |
| Backend | FastAPI | Commerce API, auth, order simulator |
| MCP server | Python MCP SDK, mounted in FastAPI at `/mcp` | The 8 tools |
| Agent | LangGraph (Python) | Runs Genie by calling the MCP tools |
| Database | Postgres (Neon) | Users, carts, orders, confirmation ids |

## Decisions

- **The agent runs in Python, not in Next.js.** The frontend sends the user's message to FastAPI and renders what streams back. LLM keys stay on the server, and the eval script runs the agent directly without a browser.
- **One SSE stream** from FastAPI with typed events (`text`, `tool_call`, `tool_result`, `cart_updated`) drives the chat, the tool trace and the cart panel. Live order tracking reuses the same mechanism.
- **Shared types:** the frontend's TypeScript types are generated from FastAPI's OpenAPI schema with `openapi-typescript`.

## Auth

- Passwords are hashed with pwdlib (Argon2). Hashing runs in a worker thread so it doesn't block the event loop.
- Tokens are opaque random strings (`tg_…`). Only their SHA-256 is stored, in `auth_tokens`, with an expiry and a `revoked_at` that logout sets. Opaque tokens were chosen over JWTs so a token can be revoked at once.
- **One check for every entry point:** `authenticate_request` in `app/api/deps.py` reads `Authorization: Bearer` first and then the web app's httpOnly cookie. REST routes use it as a FastAPI dependency (`CurrentUser`). `/mcp` is a mounted ASGI app, so FastAPI dependencies don't run there; the `RequireUser` wrapper in `app/mcp/auth.py` calls the same function and puts the user id on the request. MCP tools read it with `current_user_id(ctx)`, never from tool arguments.
- `/mcp` also checks the Host header (DNS-rebinding protection, `MCP_ALLOWED_HOSTS`) and only accepts browser Origins listed in `CORS_ORIGINS`.
- `POST /api/eval/token` creates a user without email or password and returns a token. It goes through the same `create_user` and `issue_token` functions as signup.
- Profile input is normalised when it arrives: city aliases (Bangalore → Bengaluru), diet aliases, and allergen aliases mapped to the dataset's names (peanuts → peanut; nuts → peanut and tree_nut). Until the user gives coordinates, their location defaults to the city centre.

## Data model

Defined in `backend/app/db/models.py`, migrated with Alembic: `users`, `auth_tokens`, `restaurants`, `dishes`, `carts`, `cart_items`, `order_confirmations`, `orders`, `order_events`. Restaurant and dish ids keep the dataset values (R001, D0001).
