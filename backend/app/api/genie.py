import json
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette import EventSourceResponse

from app.agent.runner import GenieRuntime, run_turn, thread_view
from app.api.deps import CurrentUser, SessionDep, token_from_request
from app.db.models import GenieThread

router = APIRouter(prefix="/api/genie", tags=["genie"])


class ConfirmAction(BaseModel):
    """A button click answering Genie's pending question, instead of typed text."""

    type: Literal["confirm", "decline"]
    confirmation_id: str | None = Field(None, description="Required for an order confirmation")


class ChatIn(BaseModel):
    message: str = Field("", max_length=2000)
    action: ConfirmAction | None = None
    thread_id: uuid.UUID | None = Field(None, description="Omit to start a new conversation")

    @model_validator(mode="after")
    def _message_or_action(self) -> "ChatIn":
        if not self.message.strip() and self.action is None:
            raise ValueError("send a message or an action")
        if self.action is not None and self.thread_id is None:
            raise ValueError("an action needs the thread it answers")
        return self


class ThreadOut(BaseModel):
    thread_id: str
    messages: list[dict] = Field(description="[{role: user|assistant, text}]")
    awaiting: dict | None = Field(description="The pending confirmation, if Genie is waiting")


async def _own_thread(
    session: AsyncSession, thread_id: uuid.UUID, user_id: uuid.UUID
) -> GenieThread:
    thread = await session.get(GenieThread, thread_id)
    if thread is None or thread.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "thread not found")
    return thread


@router.post("/chat")
async def chat(body: ChatIn, request: Request, user: CurrentUser, session: SessionDep):
    """Send a message (or a confirm/decline button action) and stream the reply as SSE.

    Events: `thread` {thread_id}, `text` {delta}, `tool_call` {id, name, args},
    `tool_result` {id, name, ok, code, result}, `cart_updated` {cart},
    `awaiting_confirmation` {kind, ...}, `error` {message}, `done` {outcome, tool_calls,
    latency_ms, input_tokens, output_tokens}. While Genie waits for a yes, the next message or
    action on the same thread answers it. An action skips the LLM; for an order it must carry
    the paused preview's confirmation_id.
    """
    rt: GenieRuntime = request.app.state.genie
    if rt.llm is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Genie isn't configured: set LLM_API_KEY and LLM_MODEL",
        )
    if body.thread_id is not None:
        thread = await _own_thread(session, body.thread_id, user.id)
    else:
        thread = GenieThread(user_id=user.id)
        session.add(thread)
        await session.commit()

    # Plain values only: the request's DB session may close before the stream ends.
    thread_id, user_id = thread.id, user.id
    profile = {
        "diet": user.diet.value,
        "allergens": list(user.allergens),
        "city": user.city,
        "budget": user.budget,
    }
    token = token_from_request(request)
    assert token is not None
    action = (
        {"action": body.action.type, "confirmation_id": body.action.confirmation_id}
        if body.action
        else None
    )

    async def events():
        yield {"event": "thread", "data": json.dumps({"thread_id": str(thread_id)})}
        async for ev in run_turn(
            rt,
            user_id=user_id,
            profile=profile,
            token=token,
            thread_id=thread_id,
            message=body.message or f"[{body.action.type}]",
            action=action,
        ):
            yield {"event": ev["type"], "data": json.dumps(ev, default=str)}

    return EventSourceResponse(events())


@router.get("/threads/{thread_id}")
async def get_thread(
    thread_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> ThreadOut:
    """A conversation's messages and pending confirmation, so a reload can restore the chat."""
    await _own_thread(session, thread_id, user.id)
    return ThreadOut(**await thread_view(request.app.state.genie, thread_id))
