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

## Data model

Defined in `backend/app/db/models.py`, migrated with Alembic: `users`, `restaurants`, `dishes`, `carts`, `cart_items`, `order_confirmations`, `orders`, `order_events`. Restaurant and dish ids keep the dataset values (R001, D0001).
