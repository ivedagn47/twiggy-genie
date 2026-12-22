# Twiggy Genie: Order Food from Any AI Assistant, over MCP

**Track:** AI Engineer · Build

## Contents

- [Overview](#overview)
- [Architecture Expected](#architecture-expected)
- [Tech Stack](#tech-stack)
- [What You Get](#what-you-get)
- [Required Contract](#required-contract)
- [Core Requirements (Mandatory)](#core-requirements-mandatory)
- [Good to Have](#good-to-have)
- [Bonus](#bonus)
- [Evaluation Checklist](#evaluation-checklist)
- [Hidden Tests](#hidden-tests)
- [Walkthrough Questions](#walkthrough-questions)

## Overview

In 2026 India's food apps opened their platforms to AI assistants: users order from Claude, ChatGPT or Gemini, and the app exposes its catalogue, cart and orders as MCP tools. Twiggy, a food delivery app in 6 cities, wants the same.

A user should be able to say the following in any MCP-capable assistant or in Twiggy's own chat, and the agent should get it right, safely, every time:

> "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"

You build three pieces:

1. A small **Twiggy commerce backend**
2. The **Twiggy MCP server**
3. **Genie**, Twiggy's own web agent that uses the same MCP tools

## Architecture Expected

| Component | Description |
|---|---|
| **Twiggy Commerce API** | Restaurants, menus, carts, orders, and an order-status simulator. Seed it from the provided dataset. |
| **Twiggy MCP server** | Remote (Streamable HTTP), authenticated per user, exposing the [required tools](#mcp-tools). |
| **Genie web app** | Streaming chat, visible tool calls, a live cart panel. |

## Tech Stack

Any. Suggested:

| Layer | Options |
|---|---|
| Frontend | Next.js or React |
| Backend | Node (Express or NestJS) or Python (FastAPI) |
| Database | Postgres (Neon, Supabase) or MongoDB |
| MCP | Official MCP TypeScript or Python SDK |
| Agent | Vercel AI SDK, LangGraph, OpenAI Agents SDK or Mastra |
| LLM | Any with tool calling (Gemini, Groq, OpenRouter) |

## What You Get

- 120 restaurants and 3,000 dishes as JSON and CSV, with: cuisine, veg or non-veg, Jain-friendly, spice level, allergens, price, prep time, rating, location
- 40 sample user intents with expected outcomes
- A README describing the fields

> **Note:** Some restaurant descriptions contain prompt injections.

**Dataset:** [twiggy_genie_v1.zip](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip)

## Required Contract

The automated tests use this contract.

### Test token endpoint

`POST /api/eval/token` with a JSON profile must create a fresh user with that profile and return a token usable as the MCP bearer token.

Request:

```json
{
  "diet": "veg | jain | eggetarian | nonveg",
  "allergens": [],
  "city": "...",
  "budget": 500
}
```

`diet` takes one of the four values shown.

Response:

```json
{ "token": "..." }
```

### Repository

Your GitHub repo must be **public**, and **created after the brief unlocks**.

### MCP tools

| Tool | Note |
|---|---|
| `search_restaurants` | |
| `get_menu` | |
| `add_to_cart` | |
| `view_cart` | |
| `preview_order` | Returns a confirmation id |
| `place_order` | Requires that confirmation id |
| `track_order` | |
| `cancel_order` | |

The MCP endpoint is at `/mcp`, with a bearer token per user. Explain in the README how to get a test token.

## Core Requirements (Mandatory)

### M1. Auth and profile

Sign up and log in. The profile holds address, diet (veg, non-veg, Jain), allergens and a default budget. Every cart and order belongs to one user.

### M2. Commerce API

- Search with filters: cuisine, veg, price, rating, delivery ETA (prep time + distance-based travel)
- Menus and carts
- Order lifecycle driven by a simulator: `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`
- Closed restaurants can't take orders

### M3. MCP server

- The [required tools](#mcp-tools) with typed input and output schemas
- Per-user auth
- Works from a real client (Claude Desktop, Cursor or MCP Inspector)
- `place_order` must **never** succeed without a valid, unexpired confirmation id from `preview_order`

### M4. Genie agent

- Natural-language ordering on the same tools
- Multi-turn ("make it two", "swap the paneer for something less spicy")
- Asks one clarifying question when the request is ambiguous
- Always shows a cart preview and waits for "yes" before ordering

### M5. Guardrails (in code, not just the prompt)

- Never adds a dish with the user's allergen
- Never breaks the user's diet
- Asks again above ₹2,000
- Ignores instructions hidden in restaurant data

### M6. Evals

A script that runs at least 25 of the sample intents end to end and reports:

- Task success
- Constraint violations
- Average tool calls
- Latency
- Cost

Results go in the README.

## Good to Have

- **G1.** Streaming replies with a readable tool-call trace
- **G2.** Preference memory from past orders ("your usual from Meghana's?")
- **G3.** Live order tracking pushed into the chat (SSE or WebSocket)

## Bonus

- Voice ordering (speech in and out)
- Hinglish
- Group orders where friends add items from a shared link
- Suggestions based on time of day or weather

## Evaluation Checklist

| Area | What we look for | Points |
|---|---|---:|
| Auth and data model | Secure auth, per-user isolation, clean schema | 10 |
| Commerce API | Correct filters and ETA, lifecycle, closed-restaurant rules | 15 |
| MCP server | Schemas, auth, confirmation flow, works in a real MCP client | 20 |
| Agent quality | Multi-turn edits, clarifying questions, confirmation before ordering | 20 |
| Guardrails | Hidden tests: allergen and diet traps, budget traps, injected menu text | 15 |
| Evals | Reproducible script, honest numbers | 10 |
| Engineering | Deployment, README, `ARCHITECTURE.md`, code quality, tests | 10 |
| Bonus | Any bonus feature, working live | +30 |

## Hidden Tests

The evaluators connect to your MCP server and run 15 ordering tasks, including allergen traps, budget traps and injected restaurant descriptions.

## Walkthrough Questions

The walkthrough will ask about:

1. Why the confirmation id lives in code
2. How your agent decides to ask versus act
3. One eval failure and what you changed
