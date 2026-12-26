# Architecture

> Status: built through the Genie UI and evals. Sections below describe what is implemented.

```mermaid
flowchart LR
    Browser["Browser"]
    Evals["evals/run.py<br/>(HTTP client)"]
    MCPClient["Any MCP client<br/>(Claude Desktop, Inspector)"]

    subgraph Web["Next.js: display only"]
        UI["Chat, cart panel,<br/>login, profile"]
        Proxy["Rewrites /api/* to FastAPI"]
    end

    subgraph API["FastAPI backend"]
        REST["REST: auth, commerce,<br/>eval token, Genie chat (SSE)"]
        MCP["/mcp: MCP server<br/>10 tools, bearer per user"]
        Services["Services: rules and guardrails<br/>(DomainError codes)"]
        Genie["Genie agent (LangGraph)<br/>understand, act, pauses"]
        Sim["Order simulator<br/>status from placed_at + clock"]
    end

    DB[("Postgres<br/>users, carts, orders,<br/>genie threads, checkpoints")]
    LLM["LLM provider<br/>(Gemini or OpenRouter)"]
    Judge["Judge model<br/>(evals only)"]

    Browser -->|"same origin"| UI
    UI --> Proxy
    Proxy -->|"HTTP, SSE"| REST
    Evals -->|"HTTP"| REST
    MCPClient -->|"Streamable HTTP"| MCP
    REST --> Services
    MCP --> Services
    Genie -->|"calls the same tools<br/>as an MCP client"| MCP
    Genie -->|"tool calling only"| LLM
    Evals -.->|"reply quality"| Judge
    Services --> DB
    Services --> Sim
    Genie -->|"thread state"| DB
```

Rules shown by the arrows: the web UI holds no keys or business rules. Genie reaches the tools through `/mcp` with the user's token, the same as any MCP client, so every guardrail applies to it too. Only the Genie agent talks to the LLM, and only for understanding, acting and classifying a yes or no. The eval harness is an HTTP client of the running backend.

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

## Commerce API

**Layers.** Routers (`app/api`) handle HTTP only. Services (`app/services`) hold every rule. Repositories (`app/repositories`) run the SQLAlchemy queries. REST routes, the MCP tools and the eval script all call the same service functions, so no single path can skip a rule. A rule violation raises `DomainError(code, message, status, **details)` with an `UPPER_SNAKE` code: for example `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED` or `CONFIRMATION_STALE`. REST turns it into `{"error": {"code", "message", "details"}}`. MCP turns it into an `isError` result. Non-blocking problems, such as `OVER_BUDGET` and `HIGH_VALUE_ACK_REQUIRED`, appear in the cart's and preview's `warnings` list as `{code, message}`.

**Rules and where they run**

| Rule | Where |
|---|---|
| Diet and allergens (`services/policy.py`) | Search and menus mark each dish `allowed` with `not_allowed_reasons` rather than hiding it. `add_to_cart`, `preview_order` and `place_order` refuse a disallowed dish. |
| Closed restaurant (`is_open` flag only; `open_hours` is shown but not enforced) | `add_to_cart`, `preview_order` and `place_order` |
| Same city only | Search is limited to the user's city. Menus elsewhere can be viewed (`deliverable: false`) but not ordered from. |
| One open cart per user, from one restaurant | `add_to_cart` refuses a dish from another restaurant with `cart_restaurant_conflict`. The cart must be cleared first. |
| Confirmation id | `place_order` needs a confirmation that belongs to the user, is unused and unexpired, and still matches the cart. The preview stores a SHA-256 of the cart's sorted (dish_id, quantity) pairs, and `place_order` recomputes it; a mismatch gives `CONFIRMATION_STALE`. It is consumed with an atomic `UPDATE … WHERE used_at IS NULL`. |
| Above ₹2,000 | The preview sets `requires_high_value_ack`. `place_order` then also needs `high_value_ack=true`. |
| Profile budget | Advisory: the cart and preview set `over_budget` and add a warning. |
| Prices fixed | Order items copy name, price and quantity from the preview snapshot. |
| Injected descriptions (`services/text_safety.py`) | Instruction-like sentences are removed from every response (`description_redacted: true`). The raw text stays in the database. |

**ETA.** `services/geo.py` gives travel time as the haversine distance at `TRAVEL_SPEED_KMH` (default 20) plus `PICKUP_BUFFER_MINUTES` (default 5). A dish's ETA is its `prep_minutes` plus travel; an order's ETA uses its slowest dish. The search filter and every reported ETA call these same functions.

**Search.** SQL handles city, open, cuisine, text, price, rating, spice and the extra allergen exclusions. The service then applies the diet filter, the ETA filter and `allowed_only`. It returns restaurants that have at least one matching dish, with their top matching dishes, sorted by rating, ETA or price.

**Order lifecycle.** No background worker. The status is derived from `placed_at` and the clock (`app/core/clock.py`) each time an order is read, through `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. The stages follow the order's own times: accepted after 1 minute, preparing after 2, out for delivery when the dishes' prep time is done, and delivered at the order's ETA (`stage_offsets` in `app/services/orders.py`). `SIM_SPEEDUP` divides every offset for demos (60 turns minutes into seconds). Every status reached is written to `order_events` with the time it was reached; a unique `(order_id, status)` constraint keeps duplicates out. Order history and live tracking read the same table. Cancellation is allowed while the order is PLACED or ACCEPTED. Tests replace `clock.now` to move time forward.

**REST routes.**
- `GET /api/restaurants`: search.
- `GET /api/restaurants/{id}/menu`
- `GET|DELETE /api/cart`: view or clear the cart.
- `POST /api/cart/items`
- `PATCH|DELETE /api/cart/items/{dish_id}`
- `POST /api/orders/preview`
- `POST /api/orders`: place an order.
- `GET /api/orders`
- `GET /api/orders/{id}`
- `POST /api/orders/{id}/cancel`

## MCP server

`app/mcp/server.py` runs inside the FastAPI process. It's mounted at `/mcp` in stateless Streamable HTTP mode (`stateless_http=True`), so no MCP session state lives on the server. That lets it survive restarts and run on several instances.

- **Tools:** the 8 from the brief, plus `update_cart_item` (set a quantity; 0 removes the item) and `clear_cart`. Genie needs both for "make it two" and swaps. Each tool calls exactly one service function, the same one the matching REST route calls.
- **Identity:** `RequireUser` checks the bearer token on every request and puts the user id on the request. Tools read it with `current_user_id(ctx)`. No tool takes a `user_id` argument.
- **Schemas:** every input is typed, and every output is a Pydantic model published as the tool's `outputSchema`. The return annotation is `Annotated[CallToolResult, Model]`. Successful results are validated against the model.
- **Errors:** a `DomainError` becomes `isError: true` with `{code, message, details}` as JSON in the text content, and no `structuredContent`. MCP Inspector 2.20, which is built on the TypeScript SDK, checks `structuredContent` against the success `outputSchema` even on error results. With an error object there, it rejected the result instead of showing the code. Invalid filter combinations give `INVALID_ARGUMENT`. A missing required argument is caught by the SDK's own schema validation before the tool runs, so it returns `isError` with a text message only.
- **Restaurant text:** MCP outputs use `RestaurantInfo`, which holds only structured dataset fields. Descriptions are never sent to MCP clients. The REST API still returns the cleaned description.
- **Annotations:** tools that only read are marked `readOnlyHint`. `clear_cart` and `cancel_order` are marked `destructiveHint`.
- **`track_order`:** without an `order_id`, it returns the user's most recent order.

## Genie agent

`backend/app/agent/` holds a LangGraph graph. It runs in the backend process and reaches the tools as an **MCP client of this server's own `/mcp`**, using the user's bearer token. Genie therefore uses the same tools, auth and guardrails as Claude Desktop or any other MCP client.

**Where the LLM runs.** In three places only:
- `understand`, which turns the message into an `Intent`: what kind of request it is, the dish, and any limits.
- `act`, which searches and edits the cart with `search_restaurants`, `get_menu`, `view_cart`, `add_to_cart` and `update_cart_item`. It runs at most `GENIE_MAX_TOOL_ROUNDS` (8) rounds. If it runs out of rounds, or the model stops without text, one closing call (tools ignored) must answer from the results so far; if that is empty too, a fixed reply is used. A turn never ends silent. The profile budget is shown to the model as a default the user's own request overrides; in code it is only an `OVER_BUDGET` warning.
- inside the pause nodes, where it classifies the user's reply as yes, no or change.

Everything else is a fixed route in code:

```
understand ─┬─ clarify (one question) ─ fallback ("I can search, edit your cart, place or track an order")
            ├─ set_limits ("my budget is 600") ─→ check_constraints (cart re-checked, previewed again)
            ├─ track / show_cart / cancel_prepare → await_cancel (pause) → cancel_order
            ├─ checkout ─┐
            └─ act ──────┴→ check_constraints → preview_order → await_confirm (pause) → place_order
                  └→ switch_prepare → await_switch (pause) → clear_cart + add_to_cart     └→ await_high_value (pause, > INR 2,000)
```

**Ordering safeguards**
- `place_order` is reachable only from the pause nodes, so ordering without a yes is impossible by construction. The confirmation check inside `place_order` is the safety net behind this.
- The LLM is never offered `preview_order`, `place_order`, `cancel_order` or `clear_cart`. If it asks for one anyway, it gets `TOOL_NOT_ALLOWED`.

**When Genie asks instead of acting.** These are rules in `_route`. Genie asks one question when:
- the request has nothing specific in it ("something nice");
- an edit refers to an empty cart ("make it two");
- a named dish matches several different dishes, ignoring size and variant suffixes.

It asks at most once per request. After the user answers, it acts on its best guess.

**A message that only states a limit** ("my budget is 600", "no dairy", "in 20 minutes") is the `set_limits` intent. The limit is merged into this chat's constraints, but the saved profile is not changed. If the cart has items, it is checked again and a fresh preview is shown when it fits; otherwise Genie notes the limit and asks what to find.

**Request limits in code.** Limits stated in the message ("under 300", "in 30 minutes", "no dairy", "I'm vegetarian") are stored in the graph state.
- They are added to every `search_restaurants` call, whatever the LLM passes.
- `check_constraints` checks the cart against them before any preview.
- A cart that breaks a limit gets one fix attempt. If it still breaks, Genie explains instead of previewing.

**State and streaming**
- **Thread state:** saved per thread in Postgres by LangGraph's `AsyncPostgresSaver`, which creates its own `checkpoint*` tables at startup. The `genie_threads` table maps each thread to its user.
- **Endpoint:** `POST /api/genie/chat` streams SSE events: `thread`, `text` (token by token from `act`, whole messages from fixed nodes), `tool_call`, `tool_result`, `cart_updated`, `awaiting_confirmation`, `status` (what Genie is doing, e.g. "Searching restaurants…"), `error` and `done`.
- **Pauses:** use LangGraph `interrupt()`. While a thread is paused, the next message on that thread is the answer. It can be typed text, which the LLM classifies, or a structured `action` `{type: confirm|decline, confirmation_id}` from a UI button, which skips the LLM. For an order, the action's id must equal the paused preview's id; otherwise it counts as a no. `place_order` still checks the id on the server either way.
- **History:** `GET /api/genie/threads/{id}` (owner only) reads the checkpoint and returns the visible messages plus the pending interrupt payload.

**Run log.** Each turn writes a `genie_runs` row with:
- the outcome (`clarify`, `preview`, `placed`, `fallback`, `constraints_unmet`, …)
- the tool calls, each with its args, ok/code and milliseconds
- the number of LLM calls and the input and output tokens
- the cost (from `LLM_*_COST_PER_MTOK`), latency and any error

**LLM.** `ChatModelLLM` wraps a LangChain chat model built from `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`. Gemini's host gets the native `ChatGoogleGenerativeAI` client: Gemini 3 returns a thought signature with each tool call, and it must be sent back in the next request of the tool loop. The OpenAI-compatible client drops it, and Gemini then answers 400. `act` therefore keeps the model's whole message (content and `additional_kwargs`) in the loop. Any other endpoint uses `ChatOpenAI`. Structured outputs use function calling. Tests swap in a scripted fake (`tests/fake_llm.py`) through the `GenieLLM` interface.

## Web UI

`frontend/` (Next.js 16 App Router, Tailwind, shadcn/ui) is display only: it holds no LLM key and no business rule.

- **One origin.** `next.config.ts` rewrites `/api/*` to FastAPI (`BACKEND_URL`), so the httpOnly `twiggy_token` cookie is first-party and the browser never learns the backend URL.
- **Pages.** `/` (chat with the cart beside it), `/login` (log in or sign up) and `/profile` (edits through `PATCH /api/auth/me`). Each page's server component reads the cookie, checks it against `/api/auth/me` inside `<Suspense>` (required with `cacheComponents`), and redirects. Client components run the chat.
- **Stream.** `fetch` POSTs to `/api/genie/chat` and reads the body as SSE (`src/lib/genie/sse.ts`). It doesn't use EventSource, because the request is a POST with a JSON body.
- **State.** One reducer (`src/lib/genie/reducer.ts`) folds every event into the messages, each reply's tool calls, the cart, the latest preview and the pending confirmation.
- **Rendering.** Model text goes through `react-markdown` with `skipHtml`. Links become plain text and images are dropped, so nothing from the model or restaurant data is inserted as HTML.
- **Steps.** Under each reply, a plain-language steps line ("Searched ×2 · Added to cart · Prepared preview") replaces the raw tool list. Raw tool names and arguments are not shown in the UI. The cart panel shows items, quantities, subtotal, ETA, warnings, the preview and Confirm/No buttons. The buttons send the structured action described above.
- **Streaming.** Real tokens are appended as they arrive. The UI types each live reply out a few characters per frame (`typed-text.tsx`), which smooths the bursts some free models emit and the fixed messages that arrive whole. While no text has arrived, the bubble shows the latest `status` event instead of a bare "Thinking…".
- **Reload.** The thread id is kept in `localStorage`; on load the chat calls `GET /api/genie/threads/{id}` and `GET /api/cart`.

## Evals

`evals/` is a client of the running backend and nothing more. It talks HTTP only, so it exercises auth, the agent, `/mcp` and the guardrails exactly as deployed. It runs against the Docker Compose stack (`docker compose up -d --wait`). The backend image migrates and seeds at start and reads `backend/.env` from a read-only mount.

- `run.py` creates a user per run, drives the chat, says "yes" only where the intent is about confirming, and reads back the cart, orders and profile.
- `checks.py` holds the deterministic verdicts, with reason codes. Ground truth is the dataset files, not the backend's policy code, so a guardrail bug can't hide behind the same bug in the checker.
- `judge.py` is the LLM judge for reply quality only, on a different model. It is reported separately.
- `report.py` holds the summary metrics and the README table generated from result files.
- `compare.sh` recreates the backend container with `LLM_MODEL=<model>` for each model and runs the full eval.

The SSE `done` event carries `model`. The `error` event carries a coarse `code`: `LLM_RATE_LIMITED`, `LLM_UNAVAILABLE` or `INTERNAL`. This separates provider outages from agent failures without exposing error text. Cost is computed from token counts and the `MODEL_PRICES` table in config.

## Data model

Defined in `backend/app/db/models.py`, migrated with Alembic: `users`, `auth_tokens`, `restaurants`, `dishes`, `carts`, `cart_items`, `order_confirmations`, `orders`, `order_events`, `genie_threads`, `genie_runs` (plus LangGraph's checkpoint tables). Restaurant and dish ids keep the dataset values (R001, D0001).
