"""Runs one user turn through the graph and yields stream events. Also logs the run."""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent.graph import GenieContext
from app.agent.llm import GenieLLM, RunMetrics
from app.agent.tools import McpFactory, McpToolbox
from app.core.config import cost_usd, get_settings
from app.db.models import GenieRun
from app.db.session import SessionLocal

log = logging.getLogger(__name__)


@dataclass
class GenieRuntime:
    graph: CompiledStateGraph
    llm: GenieLLM | None  # None until LLM_API_KEY and LLM_MODEL are set
    mcp_factory: McpFactory

    @property
    def model_name(self) -> str:
        return self.llm.model_name if self.llm else ""


def error_code(exc: BaseException) -> str:
    """A coarse, safe category for the client: lets callers (and evals) tell a provider outage
    or quota limit from a bug, without exposing the error text."""
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    name = type(exc).__name__.lower()
    text = str(exc)[:300].lower()
    if status == 429 or "ratelimit" in name or "resource_exhausted" in text or " 429" in text:
        return "LLM_RATE_LIMITED"
    if status in (500, 502, 503, 504) or "unavailable" in text or "timeout" in name:
        return "LLM_UNAVAILABLE"
    return "INTERNAL"


async def thread_view(rt: GenieRuntime, thread_id: uuid.UUID) -> dict:
    """A thread's visible messages and what it is waiting for, read from the checkpointer."""
    snapshot = await rt.graph.aget_state({"configurable": {"thread_id": str(thread_id)}})
    messages = []
    for m in (snapshot.values or {}).get("messages", []):
        text = m.content if isinstance(m.content, str) else ""
        if m.type == "human" and not str(m.id or "").startswith("check-"):
            messages.append({"role": "user", "text": text})
        elif m.type == "ai" and text and not getattr(m, "tool_calls", None):
            messages.append({"role": "assistant", "text": text})
    waiting = [i.value for t in snapshot.tasks for i in t.interrupts]
    return {
        "thread_id": str(thread_id),
        "messages": messages,
        "awaiting": waiting[0] if waiting else None,
    }


async def run_turn(
    rt: GenieRuntime,
    *,
    user_id: uuid.UUID,
    profile: dict,
    token: str,
    thread_id: uuid.UUID,
    message: str,
    action: dict | None = None,
) -> AsyncIterator[dict]:
    """Events: text, tool_call, tool_result, cart_updated, awaiting_confirmation, error, done."""
    assert rt.llm is not None
    metrics = RunMetrics()
    started = time.perf_counter()
    error: str | None = None
    config = {"configurable": {"thread_id": str(thread_id)}}
    try:
        snapshot = await rt.graph.aget_state(config)
        waiting = any(task.interrupts for task in snapshot.tasks)
        payload = (
            Command(resume=action or message)
            if waiting
            else {"messages": [HumanMessage(content=message)]}
        )
        async with rt.mcp_factory(token) as session:
            ctx = GenieContext(
                llm=rt.llm, tools=McpToolbox(session, metrics), metrics=metrics, profile=profile
            )
            async for mode, chunk in rt.graph.astream(
                payload, config, context=ctx, stream_mode=["custom", "updates"]
            ):
                if mode == "custom":
                    yield chunk
                elif "__interrupt__" in chunk:
                    yield {"type": "awaiting_confirmation", **chunk["__interrupt__"][0].value}
    except Exception as e:  # noqa: BLE001 - the stream must end with an event, not a broken connection
        log.exception("genie turn failed")
        root = e
        while isinstance(root, BaseExceptionGroup) and root.exceptions:  # task groups wrap errors
            root = root.exceptions[0]
        error = f"{type(root).__name__}: {root}"[:2000]
        metrics.outcome = "error"
        yield {
            "type": "error",
            "code": error_code(root),
            "message": "Genie ran into a problem. Please try again.",
        }

    latency_ms = round((time.perf_counter() - started) * 1000)
    s = get_settings()
    cost = cost_usd(s, rt.model_name, metrics.input_tokens, metrics.output_tokens)
    yield {
        "type": "done",
        "outcome": metrics.outcome,
        "model": rt.model_name,
        "tool_calls": len(metrics.tool_calls),
        "latency_ms": latency_ms,
        "input_tokens": metrics.input_tokens,
        "output_tokens": metrics.output_tokens,
    }
    async with SessionLocal() as db:
        db.add(
            GenieRun(
                thread_id=thread_id,
                user_id=user_id,
                message=message,
                outcome=metrics.outcome,
                model=rt.llm.model_name,
                tool_calls=metrics.tool_calls,
                llm_calls=metrics.llm_calls,
                input_tokens=metrics.input_tokens,
                output_tokens=metrics.output_tokens,
                cost_usd=cost,
                latency_ms=latency_ms,
                error=error,
            )
        )
        await db.commit()
