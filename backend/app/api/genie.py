import json
import uuid

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sse_starlette import EventSourceResponse

from app.agent.runner import GenieRuntime, run_turn
from app.api.deps import CurrentUser, SessionDep, token_from_request
from app.db.models import GenieThread

router = APIRouter(prefix="/api/genie", tags=["genie"])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: uuid.UUID | None = Field(None, description="Omit to start a new conversation")


@router.post("/chat")
async def chat(body: ChatIn, request: Request, user: CurrentUser, session: SessionDep):
    """Send a message to Genie and stream the reply as Server-Sent Events.

    Events: `thread` {thread_id}, `text` {delta}, `tool_call` {id, name, args},
    `tool_result` {id, name, ok, code, result}, `cart_updated` {cart},
    `awaiting_confirmation` {kind, ...}, `error` {message}, `done` {outcome, tool_calls,
    latency_ms, input_tokens, output_tokens}. If Genie is waiting for a yes, the next message
    on the same thread is the answer.
    """
    rt: GenieRuntime = request.app.state.genie
    if rt.llm is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Genie isn't configured: set LLM_API_KEY and LLM_MODEL",
        )
    if body.thread_id is not None:
        thread = await session.get(GenieThread, body.thread_id)
        if thread is None or thread.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "thread not found")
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

    async def events():
        yield {"event": "thread", "data": json.dumps({"thread_id": str(thread_id)})}
        async for ev in run_turn(
            rt,
            user_id=user_id,
            profile=profile,
            token=token,
            thread_id=thread_id,
            message=body.message,
        ):
            yield {"event": ev["type"], "data": json.dumps(ev, default=str)}

    return EventSourceResponse(events())
