"""A scripted stand-in for the LLM, so graph tests are deterministic and need no API key."""

import json
from collections import deque

from langchain_core.messages import AIMessageChunk, HumanMessage

from app.agent.state import Intent

YES = {"yes", "y", "yep", "sure", "go ahead", "haan", "place it"}
NO = {"no", "nope", "don't", "stop"}


class FakeLLM:
    model_name = "fake-llm"

    def __init__(self) -> None:
        self.intents: dict[str, Intent] = {}
        self.steps: deque = deque()
        self.tools_offered: list[list[str]] = []
        self.act_calls: list[list] = []  # the messages each act() call received

    def on(self, text: str, intent: str, **fields) -> None:
        """What understand() returns for this user message."""
        self.intents[text] = Intent(
            intent=intent,
            has_food_signal=fields.pop("has_food_signal", False),
            refers_to_cart=fields.pop("refers_to_cart", False),
            **fields,
        )

    def script(self, *steps) -> None:
        """Each act() call consumes one step: a list of (tool, args) calls, or a final text."""
        self.steps.extend(steps)

    async def understand(self, messages, context, metrics) -> Intent:
        metrics.add_usage({"input_tokens": 100, "output_tokens": 20})
        last = [m for m in messages if isinstance(m, HumanMessage)][-1].content
        return self.intents.get(
            last, Intent(intent="other", has_food_signal=False, refers_to_cart=False)
        )

    async def classify_reply(self, question, reply, metrics) -> str:
        metrics.add_usage({"input_tokens": 30, "output_tokens": 5})
        r = reply.strip().lower()
        return "yes" if r in YES else "no" if r in NO else "change"

    async def act(self, messages, tools, metrics):
        self.tools_offered.append([t["function"]["name"] for t in tools])
        self.act_calls.append(list(messages))
        step = self.steps.popleft() if self.steps else "Done."
        metrics.add_usage({"input_tokens": 300, "output_tokens": 40})
        if isinstance(step, str):
            for word in step.split(" "):
                yield AIMessageChunk(content=word + " ")
            return
        yield AIMessageChunk(
            content="",
            tool_call_chunks=[
                {"name": name, "args": json.dumps(args), "id": f"call_{i}", "index": i}
                for i, (name, args) in enumerate(step)
            ],
        )
