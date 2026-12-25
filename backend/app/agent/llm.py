"""The LLM seam. Graph nodes talk to GenieLLM, so tests can swap in a scripted fake."""

import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlparse

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from app.agent import prompts
from app.agent.state import Intent, ReplyDecision
from app.core.config import Settings

log = logging.getLogger(__name__)


@dataclass
class RunMetrics:
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: list[dict] = field(default_factory=list)
    outcome: str | None = None

    def add_usage(self, usage: dict | None) -> None:
        self.llm_calls += 1
        if usage:
            self.input_tokens += usage.get("input_tokens", 0)
            self.output_tokens += usage.get("output_tokens", 0)


class GenieLLM(Protocol):
    model_name: str

    async def understand(
        self, messages: Sequence[BaseMessage], context: str, metrics: RunMetrics
    ) -> Intent: ...

    async def classify_reply(self, question: str, reply: str, metrics: RunMetrics) -> str: ...

    def act(
        self, messages: Sequence[BaseMessage], tools: list[dict], metrics: RunMetrics
    ) -> AsyncIterator[AIMessageChunk]: ...


GEMINI_HOST = "generativelanguage.googleapis.com"


def build_chat_model(settings: Settings) -> BaseChatModel:
    """Gemini gets its native client: Gemini 3 models return a thought signature with each tool
    call that must be sent back on the next call, and the OpenAI-compatible client drops it.
    Any other endpoint (OpenRouter, Groq...) uses the OpenAI-compatible client."""
    if urlparse(settings.llm_base_url).hostname == GEMINI_HOST:
        return ChatGoogleGenerativeAI(
            model=settings.llm_model,
            google_api_key=settings.llm_api_key,
            temperature=0,
            max_retries=2,
            timeout=60,
        )
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        temperature=0,
        stream_usage=True,
        max_retries=2,
        timeout=60,
    )


class ChatModelLLM:
    """GenieLLM over a LangChain chat model (see build_chat_model)."""

    def __init__(self, settings: Settings, chat: BaseChatModel | None = None) -> None:
        self.model_name = settings.llm_model
        self.chat = chat or build_chat_model(settings)

    async def understand(self, messages, context, metrics) -> Intent:
        llm = self.chat.with_structured_output(Intent, method="function_calling", include_raw=True)
        out = await llm.ainvoke([SystemMessage(prompts.UNDERSTAND + "\n\n" + context), *messages])
        metrics.add_usage(getattr(out["raw"], "usage_metadata", None))
        if out["parsed"] is None:
            # Falls back to "other" (the fallback reply); log why, so it isn't silent.
            log.warning("understand output did not parse: %s", str(out.get("parsing_error"))[:500])
        return out["parsed"] or Intent(intent="other", has_food_signal=False, refers_to_cart=False)

    async def classify_reply(self, question, reply, metrics) -> str:
        llm = self.chat.with_structured_output(
            ReplyDecision, method="function_calling", include_raw=True
        )
        out = await llm.ainvoke(
            [
                SystemMessage(prompts.CLASSIFY),
                ("user", f"Genie asked: {question}\nUser replied: {reply}"),
            ]
        )
        metrics.add_usage(getattr(out["raw"], "usage_metadata", None))
        return out["parsed"].decision if out["parsed"] else "change"

    async def act(self, messages, tools, metrics) -> AsyncIterator[AIMessageChunk]:
        usage = None
        async for chunk in self.chat.bind_tools(tools).astream(list(messages)):
            usage = chunk.usage_metadata or usage
            yield chunk
        metrics.add_usage(usage)
