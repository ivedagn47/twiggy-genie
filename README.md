# Twiggy Genie

Order food from any MCP-capable AI assistant. Three pieces: the Twiggy commerce API, the Twiggy MCP server and Genie, Twiggy's own web agent. See [problem_statement.md](problem_statement.md) for the brief and [ARCHITECTURE.md](ARCHITECTURE.md) for the design.

> Status: project setup only. The API, MCP tools, agent and UI are not implemented yet.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for the backend)
- Node.js 20+
- Docker (for local Postgres), or a [Neon](https://neon.tech) database

## Setup

```bash
# Database (local). For Neon, skip this and set DATABASE_URL in backend/.env.
docker compose up -d --wait db

# Backend
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head        # create tables
uv run python -m app.db.seed       # load data/twiggy_genie_v1 (safe to re-run)
uv run uvicorn app.main:app --reload --port 8000

# Frontend (new terminal)
cd frontend
cp .env.example .env.local
npm install
npm run gen:api                    # TypeScript types from the FastAPI OpenAPI schema
npm run dev
```

## Test token

`POST /api/eval/token` creates a fresh user with the given profile and returns a bearer token for the API and the MCP endpoint at `/mcp`. Every field except `diet` is optional (`city` defaults to Bengaluru).

```bash
curl -s -X POST http://localhost:8000/api/eval/token \
  -H 'content-type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
# {"token": "tg_..."}
```

Send it as `Authorization: Bearer tg_...` to `/mcp` (for example in MCP Inspector) or to any `/api` route. Tokens last 7 days (`ACCESS_TOKEN_TTL_MINUTES`), and `POST /api/auth/logout` revokes one. Set `ENABLE_EVAL_TOKEN=false` to switch the endpoint off.

Regular accounts use `POST /api/auth/signup` and `POST /api/auth/login`. Both return a token and also set it as an httpOnly cookie for the web app.

### Connecting an MCP client

The endpoint is `http://localhost:8000/mcp` (Streamable HTTP). Every request needs the header `Authorization: Bearer <token>`.

- **MCP Inspector:** run `npx @modelcontextprotocol/inspector`. Choose the Streamable HTTP transport, enter the URL, and add the header.
- **Clients that only support stdio** (some Claude Desktop setups): bridge with `npx mcp-remote http://localhost:8000/mcp --header "Authorization: Bearer <token>"`.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item`, `clear_cart`, `view_cart`, `preview_order`, `place_order`, `track_order` and `cancel_order`. `place_order` only succeeds with a fresh `confirmation_id` from `preview_order` for an unchanged cart.

If you deploy the API, add its host name to `MCP_ALLOWED_HOSTS`, or `/mcp` answers `421 Misdirected Request`.

## Evals

To be documented: results of running the sample intents end to end.
