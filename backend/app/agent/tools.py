"""Genie reaches the tools as an MCP client of this server's /mcp endpoint, with the user's
bearer token: the same tools, auth and guardrails as Claude Desktop or any other client."""

import json
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

import httpx2
from langgraph.config import get_stream_writer
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from app.agent.llm import RunMetrics
from app.agent.state import drop_null_strings

CART_TOOLS = {"add_to_cart", "update_cart_item", "clear_cart", "view_cart"}

McpFactory = Callable[[str], AbstractAsyncContextManager[ClientSession]]


def http_mcp_factory(url: str) -> McpFactory:
    @asynccontextmanager
    async def open_session(token: str) -> AsyncIterator[ClientSession]:
        http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
        async with http, streamable_http_client(url, http_client=http) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    return open_session


def asgi_mcp_factory(app, url: str = "http://localhost/mcp") -> McpFactory:
    """For tests: the MCP client talks to the ASGI app in-process."""

    @asynccontextmanager
    async def open_session(token: str) -> AsyncIterator[ClientSession]:
        http = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers={"Authorization": f"Bearer {token}"},
            base_url="http://localhost",
        )
        async with http, streamable_http_client(url, http_client=http) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    return open_session


# Shown in the chat while a tool runs (the `status` SSE event).
TOOL_STATUS = {
    "search_restaurants": "Searching restaurants…",
    "get_menu": "Reading the menu…",
    "add_to_cart": "Adding to your cart…",
    "update_cart_item": "Updating your cart…",
    "clear_cart": "Clearing your cart…",
    "view_cart": "Checking your cart…",
    "preview_order": "Preparing your preview…",
    "place_order": "Placing your order…",
    "track_order": "Checking your order…",
    "cancel_order": "Cancelling your order…",
}


@dataclass
class ToolOutcome:
    ok: bool
    data: dict
    code: str | None = None

    def for_llm(self) -> str:
        return json.dumps(_compact(self.data) if self.ok else self.data)


def _compact(data: dict) -> dict:
    """Trim search/menu results to what the LLM needs, to save tokens."""
    keep_dish = (
        "id",
        "name",
        "price",
        "spice_level",
        "veg_type",
        "allergens",
        "eta_minutes",
        "allowed",
        "not_allowed_reasons",
    )
    if "results" in data:
        return {
            "results": [
                {
                    "restaurant_id": r["id"],
                    "restaurant": r["name"],
                    "cuisine": r["cuisine"],
                    "rating": r["rating"],
                    "is_open": r["is_open"],
                    "dishes": [{k: d[k] for k in keep_dish} for d in r["matching_dishes"]],
                }
                for r in data["results"]
            ]
        }
    if "dishes" in data and "restaurant" in data:
        r = data["restaurant"]
        return {
            "restaurant_id": r["id"],
            "restaurant": r["name"],
            "is_open": r["is_open"],
            "dishes": [{k: d[k] for k in keep_dish} for d in data["dishes"]],
        }
    return data


class McpToolbox:
    def __init__(self, session: ClientSession, metrics: RunMetrics) -> None:
        self.session = session
        self.metrics = metrics
        self._schemas: dict[str, dict] | None = None

    async def schemas(self, names: list[str]) -> list[dict]:
        """OpenAI-style function definitions for the named tools, from the server's tool list."""
        if self._schemas is None:
            listed = await self.session.list_tools()
            self._schemas = {
                t.name: {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": t.input_schema,
                    },
                }
                for t in listed.tools
            }
        return [self._schemas[n] for n in names]

    async def call(self, name: str, args: dict | None = None) -> ToolOutcome:
        # Drop "None"/"null" strings some models send for empty fields, so an optional argument
        # left out is not sent as an invalid value. The server still validates everything.
        args = drop_null_strings(args or {})
        writer = get_stream_writer()
        call_id = uuid.uuid4().hex[:8]
        if status := TOOL_STATUS.get(name):
            writer({"type": "status", "text": status})
        writer({"type": "tool_call", "id": call_id, "name": name, "args": args})
        started = time.perf_counter()
        result = await self.session.call_tool(name, args)
        ms = round((time.perf_counter() - started) * 1000)

        if result.is_error:
            text = result.content[0].text if result.content else ""
            try:
                data = json.loads(text)
            except ValueError:  # SDK-level errors (e.g. schema validation) are plain text
                data = {"code": "INVALID_ARGUMENT", "message": text, "details": {}}
            outcome = ToolOutcome(False, data, data.get("code"))
        else:
            outcome = ToolOutcome(True, result.structured_content or {})

        self.metrics.tool_calls.append(
            {"name": name, "args": args, "ok": outcome.ok, "code": outcome.code, "ms": ms}
        )
        writer(
            {
                "type": "tool_result",
                "id": call_id,
                "name": name,
                "ok": outcome.ok,
                "code": outcome.code,
                "result": outcome.data,
            }
        )
        if outcome.ok and name in CART_TOOLS:
            writer({"type": "cart_updated", "cart": outcome.data})
        return outcome
