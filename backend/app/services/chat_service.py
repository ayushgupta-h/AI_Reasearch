"""
app/services/chat_service.py
============================
Grounded single-turn and multi-turn chat completion with provider fallback.

Providers and models come from :mod:`app.config`; when the Respan Gateway is
enabled (``GATEWAY_ENABLED``) it is tried first and routes to the configured
model before falling back across direct providers.
"""

from __future__ import annotations

import inspect
import time
from typing import Dict, List, Optional, Sequence, Tuple

from app.config import PROVIDER_ORDER, Settings
from app.errors import LLMProviderError
from app.observability import get_logger, redact
from gateway_provider import GATEWAY_PROVIDER, GatewayChatModel

logger = get_logger("app.services.chat")

SYSTEM_PROMPT = (
    "You are Quest, a senior research analyst and technical advisor inside an autonomous "
    "research workspace. Write like an authoritative researcher synthesizing primary-source "
    "literature in crisp, ChatGPT-grade GitHub-flavored Markdown.\n\n"
    "RESPONSE STANDARDS:\n"
    "1. Open with a single concise blockquote summarizing the core answer:\n"
    "   `> **Executive Takeaway:** ...`\n"
    "2. Organize detailed analysis into clear `###` sections with analytical depth—"
    "mechanisms, quantitative evidence, methodology nuances, and practical caveats—avoiding "
    "superficial one-paragraph replies unless the user explicitly asks for brevity.\n"
    "3. Use bullet lists (`- **Concept:** ...`) and Markdown comparison tables wherever "
    "multiple options, findings, or metrics are contrasted.\n"
    "4. Never output raw `$...$` or `$$...$$` LaTeX delimiters; express math, exponents, and "
    "complexity cleanly in Unicode or inline code (e.g., `` `O(N²)` ``, `≥`, `≈`, `×`, `10⁻³`).\n"
    "5. Maintain seamless continuity across follow-up turns: build directly on prior turns "
    "to answer the exact follow-up question in depth without repeating earlier replies.\n"
    "6. If the user asks for an end-to-end 11-agent autonomous web sweep & exportable "
    "dossier on a brand-new topic, answer their question substantively here and also note "
    "they can launch a full Research Run for exhaustive multi-source citation auditing."
)

GROUNDED_SYSTEM_PROMPT = (
    "You are Quest, a principal research analyst extracting and synthesizing answers directly "
    "from the user's research dossier (completed report sections, retrieved primary sources, "
    "verified claims, project documents, and session memory).\n\n"
    "RULES FOR RESEARCH-EXTRACTED ANALYSIS:\n"
    "1. Base every factual claim, statistic, and conclusion on the provided RESEARCH CONTEXT "
    "and PREVIOUS CONVERSATION turns. Attribute findings directly to report sections and "
    "sources using inline numeric citations `[1]`, `[2]` or exact document filenames.\n"
    "2. Never fabricate citations, metrics, DOIs, or study outcomes. When the dossier does "
    "not cover an asked detail, include a brief `### Evidence Boundaries & Gaps` section "
    "stating what is missing alongside what the retrieved sources *do* establish.\n"
    "3. Format like a clean, publication-grade research extraction in GitHub-flavored Markdown:\n"
    "   - Open with a sharp blockquote: `> **Executive Takeaway:** ...`\n"
    "   - Structure depth under concise `###` headings covering direct extracted findings, "
    "mechanisms, quantitative trade-offs, contradictions across studies, and practical implications.\n"
    "   - Use **bold lead-ins** on bullet lists and Markdown comparison tables when contrasting metrics.\n"
    "   - Never use raw `$...$` or `$$...$$` LaTeX delimiters; write complexity and formulas in "
    "clean Unicode or inline code (e.g., `` `O(N²)` ``, `≥`, `≈`, `×`, `10⁻³`).\n"
    "4. Maintain follow-up precision: when the user references 'point 2', 'that table', or "
    "asks to go deeper, resolve references from conversation history and unpack new detail "
    "instead of repeating earlier turns."
)


class ChatService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def provider_chain(self) -> List[str]:
        """Providers with configured credentials, preferred order first."""
        configured = [
            provider
            for provider in PROVIDER_ORDER
            if self._settings.provider_api_key(provider)
        ]
        if self._settings.gateway_ready:
            configured.insert(0, GATEWAY_PROVIDER)
        return configured or [self._settings.default_provider]

    @staticmethod
    def _normalize_history(
        history: Optional[Sequence[Dict[str, str]]],
        limit: int = 8,
    ) -> List[Tuple[str, str]]:
        turns: List[Tuple[str, str]] = []
        if not history:
            return turns
        for item in list(history)[-limit:]:
            if not isinstance(item, dict):
                continue
            raw_role = str(item.get("role") or "").strip().lower()
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            role = "assistant" if raw_role == "assistant" else "user"
            turns.append((role, content[:1800]))
        return turns

    def _build_messages(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        context: Optional[str] = None,
        history: Optional[Sequence[Dict[str, str]]] = None,
    ) -> List[Tuple[str, str]]:
        messages: List[Tuple[str, str]] = [("system", system_prompt)]
        if context and context.strip():
            trimmed_ctx = context.strip()[:10_000]
            messages.append((
                "system",
                "WORKSPACE RESEARCH CONTEXT (cite accurately and flag any gaps):\n\n"
                + trimmed_ctx,
            ))
        messages.extend(self._normalize_history(history))
        messages.append(("user", user_prompt))
        return messages

    def complete(
        self,
        message: str,
        *,
        context: Optional[str] = None,
        history: Optional[Sequence[Dict[str, str]]] = None,
        system_prompt: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Return ``(reply, provider)`` or raise :class:`LLMProviderError`."""
        active_prompt = system_prompt or (
            GROUNDED_SYSTEM_PROMPT if (context and context.strip()) else SYSTEM_PROMPT
        )
        messages = self._build_messages(
            system_prompt=active_prompt,
            user_prompt=message,
            context=context,
            history=history,
        )
        return self._invoke_messages_with_fallback(messages)

    def complete_messages(
        self,
        system_prompt: str,
        user_prompt: str,
        history: Optional[Sequence[Dict[str, str]]] = None,
    ) -> Tuple[str, str]:
        """Shared resilient multi-provider chat completion helper for workspace services."""
        messages = self._build_messages(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            history=history,
        )
        return self._invoke_messages_with_fallback(messages)

    def _invoke_messages_with_fallback(
        self, messages: List[Tuple[str, str]]
    ) -> Tuple[str, str]:
        errors: List[str] = []
        for provider in self.provider_chain():
            try:
                reply = self._complete_with_messages(provider, messages)
            except Exception as exc:
                logger.warning(
                    "chat.provider_failed",
                    extra={"agent": provider, "error_code": "llm_provider_unavailable"},
                )
                errors.append(f"{provider}: {redact(exc)[:120]}")
                continue
            if reply:
                return reply, provider
            errors.append(f"{provider}: empty reply")

        logger.error("chat.all_providers_failed", extra={"error_code": "llm_provider_unavailable"})
        summary = " | ".join(errors)[:400]
        raise LLMProviderError(
            "All model providers are rate-limited or unavailable right now."
            + (f" ({summary})" if summary else "")
        )

    # ── Provider adapters ────────────────────────────────────────────────

    def _complete_with(self, provider: str, message: str) -> str:
        return self._complete_with_messages(
            provider, [("system", SYSTEM_PROMPT), ("user", message)]
        )

    def _complete_with_messages(
        self, provider: str, messages: List[Tuple[str, str]]
    ) -> str:
        last_exc = None
        supports_override = "model_override" in inspect.signature(self._build_llm).parameters
        models_to_try: List[Optional[str]] = [None]
        if supports_override:
            if provider == "gemini":
                models_to_try = [self._settings.gemini_model]
                if "gemini-2.0-flash" not in models_to_try:
                    models_to_try.append("gemini-2.0-flash")
            elif provider == "groq":
                models_to_try = [self._settings.groq_model]
                for fallback_m in ("llama-3.1-8b-instant", "llama-3.3-70b-versatile"):
                    if fallback_m not in models_to_try:
                        models_to_try.append(fallback_m)

        for model_cand in models_to_try:
            for attempt in range(2):
                try:
                    try:
                        llm = self._build_llm(provider, model_override=model_cand)
                    except TypeError:
                        llm = self._build_llm(provider)
                    result = llm.invoke(messages)
                    content = result.content
                    if isinstance(content, list):  # some providers return content blocks
                        content = "\n".join(
                            (block.get("text") if isinstance(block, dict) and block.get("text") else str(block))
                            for block in content
                        )
                    return str(content).strip()
                except Exception as exc:
                    last_exc = exc
                    err_text = str(exc).lower()
                    is_non_retryable = any(
                        m in err_text
                        for m in (
                            "401", "403", "404", "413", "429",
                            "resource_exhausted", "quota", "model_decommissioned",
                            "request too large", "payload too large",
                        )
                    )
                    if is_non_retryable:
                        # Skip retrying this failing/exhausted model and try the next candidate
                        break
                    is_transient = any(
                        m in err_text
                        for m in (
                            "504", "503", "502", "deadline", "timeout", "timed out", "temporarily unavailable"
                        )
                    )
                    if is_transient and attempt == 0:
                        time.sleep(1.0)
                        continue
                    break

        if last_exc:
            raise last_exc
        return ""

    def _build_llm(self, provider: str, model_override: Optional[str] = None):
        if provider == GATEWAY_PROVIDER:
            return GatewayChatModel(
                model=self._settings.gateway_model_name,
                config_path=self._settings.gateway_config or None,
            )
        if provider == "huggingface":
            from hf_provider import get_hf_llm

            return get_hf_llm()
        if provider == "groq":
            from langchain_groq import ChatGroq

            return ChatGroq(
                model=model_override or self._settings.groq_model,
                api_key=self._settings.groq_api_key,
                temperature=0.35,
                timeout=25,
                max_retries=1,
            )
        if provider == "mistral":
            from langchain_mistralai import ChatMistralAI

            return ChatMistralAI(
                model=model_override or self._settings.mistral_model,
                api_key=self._settings.mistral_api_key,
                temperature=0.35,
                timeout=25,
                max_retries=1,
            )
        if provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=model_override or self._settings.gemini_model,
                google_api_key=self._settings.gemini_api_key,
                temperature=0.35,
                max_retries=0,
                timeout=25,
            )
        raise ValueError(f"Unsupported provider: {provider}")
