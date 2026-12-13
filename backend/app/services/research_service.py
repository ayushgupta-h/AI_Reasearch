"""
app/services/research_service.py
================================
Research execution and SSE streaming.

This module owns everything that used to live inside ``server.py``'s request
handlers and background thread:

* provider fallback chain and provider-error classification,
* running the LangGraph pipeline off the event loop,
* translating pipeline stdout into ``progress`` / ``agent_start`` events,
* persisting the finished session,
* client-disconnect cancellation and stream error events.

Public contract is unchanged: event names, payload keys and keepalive comments
are identical to the original implementation.
"""

from __future__ import annotations

import asyncio
import ctypes
import gc
import os
import queue
import threading
import time
import traceback
from typing import Any, AsyncGenerator, Dict, List, Optional

from app.config import PROVIDER_ORDER, Settings
from app.errors import (
    AppError,
    ConfigurationError,
    LLMProviderError,
    OrchestrationError,
)
from app.infrastructure.ports import ResearchExecutionRequest, ResearchExecutor
from app.infrastructure.research_executor import LocalResearchExecutor
from app.observability import (
    get_logger,
    log_context,
    new_research_id,
    redact,
)
from app.schemas.requests import ResearchRunRequest
from app.services.agent_history_service import AgentHistoryService
from app.services.report_management_service import ReportManagementService
from app.services.session_service import SessionService
from app.utils.sse import QueueStreamWriter, build_event, detect_agent
from app.utils.stdout_proxy import capture_stdout

logger = get_logger("app.research")

# Client-safe text for domain failures raised deeper in the pipeline.
_RESEARCH_ERROR_MESSAGES = {
    "research_execution_failed": "The research run could not be completed.",
    "agent_execution_failed": "A research agent failed to complete its stage.",
    "search_provider_unavailable": "Search providers are temporarily unavailable.",
    "vector_store_failed": "The knowledge base is temporarily unavailable.",
    "citation_validation_failed": "Citations could not be validated.",
    "report_generation_failed": "The research report could not be generated.",
}

_PROVIDER_ERROR_MARKERS = (
    "429", "resource_exhausted", "quota", "rate limit", "rate_limit",
    "401", "403", "unauthorized", "api key", "api_key", "billing",
    "insufficient", "exceeded your current",
    # Network-level failures: a transient socket/proxy blip on one call
    # should let the next provider in the chain try, not kill the run.
    "winerror", "socket", "unreachable", "connection", "timed out",
    "timeout", "network", "ssl", "getaddrinfo failed", "name or service",
    "502", "503", "504", "overloaded", "temporarily unavailable",
    "max retries exceeded",
    "bad request", "invalid_request_error", "model_not_supported",
    "forbidden", "not allowed", "permissiondenied", "not iterable", "nonetype",
)


def is_provider_error(exc: BaseException) -> bool:
    """True when another provider could plausibly survive this failure."""
    text = str(exc).lower()
    return any(marker in text for marker in _PROVIDER_ERROR_MARKERS)


def brief_error(exc: BaseException, limit: int = 160) -> str:
    text = " ".join(redact(exc).split())
    return (text[:limit] + "…") if len(text) > limit else text


_PIPELINE_SEMAPHORE_LOCK = threading.Lock()
_PIPELINE_SEMAPHORES: Dict[int, threading.Semaphore] = {}


def _get_pipeline_semaphore(settings: Settings) -> threading.Semaphore:
    """Bound concurrent pipeline runs per worker (1 in 512 MB production by default)."""
    raw_limit = os.getenv("MAX_CONCURRENT_RESEARCH_RUNS", "").strip()
    if raw_limit:
        try:
            limit = max(1, int(raw_limit))
        except ValueError:
            limit = 1
    elif str(getattr(settings, "app_env", "") or "").strip().lower() == "production":
        limit = 1
    else:
        limit = 4
    with _PIPELINE_SEMAPHORE_LOCK:
        sem = _PIPELINE_SEMAPHORES.get(limit)
        if sem is None:
            sem = threading.Semaphore(limit)
            _PIPELINE_SEMAPHORES[limit] = sem
        return sem


def _reclaim_memory() -> None:
    """Trigger GC and return freed Linux glibc heap pages to the OS between runs."""
    try:
        gc.collect()
        if os.name == "posix":
            libc = ctypes.CDLL("libc.so.6")
            if hasattr(libc, "malloc_trim"):
                libc.malloc_trim(0)
    except Exception:
        pass


class ResearchService:
    def __init__(
        self,
        settings: Settings,
        sessions: SessionService,
        executor: Optional[ResearchExecutor] = None,
        history: Optional[AgentHistoryService] = None,
        reports: Optional[ReportManagementService] = None,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._executor: ResearchExecutor = executor or LocalResearchExecutor()
        self._history = history
        self._reports = reports

    # ── Provider chain ────────────────────────────────────────────────────

    def provider_chain(self, requested: str) -> List[str]:
        """Requested provider first, then every other configured provider."""
        first = (requested or self._settings.default_provider).strip().lower()
        if first == "hf":
            first = "huggingface"
        chain: List[str] = [first]
        for provider in (*self._settings.configured_providers(), *PROVIDER_ORDER):
            if provider not in chain:
                chain.append(provider)
        return chain

    # ── Blocking pipeline (runs in a worker thread) ───────────────────────

    def run_blocking(
        self,
        *,
        request: ResearchRunRequest,
        user_id: Optional[str],
        event_queue: "queue.Queue",
        research_id: str,
        cancel_event: threading.Event,
    ) -> None:
        """Execute the pipeline, pushing events onto *event_queue*.

        Always terminates the stream by pushing the ``None`` sentinel.
        """
        started = time.perf_counter()
        try:
            with log_context(research_id=research_id):
                self._execute(
                    request=request,
                    user_id=user_id,
                    event_queue=event_queue,
                    research_id=research_id,
                    cancel_event=cancel_event,
                    started=started,
                )
        except Exception as exc:  # defensive: _execute handles its own errors
            logger.exception("research.failed", extra={"error_code": "research_execution_failed"})
            self._mark_failed(research_id, user_id, exc)
            event_queue.put(("error", self._error_payload(exc, research_id)))
        finally:
            event_queue.put(None)
            _reclaim_memory()

    def _execute(
        self,
        *,
        request: ResearchRunRequest,
        user_id: Optional[str],
        event_queue: "queue.Queue",
        research_id: str,
        cancel_event: threading.Event,
        started: float,
    ) -> None:
        writer = QueueStreamWriter(event_queue, passthrough=None)
        final_state: Optional[Dict[str, Any]] = None
        used_provider = request.provider
        failures: List[str] = []
        chain = self.provider_chain(request.provider)

        sem = _get_pipeline_semaphore(self._settings)
        acquired = False
        notified_queued = False
        try:
            while not cancel_event.is_set():
                if sem.acquire(timeout=1.0):
                    acquired = True
                    break
                if not notified_queued:
                    notified_queued = True
                    event_queue.put((
                        "progress",
                        "Queued behind an active research run — starting shortly...",
                    ))

            if not acquired or cancel_event.is_set():
                logger.info("research.cancelled_while_queued", extra={"agent": "pipeline"})
                return

            with capture_stdout(writer):
                for attempt, provider in enumerate(chain):
                    if cancel_event.is_set():
                        logger.info("research.cancelled_before_attempt", extra={"agent": provider})
                        return
                    try:
                        if attempt:
                            event_queue.put((
                                "agent_start",
                                f"Provider '{chain[attempt - 1]}' is unavailable "
                                f"(quota / rate limit) — retrying with '{provider}'...",
                            ))
                        else:
                            event_queue.put((
                                "agent_start",
                                f"Strategist: Initialising Multi-Agent Orchestrator ({provider})...",
                            ))

                        event_queue.put((
                            "agent_start",
                            f"Strategist: Launching research pipeline for: {request.topic}",
                        ))
                        candidate = dict(
                            self._executor.execute(
                                ResearchExecutionRequest(
                                    topic=request.topic,
                                    provider=provider,
                                    max_revisions=request.max_revisions,
                                    approval_threshold=request.approval_threshold,
                                    output_dir=str(request.output_dir),
                                    research_id=research_id,
                                    require_plan_approval=bool(
                                        getattr(request, "require_plan_approval", False)
                                    ),
                                    research_mode=str(
                                        getattr(request, "research_mode", "simple") or "simple"
                                    ),
                                ),
                                user_id=user_id,
                            )
                        )

                        status = str(candidate.get("status", "") or "")
                        if (
                            status in ("refined", "critic_completed", "written")
                            and (candidate.get("final_report") or candidate.get("report"))
                        ):
                            candidate["final_report"] = (
                                candidate.get("final_report") or candidate.get("report") or ""
                            )
                            candidate["status"] = "completed"
                            status = "completed"

                        if status in (
                            "completed",
                            "cancelled",
                            "awaiting_plan_approval",
                            "awaiting_human_approval",
                            "changes_requested",
                            "rejected",
                        ):
                            final_state = candidate
                            used_provider = provider
                            break

                        failures.append(f"{provider}: pipeline ended with status '{status}'")
                    except Exception as exc:
                        failures.append(f"{provider}: {brief_error(exc)}")
                        logger.exception(
                            "research.provider_failed",
                            extra={"agent": provider, "error_code": "llm_provider_failed"},
                        )
                        if attempt < len(chain) - 1:
                            continue
                        break
        finally:
            if acquired:
                sem.release()

        if final_state is None:
            raise LLMProviderError(
                "All LLM providers failed — " + " | ".join(failures)
            )

        if not cancel_event.is_set():
            final_state["session_id"] = research_id
            final_state["topic"] = request.topic
            final_state["project_id"] = getattr(request, "project_id", None)
            self._persist(
                final_state=final_state,
                user_id=user_id,
                used_provider=used_provider,
                started=started,
                event_queue=event_queue,
            )
            self._register_report(final_state, user_id, research_id, request.topic)

        duration = round(time.perf_counter() - started, 1)
        critic_score = final_state.get("critic_score")
        revision_count = final_state.get("revision_count", 0)
        from app.telemetry import get_metrics

        get_metrics().record_research_outcome(
            duration_seconds=duration,
            sources_count=len(final_state.get("search_results_raw", [])),
            claims_count=len(final_state.get("claims", [])),
            critic_score=critic_score if isinstance(critic_score, int) else None,
            revision_count=revision_count if isinstance(revision_count, int) else 0,
        )
        logger.info(
            "research.completed",
            extra={
                "duration_ms": round(duration * 1000, 1),
                "provider": used_provider,
                "status": final_state.get("status", "completed"),
                "critic_score": critic_score,
            },
        )

        report_content = final_state.get("final_report") or final_state.get("report") or final_state.get("report_content", "")
        sources_analyzed = final_state.get("search_results_raw") or final_state.get("sources", [])
        claims_list = final_state.get("claims") or final_state.get("claim_verification_results", [])

        event_queue.put((
            "complete",
            {
                "status": final_state.get("status", "completed"),
                "provider": used_provider,
                "critic_score": final_state.get("critic_score"),
                "revision_count": final_state.get("revision_count", 0),
                "saved_report_path": final_state.get("saved_report_path", ""),
                "sources_analyzed": len(sources_analyzed),
                "logs": final_state.get("logs", []),
                "research_id": research_id,
                "report": report_content,
                "final_report": report_content,
                "sources": sources_analyzed,
                "claims": claims_list,
            },
        ))
        self._mark_completed(
            research_id, user_id, final_state.get("status", "completed")
        )

        if not cancel_event.is_set() and user_id:
            self._schedule_memory_ingestion(
                final_state=final_state,
                user_id=user_id,
                research_id=research_id,
                project_id=getattr(request, "project_id", None),
            )

    def _schedule_memory_ingestion(
        self,
        *,
        final_state: Dict[str, Any],
        user_id: str,
        research_id: str,
        project_id: Optional[str],
    ) -> None:
        """Ingest verified findings into persistent knowledge memory without blocking SSE delivery."""
        state_snapshot = dict(final_state)

        def _ingest() -> None:
            try:
                from app.services.research_memory_service import ResearchMemoryService

                mem_svc = ResearchMemoryService()

                summary = state_snapshot.get("executive_summary") or state_snapshot.get("summary")
                if summary and len(str(summary).strip()) > 40:
                    mem_svc.store_memory(
                        user_id=user_id,
                        content=str(summary).strip(),
                        content_type="summary",
                        verification_status="verified",
                        project_id=project_id,
                        session_id=research_id,
                        source_id=f"session:{research_id}",
                    )

                claims = state_snapshot.get("claims") or state_snapshot.get("claim_verification_results") or []
                for c in claims[:10]:
                    txt = (
                        (c.get("text") or c.get("claim_text") or c.get("conclusion") or "")
                        if isinstance(c, dict)
                        else str(c)
                    )
                    if txt and len(txt) > 20:
                        v_status = (
                            c.get("status") or c.get("verification_status") or "verified"
                            if isinstance(c, dict)
                            else "verified"
                        )
                        conf = c.get("confidence") if isinstance(c, dict) else None
                        mem_svc.store_memory(
                            user_id=user_id,
                            content=txt,
                            content_type="claim",
                            verification_status=str(v_status),
                            confidence=float(conf) if conf is not None else None,
                            project_id=project_id,
                            session_id=research_id,
                            source_id=f"session:{research_id}",
                        )

                evidence_map = state_snapshot.get("evidence_map") or {}
                if isinstance(evidence_map, dict):
                    for _claim_id, items in list(evidence_map.items())[:6]:
                        if isinstance(items, list):
                            for ev in items[:2]:
                                if isinstance(ev, dict) and ev.get("snippet"):
                                    snip = str(ev["snippet"]).strip()
                                    if len(snip) > 30:
                                        mem_svc.store_memory(
                                            user_id=user_id,
                                            content=snip,
                                            content_type="evidence",
                                            verification_status="verified",
                                            source_id=ev.get("url") or ev.get("source_id") or f"session:{research_id}",
                                            project_id=project_id,
                                            session_id=research_id,
                                        )
            except Exception as exc:
                logger.warning(f"Research memory ingestion deferred: {exc}")

        threading.Thread(
            target=_ingest,
            daemon=True,
            name=f"memory-{research_id[:8]}",
        ).start()

    def _persist(
        self,
        *,
        final_state: Dict[str, Any],
        user_id: Optional[str],
        used_provider: str,
        started: float,
        event_queue: "queue.Queue",
    ) -> None:
        try:
            self._sessions.save_session(
                final_state,
                duration_seconds=time.perf_counter() - started,
                notes=f"provider={used_provider}",
                user_id=user_id,
            )
        except Exception as exc:
            # Persistence failures must not destroy a finished research run.
            logger.warning("research.session_persist_failed", extra={"error_code": "database_unavailable"})
            event_queue.put(("progress", f"Session persistence skipped: {brief_error(exc)}"))

    # ── SSE streaming ─────────────────────────────────────────────────────

    async def stream(
        self, request: ResearchRunRequest, user_id: Optional[str]
    ) -> AsyncGenerator[str, None]:
        """Stream pipeline progress for one HTTP request."""
        event_queue: "queue.Queue" = queue.Queue()
        loop = asyncio.get_running_loop()
        research_id = (request.research_id if getattr(request, "research_id", None) else None) or new_research_id()
        cancel_event = threading.Event()

        logger.info(
            "research.started",
            extra={"provider": request.provider, "agent": "pipeline"},
        )

        worker = threading.Thread(
            target=self.run_blocking,
            kwargs={
                "request": request,
                "user_id": user_id,
                "event_queue": event_queue,
                "research_id": research_id,
                "cancel_event": cancel_event,
            },
            daemon=True,
            name=f"research-{research_id[:8]}",
        )
        worker.start()

        previous_agent: Optional[str] = None
        try:
            # Inside the try so a disconnect before the first frame still
            # cancels the worker thread instead of leaving it running.
            yield build_event(
                "progress",
                "Research pipeline initialising...",
                agent="Strategist",
                data={
                    "stage": "strategist",
                    "agent": "Strategist",
                    "status": "active",
                    "topic": request.topic,
                    "research_id": research_id,
                    "detail": "Formulating research strategy & plan...",
                },
            )

            last_keepalive = time.monotonic()
            terminal_emitted = False
            while True:
                try:
                    item = await loop.run_in_executor(
                        None, lambda: event_queue.get(timeout=0.25)
                    )
                except queue.Empty:
                    now = time.monotonic()
                    # Keep proxies from dropping an idle connection (emit every 10s)
                    if now - last_keepalive >= 10.0:
                        last_keepalive = now
                        yield ": keepalive\n\n"
                    continue

                last_keepalive = time.monotonic()

                if item is None:
                    if not terminal_emitted:
                        yield build_event(
                            "error",
                            "The research pipeline ended unexpectedly before delivering a report.",
                            data={"error_code": "stream_incomplete", "research_id": research_id},
                        )
                    break

                event_type, payload = item

                if event_type == "complete":
                    terminal_emitted = True
                    yield build_event(
                        "complete",
                        "Research report successfully generated.",
                        data=payload,
                    )
                    break

                if event_type == "error":
                    terminal_emitted = True
                    if isinstance(payload, dict):
                        yield build_event(
                            "error",
                            payload.get("message", "Unknown error"),
                            data=payload,
                        )
                    else:
                        yield build_event("error", str(payload))
                    break

                if event_type == "agent_start":
                    agent = detect_agent(str(payload))
                    if agent and agent != previous_agent:
                        previous_agent = agent
                        yield build_event("agent_start", f"Agent active: {agent}", agent=agent)
                    yield build_event("progress", str(payload), agent=agent)
                    continue

                line = str(payload)
                agent = detect_agent(line)
                if agent and agent != previous_agent:
                    previous_agent = agent
                    yield build_event("agent_start", f"Agent active: {agent}", agent=agent)
                yield build_event("progress", line, agent=agent or previous_agent)

        except (GeneratorExit, asyncio.CancelledError):
            cancel_event.set()
            self._mark_cancelled(research_id, user_id)
            logger.warning("research.stream_cancelled", extra={"agent": "pipeline"})
            raise
        except Exception:
            cancel_event.set()
            logger.exception("research.stream_failed", extra={"error_code": "stream_error"})
            yield build_event(
                "error",
                "The progress stream was interrupted.",
                data={"error_code": "stream_error", "research_id": research_id},
            )
        finally:
            cancel_event.set()

    # ── Execution history ────────────────────────────────────────────────

    def _mark_completed(
        self, research_id: str, user_id: Optional[str], status: str
    ) -> None:
        if self._history is None:
            return
        try:
            if status in (
                "awaiting_plan_approval",
                "awaiting_human_approval",
                "changes_requested",
                "rejected",
            ):
                self._history.pause_run(
                    research_id, user_id, status=status
                )
            else:
                self._history.complete_run(
                    research_id,
                    user_id,
                    status="completed" if status == "completed" else "cancelled",
                )
        except Exception:  # telemetry must never affect the response
            logger.exception("research.history_complete_failed")

    def _mark_failed(
        self, research_id: str, user_id: Optional[str], exc: BaseException
    ) -> None:
        if self._history is None:
            return
        try:
            self._history.fail_run(research_id, user_id, exc)
        except Exception:  # telemetry must never affect the response
            logger.exception("research.history_failure_failed")

    def _mark_cancelled(self, research_id: str, user_id: Optional[str]) -> None:
        if self._history is None:
            return
        try:
            self._history.cancel_run(research_id, user_id)
        except Exception:
            logger.exception("research.history_cancel_failed")

    # ── Reports ──────────────────────────────────────────────────────────

    def _register_report(
        self,
        final_state: Dict[str, Any],
        user_id: Optional[str],
        research_id: str,
        topic: str,
    ) -> None:
        if self._reports is None or not user_id:
            return
        content = final_state.get("final_report") or final_state.get("report") or ""
        if not str(content).strip():
            return
        try:
            self._reports.register_from_run(
                owner_id=user_id,
                research_id=research_id,
                title=topic,
                content_markdown=str(content),
                critic_score=final_state.get("critic_score"),
                citations_verified=final_state.get("citations_verified"),
                citations_total=final_state.get("citations_total"),
            )
        except Exception:  # report metadata must never break a completed run
            logger.exception("research.report_register_failed")

    # ── Error shaping ─────────────────────────────────────────────────────

    @staticmethod
    def _error_payload(exc: BaseException, research_id: str) -> Dict[str, Any]:
        """Client-safe error payload; tracebacks stay in the server log."""
        if isinstance(exc, LLMProviderError):
            return {
                "message": brief_error(exc, limit=500),
                "error_code": "llm_provider_unavailable",
                "research_id": research_id,
            }
        if isinstance(exc, ConfigurationError):
            return {
                "message": "The research engine is not configured correctly.",
                "error_code": "configuration_error",
                "research_id": research_id,
            }
        if isinstance(exc, OrchestrationError):
            return {
                "message": "The research pipeline could not be initialised.",
                "error_code": "orchestration_failed",
                "research_id": research_id,
            }
        if isinstance(exc, AppError) and exc.code in _RESEARCH_ERROR_MESSAGES:
            return {
                "message": _RESEARCH_ERROR_MESSAGES[exc.code],
                "error_code": exc.code,
                "research_id": research_id,
            }
        logger.debug("research.error_traceback %s", traceback.format_exc())
        return {
            "message": "The research pipeline failed to complete.",
            "error_code": "research_execution_failed",
            "research_id": research_id,
        }
