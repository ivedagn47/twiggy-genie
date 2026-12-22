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

To be documented: `POST /api/eval/token` returns a bearer token for the MCP endpoint at `/mcp`.

## Evals

To be documented: results of running the sample intents end to end.
