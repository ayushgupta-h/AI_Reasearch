"""
OpenRouter LLM Provider
=======================
Lightweight, zero-extra-dependency OpenRouter client built on ``httpx`` and
``langchain_core.language_models.chat_models.BaseChatModel``.

Supports all chat workspaces (research follow-ups, projects, documents,
report comparisons) as well as LangChain LCEL pipelines in ``agent.py`` and
``orchestrator.py`` with minimal memory footprint.
"""

from __future__ import annotations

import os
from typing import Any, List, Mapping, Optional, Sequence

import httpx
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "openrouter/auto"

OPENROUTER_FALLBACK_MODELS: tuple[str, ...] = (
    "openrouter/auto",
    "meta-llama/llama-3.3-70b-instruct:free",
    "google/gemini-2.0-flash-exp:free",
    "mistralai/mistral-small-3.1-24b-instruct:free",
    "openai/gpt-4o-mini",
)


def _clean_secret(value: Optional[str]) -> str:
    if not value:
        return ""
    return str(value).strip().strip('"').strip("'").strip()


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                if text is not None:
                    parts.append(str(text))
                elif block.get("content") is not None:
                    parts.append(str(block.get("content")))
            elif block is not None:
                parts.append(str(block))
        return "\n".join(parts)
    if content is None:
        return ""
    return str(content)


def _message_to_openai(message: BaseMessage) -> dict[str, str]:
    if isinstance(message, SystemMessage):
        role = "system"
    elif isinstance(message, AIMessage):
        role = "assistant"
    elif isinstance(message, ToolMessage):
        role = "tool"
    elif isinstance(message, HumanMessage):
        role = "user"
    else:
        raw_type = getattr(message, "type", "user")
        role_map = {"system": "system", "ai": "assistant", "assistant": "assistant", "human": "user"}
        role = role_map.get(str(raw_type).lower(), "user")
    return {"role": role, "content": _extract_text(message.content)}


class OpenRouterChatModel(BaseChatModel):
    """LangChain-compatible OpenRouter chat model powered by ``httpx``."""

    model: str = DEFAULT_OPENROUTER_MODEL
    api_key: str = Field(default="", repr=False)
    base_url: str = DEFAULT_OPENROUTER_BASE_URL
    temperature: float = 0.3
    timeout: float = 35.0
    max_tokens: Optional[int] = None
    app_url: str = "https://frontend-ashy-omega-87.vercel.app"
    app_title: str = "Quest Research AI"

    @property
    def _llm_type(self) -> str:
        return "openrouter"

    @property
    def _identifying_params(self) -> Mapping[str, Any]:
        return {"model": self.model, "base_url": self.base_url, "temperature": self.temperature}

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        key = _clean_secret(self.api_key or os.getenv("OPENROUTER_API_KEY"))
        if not key:
            raise ValueError("OPENROUTER_API_KEY is not configured")

        endpoint = f"{self.base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model or DEFAULT_OPENROUTER_MODEL,
            "messages": [_message_to_openai(m) for m in messages],
            "temperature": self.temperature,
        }
        if stop:
            payload["stop"] = stop
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens

        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": self.app_url,
            "X-Title": self.app_title,
        }

        resp = httpx.post(endpoint, json=payload, headers=headers, timeout=self.timeout)
        if resp.status_code >= 400:
            raise RuntimeError(
                f"OpenRouter error {resp.status_code} ({self.model}): {resp.text[:300]}"
            )

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(
                f"OpenRouter returned no choices ({self.model}): {str(data)[:240]}"
            )
        msg = choices[0].get("message") or {}
        text = _extract_text(msg.get("content")).strip()
        if not text:
            raise RuntimeError(f"OpenRouter returned an empty response ({self.model})")

        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


def is_openrouter_available() -> bool:
    """Return True when ``OPENROUTER_API_KEY`` is set and non-empty."""
    return bool(_clean_secret(os.getenv("OPENROUTER_API_KEY")))


def get_openrouter_llm(
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    temperature: float = 0.0,
    timeout: float = 35.0,
    callbacks: Optional[Sequence[Any]] = None,
) -> OpenRouterChatModel:
    """Build an :class:`OpenRouterChatModel` instance from args or environment."""
    resolved_key = _clean_secret(api_key or os.getenv("OPENROUTER_API_KEY"))
    if not resolved_key:
        raise ValueError("OPENROUTER_API_KEY is not configured")

    resolved_model = (
        model or os.getenv("OPENROUTER_MODEL") or DEFAULT_OPENROUTER_MODEL
    ).strip() or DEFAULT_OPENROUTER_MODEL
    resolved_base_url = (
        base_url or os.getenv("OPENROUTER_BASE_URL") or DEFAULT_OPENROUTER_BASE_URL
    ).strip().rstrip("/")

    kwargs: dict[str, Any] = {
        "model": resolved_model,
        "api_key": resolved_key,
        "base_url": resolved_base_url,
        "temperature": temperature,
        "timeout": timeout,
    }
    if callbacks:
        kwargs["callbacks"] = list(callbacks)
    return OpenRouterChatModel(**kwargs)
