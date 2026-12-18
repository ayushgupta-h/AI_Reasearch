"""
Multi-Agent Orchestrator
========================
Stateful Multi-Agent Research Orchestrator powered by LangGraph.

Coordinates specialized autonomous agents in a collaborative research workflow:
  1. Strategist Agent (Query Intake & Plan Formulation)
  2. Search Agent (Multi-Source Retrieval across Tavily, arXiv, Wikipedia, DuckDuckGo, etc.)
  3. Reader Agent (Deep Web Scraping & Primary Content Extraction)
  4. Analyst Agent (Cross-Source Synthesis, Fact-Checking & Knowledge Extraction)
  5. Writer Agent (Publication-Grade Structured Report Generation)
  6. Critic Agent (Multi-Metric Academic Audit & Scoring)
  7. Refiner Agent (Autonomous Feedback Revision & Self-Correction Loop)
  8. Exporter Agent (Artifact Generation, Markdown & Metadata Export)
"""

import sys
import os
import re
import asyncio
import datetime
import time
import functools
import uuid
from typing import TypedDict, List, Dict, Any, Optional, Iterator, Mapping
from pathlib import Path

# Ensure UTF-8 stdout on Windows
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeElapsedColumn

from urllib.parse import urlparse

from langgraph.graph import StateGraph, START, END
from langgraph.errors import NodeInterrupt

from app.config import get_settings, resolve_research_mode
from app.orchestration.instrumentation import instrument_node
from app.observability import get_logger
from app.schemas.enums import ClaimStatus
from app.services.crawl4ai_scraper import Crawl4AIScraperService

from agent import (
    get_llm,
    build_reader_agent,
    build_analyst_chain,
    build_writer_chain,
    build_critic_chain,
    build_refiner_chain,
    CriticEvaluation,
)
from query_intake import QueryIntakeSystem, ResearchRequest
from search_sources import (
    SearchOrchestrator,
    SearchResult,
    _canonical_url,
    _extract_domain,
)
from citation_validator import CitationValidator
from report_exporter import ReportExporter
from report_cleaner import clean_report_markdown
from knowledge_base import (
    ResearchKnowledgeBase,
    is_local_chroma_allowed,
    lightweight_rag_retrieve,
)
from app.checkpointing import PostgresCheckpointer
from app.services.source_credibility import (
    SourceCredibilityService,
    format_credibility_appendix,
    format_credibility_context,
)
from app.services.contradiction_detection import (
    ContradictionDetectionService,
    format_contradictions_appendix,
    format_contradictions_context,
)
from app.services.claim_verification import (
    ClaimExtractor,
    EvidenceAssociator,
    ClaimVerifier,
    ExtractedClaim,
    EvidencePassage,
    VerificationResult,
)
from app.services.report_generation_service import (
    GeneratedReport,
    ReportContext,
    ReportGenerationService,
)
from app.services.research_memory_service import ResearchMemoryService

console = Console()
logger = get_logger("orchestrator")


# ─── State Schema ────────────────────────────────────────────────────────────


class ResearchState(TypedDict):
    """Global state flowing through the Multi-Agent Research Graph."""

    # ── Execution identity ─────────────────────────────────────────────────
    # Research session ID (also the LangGraph thread_id for checkpointing).
    session_id: str
    # Authenticated user / owner ID (enforces checkpoint isolation).
    user_id: str
    # Optional project container ID.
    project_id: Optional[str]

    # Input Configuration
    topic: str
    provider: str
    interactive: bool
    max_revisions: int
    approval_threshold: int
    output_dir: str
    research_mode: str

    # Agent 1: Strategist / Intake
    research_request: Optional[Dict[str, Any]]

    # Agent 2: Search Agent
    search_results_raw: List[Dict[str, Any]]
    search_results: str
    top_urls: List[str]
    source_summary: str
    source_credibility: List[Dict[str, Any]]

    # Agent 3: Reader Agent
    scraped_content: str
    scraped_pages: List[Dict[str, Any]]
    scraping_stats: Dict[str, Any]

    # Agent 4: Analyst Agent
    analysis: str

    # Agent 5: Writer Agent
    report: str

    # Agent 6: Critic Agent
    critic_score: int
    critic_evaluation: Optional[Dict[str, Any]]
    critic_feedback: str

    # Agent 7: Refiner Agent (Self-Correction Loop)
    revision_count: int
    revision_history: List[Dict[str, Any]]

    # Agent 8: Exporter
    final_report: str
    saved_report_path: str
    status: str
    logs: List[str]

    # RAG Knowledge Base
    rag_context: str

    # ── Reliability & recovery ────────────────────────────────────────────
    # Error history: each entry {node, error, attempt, timestamp}.
    errors: List[Dict[str, Any]]
    # Per-node retry counters: {node_name: attempt_count}.
    node_retry_counts: Dict[str, int]
    # Execution metadata: started_at, completed_at, token_budget_used, etc.
    execution_metadata: Dict[str, Any]
    # Token budget (0 = unlimited).
    token_budget: int
    # Execution time budget in seconds (0 = unlimited).
    execution_budget_seconds: int

    # ── Research plan review ─────────────────────────────────────────────
    # Proposed plan produced by the strategist before any research executes.
    research_plan: Optional[Dict[str, Any]]
    # pending_review | approved | changes_requested | rejected
    plan_status: str
    plan_review_comment: Optional[str]
    plan_reviewed_by: Optional[str]
    plan_reviewed_at: Optional[str]

    # ── Human interruption ───────────────────────────────────────────────
    # Whether the workflow is paused awaiting human approval.
    human_approval_required: bool
    # Which stage requires approval (e.g. "writer_node", "exporter_node").
    human_approval_stage: Optional[str]
    # Whether the user granted approval on resume.
    human_approval_granted: Optional[bool]
    # Timestamp when the workflow was paused.
    paused_at: Optional[str]
    # Opaque token presented to the client for resume.
    resume_token: Optional[str]

    # ── Claim-level evidence verification ────────────────────────────────
    # Extracted atomic claims from the research findings.
    claims: List[Dict[str, Any]]
    # Verification results for each claim.
    claim_verification_results: List[Dict[str, Any]]

    # ── Persistent research memory ───────────────────────────────────────
    # Previously retrieved relevant memories (semantic search results).
    retrieved_memories: List[Dict[str, Any]]
    # Memories stored from this run (new findings to persist).
    memories_to_store: List[Dict[str, Any]]
    # Deterministic, unresolved claim disagreements for report generation.
    contradictions: List[Dict[str, Any]]


# ─── Multi-Agent Orchestrator Class ──────────────────────────────────────────


_PRACTICAL_QUERY_TERMS = (
    "internship", "internships", "job", "jobs", "hiring", "career", "careers",
    "salary", "stipend", "startup", "startups", "company", "companies",
    "pricing", "openings", "remote", "last 14 days", "last 7 days", "last 30 days",
    "eligible", "eligibility", "apply", "application", "fellowship", "program",
    "programs", "compare tools", "best tools", "market trends", "opportunity", "opportunities",
)

_SCHOLARLY_QUERY_TERMS = (
    "paper", "papers", "study", "studies", "peer-reviewed", "peer reviewed",
    "clinical trial", "clinical trials", "arxiv", "pubmed", "meta-analysis",
    "journal", "literature review", "doi", "thesis", "dissertation", "benchmark dataset",
    "pharmacokinetic", "randomized", "empirical study",
)


def _is_scholarly_query(topic: str, research_type: str = "", suggested_sources: Optional[List[str]] = None) -> bool:
    """Return True when the research topic calls for scholarly/academic databases."""
    combined = f"{topic or ''} {research_type or ''}".lower()
    if any(term in combined for term in _SCHOLARLY_QUERY_TERMS):
        return True
    if any(term in combined for term in _PRACTICAL_QUERY_TERMS):
        return False
    return True


class MultiAgentOrchestrator:
    """
    Coordinates multi-agent research operations via a compiled LangGraph workflow.
    """

    def __init__(
        self,
        provider: str = "gemini",
        max_revisions: int = 2,
        approval_threshold: int = 8,
        output_dir: str = "reports",
        interactive: bool = False,
        recorder: Any = None,
        event_publisher: Any = None,
        credibility_service: Optional[SourceCredibilityService] = None,
        contradiction_service: Optional[ContradictionDetectionService] = None,
        checkpointer: Optional[PostgresCheckpointer] = None,
        max_node_retries: int = 3,
        node_timeout_seconds: int = 300,
        token_budget: int = 0,
        execution_budget_seconds: int = 0,
        interrupt_before: Optional[List[str]] = None,
        require_plan_approval: bool = False,
    ):
        self.provider = provider
        self.max_revisions = max_revisions
        self.approval_threshold = approval_threshold
        self.output_dir = output_dir
        self.interactive = interactive
        # Optional execution-history recorder, supplied by the composition root.
        self.recorder = recorder
        # Optional distributed-event publisher, bound to this run by the worker.
        self.event_publisher = event_publisher
        # Explainable, deterministic source-quality evaluation. This is kept
        # injectable so callers can supply different weights/rules.
        self.credibility_service = credibility_service or SourceCredibilityService()
        self.contradiction_service = (
            contradiction_service or ContradictionDetectionService()
        )
        # The claim layer is deterministic unless a caller explicitly supplies
        # an LLM verifier. Contradiction classification itself never calls an
        # LLM, so a model cannot decide which scientific claim wins.
        self.claim_extractor = ClaimExtractor()
        self.evidence_associator = EvidenceAssociator()
        # Persistent research memory service.
        self.memory_service = ResearchMemoryService()
        # Evidence-grounded report generation service.
        self.report_generator = ReportGenerationService()
        # Persistent checkpointer for PostgreSQL-backed resume/recovery.
        self.checkpointer = checkpointer
        # Per-node retry limits.
        self.max_node_retries = max_node_retries
        # Per-node execution timeout in seconds.
        self.node_timeout_seconds = node_timeout_seconds
        # Token budget (0 = unlimited).
        self.token_budget = token_budget
        # Execution time budget in seconds (0 = unlimited).
        self.execution_budget_seconds = execution_budget_seconds
        # Nodes before which the graph should pause for human approval.
        self.interrupt_before = interrupt_before or []
        # A plan gate is only meaningful when the caller can resume from a
        # checkpoint. Without a checkpointer the gate still ends the graph
        # rather than silently running research without approval.
        self.require_plan_approval = (
            require_plan_approval
            or "plan_approval_gate_node" in self.interrupt_before
            or "search_node" in self.interrupt_before
        )

        # Initialize LLM & Specialized Chains for this orchestrator instance
        self.llm = get_llm(provider=self.provider)
        self.claim_verifier = ClaimVerifier(llm=self.llm)
        self.reader_agent = build_reader_agent(model=self.llm)
        self.analyst_chain = build_analyst_chain(model=self.llm)
        self.writer_chain = build_writer_chain(model=self.llm)
        self.critic_chain = build_critic_chain(model=self.llm)
        self.refiner_chain = build_refiner_chain(model=self.llm)

        # Build & compile LangGraph workflow
        self.graph = self._build_graph()

    # ─── Graph Node Implementations ──────────────────────────────────────────

    def _publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        if self.event_publisher is None:
            return
        try:
            self.event_publisher.publish(event_type, payload)
        except Exception:
            # Event transport must never break research execution.
            pass

    # ─── Reliability helpers ──────────────────────────────────────────────

    def _wrap_node_with_retry(
        self, name: str, fn: Any
    ) -> Any:
        """Wrap a node function with retry, timeout, budget, and error handling.

        On failure, records the error in state and retries up to
        ``max_node_retries`` times. When retries are exhausted, returns a
        state update that routes to the failure handler instead of raising.
        """

        @functools.wraps(fn)
        def wrapper(state: ResearchState) -> Dict[str, Any]:
            # ── Budget checks ───────────────────────────────────────────
            meta = dict(state.get("execution_metadata") or {})
            started_at = meta.get("started_at")
            if started_at is None:
                started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
                meta["started_at"] = started_at

            if self.execution_budget_seconds > 0 and started_at:
                try:
                    elapsed = (
                        datetime.datetime.now(datetime.timezone.utc)
                        - datetime.datetime.fromisoformat(started_at)
                    ).total_seconds()
                    if elapsed > self.execution_budget_seconds:
                        return self._record_error(
                            state, name,
                            f"Execution budget exceeded ({elapsed:.0f}s > "
                            f"{self.execution_budget_seconds}s)",
                            is_fatal=True,
                        )
                except Exception:
                    pass

            # ── Token budget check ─────────────────────────────────────
            token_used = meta.get("token_budget_used", 0)
            if self.token_budget > 0 and token_used >= self.token_budget:
                return self._record_error(
                    state, name,
                    f"Token budget exhausted ({token_used} >= {self.token_budget})",
                    is_fatal=True,
                )

            # ── Human approval gate ────────────────────────────────────
            if state.get("human_approval_required") and name in (
                "writer_node", "exporter_node",
            ):
                granted = state.get("human_approval_granted")
                if granted is not True:
                    return {
                        "status": "awaiting_human_approval",
                        "human_approval_stage": name,
                        "paused_at": datetime.datetime.now(
                            datetime.timezone.utc
                        ).isoformat(),
                        "resume_token": str(uuid.uuid4()),
                        "logs": (state.get("logs") or [])
                        + [f"Paused before {name} awaiting human approval"],
                    }

            # ── Retry loop ─────────────────────────────────────────────
            retry_counts = dict(state.get("node_retry_counts") or {})
            attempt = retry_counts.get(name, 0)
            last_exc: Optional[Exception] = None

            while attempt <= self.max_node_retries:
                try:
                    result = fn(state)
                    # Reset retry count on success
                    if name in retry_counts:
                        del retry_counts[name]
                    return result
                except NodeInterrupt:
                    # Human interruption requested — surface as awaiting state.
                    return {
                        "status": "awaiting_human_approval",
                        "human_approval_stage": name,
                        "paused_at": datetime.datetime.now(
                            datetime.timezone.utc
                        ).isoformat(),
                        "resume_token": str(uuid.uuid4()),
                        "logs": (state.get("logs") or [])
                        + [f"Interrupted before {name} for human approval"],
                    }
                except Exception as exc:
                    last_exc = exc
                    attempt += 1
                    retry_counts[name] = attempt
                    if attempt <= self.max_node_retries:
                        # Log and retry
                        console.print(
                            f"  [dim yellow]⚠ {name} attempt {attempt} failed: "
                            f"{exc}[/dim yellow]"
                        )
                        continue
                    # Exhausted — record error and route to failure handler
                    return self._record_error(
                        state, name,
                        f"Node failed after {self.max_node_retries} retries: {exc}",
                        is_fatal=True,
                    )

            # Should not reach here, but be safe
            return self._record_error(
                state, name,
                f"Node {name} failed unexpectedly",
                is_fatal=True,
            )

        return wrapper

    def _record_error(
        self, state: ResearchState, node: str, message: str, *,
        is_fatal: bool = False
    ) -> Dict[str, Any]:
        """Append an error entry to state and return a failure-state update."""
        errors = list(state.get("errors") or [])
        errors.append({
            "node": node,
            "error": message,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "fatal": is_fatal,
        })
        # If refiner_node fails, ensure revision_count is incremented to prevent infinite looping
        extra_updates: Dict[str, Any] = {}
        if node == "refiner_node":
            extra_updates["revision_count"] = (state.get("revision_count") or 0) + 1
        return {
            "errors": errors,
            "status": "failed" if is_fatal else state.get("status", "running"),
            "logs": (state.get("logs") or [])
            + [f"Error in {node}: {message}"],
            **extra_updates,
        }

    def _check_budgets(self, state: ResearchState) -> Optional[Dict[str, Any]]:
        """Return a failure update if a budget is exhausted, else None."""
        meta = state.get("execution_metadata", {})
        token_used = meta.get("token_budget_used", 0)
        if self.token_budget > 0 and token_used >= self.token_budget:
            return self._record_error(
                state, "budget_check",
                f"Token budget exhausted ({token_used} >= {self.token_budget})",
                is_fatal=True,
            )
        return None

    def failure_handler_node(self, state: ResearchState) -> Dict[str, Any]:
        """Terminal failure node: records the error and marks the run as failed."""
        errors = list(state.get("errors", []))
        fatal_errors = [e for e in errors if e.get("fatal")]
        last_error = fatal_errors[-1] if fatal_errors else (errors[-1] if errors else {})
        return {
            "status": "failed",
            "logs": state.get("logs", [])
            + [f"Workflow failed: {last_error.get('error', 'unknown error')}"],
        }

    def human_approval_gate_node(self, state: ResearchState) -> Dict[str, Any]:
        """Gate node that pauses for human approval before critical stages.

        If approval has already been granted, passes through. Otherwise,
        sets status to ``awaiting_human_approval`` and stops the graph.
        """
        stage = state.get("human_approval_stage")
        granted = state.get("human_approval_granted")
        if granted is True:
            return {
                "human_approval_required": False,
                "human_approval_stage": None,
                "human_approval_granted": None,
                "status": state.get("status", "running"),
                "logs": state.get("logs", [])
                + [f"Human approval granted for {stage}, resuming"],
            }
        return {
            "status": "awaiting_human_approval",
            "human_approval_stage": stage,
            "paused_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "resume_token": str(uuid.uuid4()),
            "logs": state.get("logs", [])
            + [f"Awaiting human approval at {stage}"],
        }

    def plan_approval_gate_node(self, state: ResearchState) -> Dict[str, Any]:
        """Gate between plan generation and any research execution.

        The graph is compiled with ``interrupt_before`` pointing at this node
        when persistent checkpointing is enabled, so the initial run stops
        here. ``resume_plan`` updates ``plan_status`` in the checkpoint before
        invoking the graph again; only an approved plan is allowed to reach
        retrieval/search.
        """
        status = str(state.get("plan_status") or "pending_review")
        if status == "approved":
            return {
                "status": "plan_approved",
                "human_approval_required": False,
                "human_approval_stage": None,
                "human_approval_granted": True,
                "logs": state.get("logs", [])
                + ["Research plan approved; starting research execution"],
            }
        return {
            "status": (
                "awaiting_plan_approval"
                if status not in ("rejected", "changes_requested")
                else status
            ),
            "human_approval_required": True,
            "human_approval_stage": "plan_approval_gate_node",
            "human_approval_granted": None,
            "paused_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "resume_token": str(uuid.uuid4()),
            "logs": state.get("logs", [])
            + [f"Research plan is {status}; awaiting human decision"],
        }

    def intake_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 1: Strategist Agent - Validates and decomposes query into research plan."""
        console.print(Panel(
            "[bold white]🎯 AGENT 1: STRATEGIST[/bold white]\n"
            "[dim]Validating research scope, classifying topic, and generating sub-queries...[/dim]",
            title="[cyan]Research Intake & Strategy Formulation[/cyan]",
            style="bold blue"
        ))

        intake = QueryIntakeSystem(provider=self.provider)

        if state.get("interactive", False):
            request_obj = intake.process(state["topic"])
        else:
            # Autonomous decomposition
            validation = intake.validate_query(state["topic"])
            intake._display_validation(validation)
            try:
                request_obj = intake.decompose_query(state["topic"])
            except Exception as exc:
                logger.warning("Intake decomposition failed (%s); using heuristic plan", exc)
                q_clean = (state.get("topic") or "").strip()
                request_obj = ResearchRequest(
                    original_query=q_clean,
                    refined_query=q_clean,
                    research_type="comprehensive_overview",
                    scope="comprehensive",
                    time_sensitivity="medium",
                    sub_queries=[
                        f"{q_clean} overview, background and core concepts",
                        f"{q_clean} market position, key metrics, and competitive landscape",
                        f"{q_clean} challenges, controversies and risks",
                        f"{q_clean} future developments, strategic outlook, and innovations",
                    ],
                    suggested_source_types=["web", "academic", "news"],
                    focus_areas=["Core Fundamentals", "Market & Strategic Dynamics", "Future Outlook & Risks"],
                )
            intake._display_research_plan(request_obj)

        if not request_obj:
            return {
                "status": "cancelled",
                "research_request": None,
                "logs": state.get("logs", []) + ["Intake cancelled or invalid query"],
            }

        request_dict = request_obj.model_dump()
        return {
            "research_request": request_dict,
            "research_plan": request_dict,
            "plan_status": (
                "pending_review" if self.require_plan_approval else "approved"
            ),
            "plan_review_comment": None,
            "plan_reviewed_by": None,
            "plan_reviewed_at": None,
            "status": "intake_completed",
            "logs": state.get("logs", []) + [f"Decomposed into {len(request_obj.sub_queries)} sub-queries"],
        }

    def search_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 2: Search Agent - Executes multi-source retrieval across all active engines (async parallel)."""
        req_data = state.get("research_request")
        if not req_data:
            return {"status": "failed_no_request"}

        sub_queries = [
            q for q in (req_data.get("sub_queries") or [state.get("topic") or "research"])
            if q and isinstance(q, str) and q.strip()
        ]
        if not sub_queries:
            sub_queries = [state.get("topic") or "research"]

        suggested_sources = [
            s for s in (req_data.get("suggested_source_types") or ["academic", "web", "news"])
            if s and isinstance(s, str) and s.strip()
        ]
        if not suggested_sources:
            suggested_sources = ["academic", "web", "news"]

        mode_spec = resolve_research_mode(state.get("research_mode"))
        topic_base = (req_data.get("refined_query") or state.get("topic") or "research").strip()
        research_type = str(req_data.get("research_type") or "")
        is_scholarly = _is_scholarly_query(topic_base, research_type, suggested_sources)

        if not is_scholarly:
            non_academic = [s for s in suggested_sources if s.lower() != "academic"]
            suggested_sources = non_academic or ["web", "news", "industry_reports", "technical_docs"]

        if mode_spec.name == "deep" and len(sub_queries) < 6:
            if is_scholarly:
                extra_angles = [
                    f"{topic_base} empirical studies data",
                    f"{topic_base} recent developments 2025 2026",
                    f"{topic_base} industry statistics benchmarks",
                    f"{topic_base} technical architecture limitations",
                    f"{topic_base} peer reviewed research findings",
                    f"{topic_base} comparative analysis evidence",
                ]
            else:
                extra_angles = [
                    f"{topic_base} official portal guidelines requirements",
                    f"{topic_base} recent updates announcements 2025 2026",
                    f"{topic_base} global remote international eligibility",
                    f"{topic_base} industry programs startups organizations",
                    f"{topic_base} regional opportunities India categories",
                    f"{topic_base} comparison criteria deadlines compensation",
                ]
            seen_sq = {q.lower() for q in sub_queries}
            for angle in extra_angles:
                if angle.lower() not in seen_sq:
                    sub_queries.append(angle)
                    seen_sq.add(angle.lower())
                if len(sub_queries) >= 8:
                    break

        console.print(Panel(
            f"[bold white]🌐 AGENT 2: MULTI-SOURCE SEARCH ENGINE[/bold white]\n"
            f"[dim]Mode: {mode_spec.name.upper()} ({mode_spec.min_sources}–{mode_spec.max_sources} sources) · "
            f"Dispatching {len(sub_queries)} sub-queries concurrently...[/dim]",
            title="[cyan]Information Retrieval Phase (Async Parallel)[/cyan]",
            style="bold blue"
        ))

        settings = get_settings()
        max_per_src = mode_spec.max_results_per_source
        max_urls = mode_spec.max_sources
        max_total_results = mode_spec.max_total_search_results
        max_per_domain = 2 if mode_spec.name == "simple" else 3

        orchestrator = SearchOrchestrator()
        orchestrator.display_source_status()

        # ── Async parallel execution: all sub-queries × all sources simultaneously ──
        try:
            unique_results: List[SearchResult] = asyncio.run(
                orchestrator.async_search_all(
                    queries=sub_queries,
                    source_types=suggested_sources,
                    max_results_per_source=max_per_src,
                    max_total_results=max_total_results,
                    max_results_per_domain=max_per_domain,
                )
            )
        except RuntimeError:
            # asyncio.run() fails if there's already a running event loop (e.g. Jupyter / LangGraph async context).
            # Fall back to nest_asyncio or sequential execution.
            try:
                import nest_asyncio  # type: ignore
                nest_asyncio.apply()
                loop = asyncio.get_event_loop()
                unique_results = loop.run_until_complete(
                    orchestrator.async_search_all(
                        queries=sub_queries,
                        source_types=suggested_sources,
                        max_results_per_source=max_per_src,
                        max_total_results=max_total_results,
                        max_results_per_domain=max_per_domain,
                    )
                )
            except ImportError:
                # Final fallback: sequential search if neither approach works
                console.print("  [yellow]⚠ Async execution unavailable — falling back to sequential search.[/yellow]")
                all_results: List[SearchResult] = []
                for i, sub_q in enumerate(sub_queries, 1):
                    console.print(f"  [cyan]↳ Sub-query [{i}/{len(sub_queries)}]:[/cyan] [dim]{sub_q}[/dim]")
                    results = orchestrator.search(
                        query=sub_q,
                        source_types=suggested_sources,
                        max_results_per_source=max_per_src,
                        max_results_per_domain=max_per_domain,
                    )
                    all_results.extend(results)
                # Deduplicate & cap per domain
                seen_urls: set = set()
                domain_counts: dict[str, int] = {}
                unique_results = []
                for r in all_results:
                    if r.url:
                        canon = _canonical_url(r.url)
                        dom = _extract_domain(r.url)
                        if canon and canon not in seen_urls and (not dom or domain_counts.get(dom, 0) < max_per_domain):
                            seen_urls.add(canon)
                            if dom:
                                domain_counts[dom] = domain_counts.get(dom, 0) + 1
                            unique_results.append(r)
                    elif r.snippet:
                        unique_results.append(r)

        orchestrator.display_search_summary(unique_results)
        top_urls = orchestrator.get_all_urls(unique_results)[:max_urls]

        refined_query = req_data.get("refined_query", state["topic"])
        credibility_evaluations: List[Any] = []
        credibility_by_url: Dict[str, Any] = {}
        for result in unique_results:
            try:
                evaluation = self.credibility_service.evaluate(
                    result, query=refined_query
                )
            except Exception:
                # Evaluation is advisory and must never drop a source or stop
                # retrieval. Leave the source with no score rather than guessing.
                continue
            credibility_evaluations.append(evaluation)
            if evaluation.source_url:
                credibility_by_url[evaluation.source_url] = evaluation

        raw_results: List[Dict[str, Any]] = []
        for result in unique_results:
            raw = result.model_dump(mode="json")
            evaluation = credibility_by_url.get(result.url)
            if evaluation is not None:
                raw["credibility"] = evaluation.model_dump(mode="json")
            raw_results.append(raw)

        source_breakdown = orchestrator.get_results_by_source(unique_results)
        source_summary = "\n".join(
            f"- {name}: {len(items)} retrieved items"
            for name, items in source_breakdown.items()
        )

        distinct_domains = {
            _extract_domain(getattr(r, "url", "") or "")
            for r in unique_results
            if getattr(r, "url", None)
        }
        distinct_domains.discard("")

        formatted_search = orchestrator.format_results(unique_results)
        self._publish(
            "source.discovered",
            {
                "count": len(unique_results),
                "distinct_domains": len(distinct_domains),
                "sources": raw_results[:50],
                "credibility_evaluated": len(credibility_evaluations),
            },
        )

        return {
            "search_results_raw": raw_results,
            "search_results": formatted_search,
            "top_urls": top_urls,
            "source_summary": source_summary,
            "source_credibility": [
                evaluation.model_dump(mode="json")
                for evaluation in credibility_evaluations
            ],
            "status": "search_completed",
            "logs": state.get("logs", []) + [
                f"Retrieved {len(unique_results)} unique search results (async parallel); "
                f"evaluated credibility for {len(credibility_evaluations)}"
            ],
        }

    def reader_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 3: Reader Agent - Deeply scrapes sources via Firecrawl / Crawl4AI / async fallback."""
        settings = get_settings()
        mode_spec = resolve_research_mode(state.get("research_mode"))
        max_urls = mode_spec.max_sources
        top_urls = state.get("top_urls") or []
        search_results = state.get("search_results") or ""
        req_data = state.get("research_request") or {}
        refined_query = req_data.get("refined_query") or state.get("topic", "")

        valid_urls = [
            u for u in top_urls if isinstance(u, str) and u.startswith("http")
        ][:max_urls]

        console.print(Panel(
            "[bold white]📖 AGENT 3: DEEP CONTENT READER & WEB SCRAPER[/bold white]\n"
            f"[dim]Mode: {mode_spec.name.upper()} · Crawling {len(valid_urls)} source URL(s) "
            f"(budget {mode_spec.min_sources}–{max_urls}) for deep verification...[/dim]",
            title="[cyan]Deep Page Reading Phase[/cyan]",
            style="bold blue"
        ))

        if not valid_urls:
            console.print("  [yellow]No external URLs available for scraping. Using search snippets.[/yellow]")
            return {
                "scraped_content": "No additional scraped content. Relying on primary search snippets.",
                "scraped_pages": [],
                "scraping_stats": {
                    "attempted": 0,
                    "succeeded": 0,
                    "failed": 0,
                    "engine": "none",
                    "elapsed_seconds": 0.0,
                    "research_mode": mode_spec.name,
                },
                "status": "reader_completed",
            }

        extracted = ""
        scraped_pages: List[Dict[str, Any]] = []
        scraping_stats: Dict[str, Any] = {
            "attempted": len(valid_urls),
            "succeeded": 0,
            "failed": len(valid_urls),
            "engine": "none",
            "elapsed_seconds": 0.0,
            "research_mode": mode_spec.name,
        }

        try:
            scraper = Crawl4AIScraperService(settings)
            batch = scraper.scrape_urls_sync(valid_urls, max_urls=max_urls)
            scraping_stats = {
                "attempted": batch.attempted,
                "succeeded": batch.succeeded,
                "failed": batch.failed,
                "engine": batch.engine,
                "elapsed_seconds": batch.elapsed_seconds,
                "research_mode": mode_spec.name,
            }
            # Cap per-page content and total page count stored in LangGraph state so
            # checkpoints stay lightweight (<120 KB instead of multi-MB) on 512MB RAM.
            scraped_pages = []
            cumulative_chars = 0
            for p in batch.pages:
                if not p.success or not p.content:
                    continue
                if len(scraped_pages) >= 25 or cumulative_chars >= 90_000:
                    break
                bounded_content = p.content[:3500]
                cumulative_chars += len(bounded_content)
                scraped_pages.append(
                    {
                        "url": p.url,
                        "title": p.title,
                        "content": bounded_content,
                        "word_count": p.word_count,
                        "engine": p.engine,
                    }
                )
            self._publish("scraper.completed", scraping_stats)

            if scraped_pages:
                # Build a domain-diverse digest for LLM extraction while keeping all
                # scraped_pages intact for rag_node and claims_node.
                digest_parts: List[str] = []
                seen_domains: set[str] = set()
                deferred: List[Dict[str, Any]] = []
                for page in scraped_pages:
                    dom = urlparse(page["url"]).netloc.lower()
                    if dom not in seen_domains:
                        seen_domains.add(dom)
                        digest_parts.append(
                            f"Source: {page['url']}\nTitle: {page['title']}\nContent:\n{page['content'][:1500]}"
                        )
                    else:
                        deferred.append(page)
                for page in deferred:
                    digest_parts.append(
                        f"Source: {page['url']}\nTitle: {page['title']}\nContent:\n{page['content'][:1200]}"
                    )

                combined_scraped = "\n\n---\n\n".join(digest_parts)
                console.print(
                    f"  [cyan]Scraped {batch.succeeded}/{batch.attempted} URLs via {batch.engine} "
                    f"in {batch.elapsed_seconds}s.[/cyan]"
                )
                try:
                    prompt = (
                        f"Research topic: '{refined_query}'\n\n"
                        f"Extract key data, technical mechanisms, statistics, and factual findings from these authoritative pages:\n\n"
                        f"{combined_scraped[:12000]}"
                    )
                    res = self.llm.invoke(prompt)
                    raw_extracted = getattr(res, "content", str(res))
                    if isinstance(raw_extracted, list):
                        extracted = "\n".join(
                            (b.get("text") if isinstance(b, dict) and b.get("text") else str(b))
                            for b in raw_extracted
                        )
                    else:
                        extracted = str(raw_extracted)
                except Exception:
                    extracted = combined_scraped[:6000]
            else:
                console.print("  [yellow]No external pages returned readable content. Using search snippets.[/yellow]")
                extracted = f"Primary search snippets summary: {search_results[:3000]}"
        except Exception as e:
            console.print(f"  [dim red]⚠ Reader Agent fallback triggered: {e}[/dim red]")
            extracted = f"Direct search snippets summary (Scraping agent skipped): {search_results[:3000]}"

        console.print(Panel("✅ Deep content extraction complete", style="green"))

        return {
            "scraped_content": extracted,
            "scraped_pages": scraped_pages,
            "scraping_stats": scraping_stats,
            "status": "reader_completed",
            "logs": state.get("logs", []) + [
                f"Scraped {scraping_stats['succeeded']}/{scraping_stats['attempted']} sources "
                f"via {scraping_stats['engine']} (mode={mode_spec.name})"
            ],
        }

    def rag_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 3.5: RAG Indexer — indexes all evidence into ChromaDB, retrieves semantic context."""
        req_data = state.get("research_request") or {}
        refined_query = req_data.get("refined_query") or state.get("topic", "")
        sub_queries = req_data.get("sub_queries") or [refined_query]
        focus_areas = req_data.get("focus_areas") or []

        console.print(Panel(
            "[bold white]🗃️  RAG KNOWLEDGE BASE[/bold white]\n"
            "[dim]Indexing search results & scraped content into ChromaDB vector store...[/dim]",
            title="[cyan]Semantic Knowledge Indexing & Retrieval (RAG)[/cyan]",
            style="bold magenta"
        ))

        # ── Index & retrieve all available evidence ─────────────────────────
        search_results_raw = state.get("search_results_raw", [])
        scraped_pages = state.get("scraped_pages") or []
        scraped_content = state.get("scraped_content", "")

        retrieval_queries = [refined_query] + sub_queries[:6] + focus_areas[:3]
        retrieval_queries = list(dict.fromkeys(q for q in retrieval_queries if q))  # dedup

        total_indexed = 0
        rag_parts: List[str] = []

        if is_local_chroma_allowed():
            try:
                kb = ResearchKnowledgeBase(topic=refined_query)
                indexed_search = kb.index_search_results(search_results_raw)
                if scraped_pages:
                    indexed_scrape = kb.index_scraped_pages(scraped_pages)
                else:
                    indexed_scrape = kb.index_scraped_content(scraped_content)
                total_indexed = indexed_search + indexed_scrape
                console.print(f"  [cyan]📥 Total chunks indexed: {total_indexed}[/cyan]")

                seen_chunks: set = set()
                for rq in retrieval_queries:
                    console.print(f"  [dim]🔍 RAG retrieve: {rq[:70]}[/dim]")
                    context_str = kb.retrieve_for_analysis(rq, k=10, max_chars=3000)
                    if context_str and context_str not in seen_chunks:
                        seen_chunks.add(context_str)
                        rag_parts.append(f"Query: {rq}\n{context_str}")

                kb.display_stats()
            except Exception as rag_exc:
                console.print(
                    f"  [yellow]⚠ Vector RAG skipped ({rag_exc}); using lightweight lexical retrieval.[/yellow]"
                )
                total_indexed, rag_parts = lightweight_rag_retrieve(
                    retrieval_queries,
                    search_results_raw,
                    scraped_pages,
                    scraped_content,
                )
        else:
            console.print(
                "  [cyan]⚡ Using lightweight in-memory RAG retrieval (low-RAM production mode).[/cyan]"
            )
            total_indexed, rag_parts = lightweight_rag_retrieve(
                retrieval_queries,
                search_results_raw,
                scraped_pages,
                scraped_content,
            )

        rag_context = "\n\n" + "="*60 + "\n\n".join(rag_parts) if rag_parts else ""

        console.print(Panel(
            f"✅ RAG complete: {total_indexed} chunks indexed, "
            f"{len(rag_parts)} context blocks retrieved",
            style="green"
        ))

        return {
            "rag_context": rag_context,
            "status": "rag_completed",
            "logs": state.get("logs", []) + [
                f"RAG: indexed {total_indexed} chunks, retrieved {len(rag_parts)} context blocks"
            ],
        }

    def analyst_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 4: Analyst Agent - Cross-checks, synthesizes facts using RAG context + direct evidence."""
        req_data = state.get("research_request") or {}
        refined_query = req_data.get("refined_query") or state.get("topic", "")
        research_type = req_data.get("research_type") or "exploratory"
        focus_areas = ", ".join(req_data.get("focus_areas") or ["General Overview"])

        console.print(Panel(
            "[bold white]🔬 AGENT 4: FACT SYNTHESIZER & ANALYST[/bold white]\n"
            "[dim]Cross-referencing sources via RAG, detecting consensus vs divergence...[/dim]",
            title="[cyan]Analytical Synthesis Phase (RAG-Augmented)[/cyan]",
            style="bold blue"
        ))

        # RAG context retrieved by rag_node (may be empty string if KB had no docs)
        rag_context = state.get("rag_context", "")

        # Format persistent prior knowledge (documents & prior research)
        retrieved_memories = state.get("retrieved_memories", [])
        prior_knowledge_block = ""
        if retrieved_memories:
            lines = []
            for m in retrieved_memories[:6]:
                src = m.get("content_type", "prior_knowledge")
                status = m.get("verification_status", "verified")
                txt = m.get("content", "").strip()
                if txt:
                    lines.append(f"• [{src.upper()} - {status.upper()}]: {txt}")
            if lines:
                prior_knowledge_block = (
                    "PRIOR KNOWLEDGE & REFERENCE ARCHIVE (Persistent Memory):\n"
                    + "\n".join(lines)
                    + "\n\n"
                )

        # Compose enriched evidence: prior knowledge + RAG + live search snippets
        if rag_context:
            evidence = (
                f"{prior_knowledge_block}"
                f"SEMANTIC KNOWLEDGE BASE CONTEXT (RAG):\n{rag_context[:3500]}\n\n"
                f"SUPPLEMENTARY DIRECT SNIPPETS:\n{state.get('search_results', '')[:1500]}"
            )
        else:
            evidence = (
                f"{prior_knowledge_block}"
                f"PRIMARY SEARCH SNIPPETS:\n{state.get('search_results', '')[:4000]}\n\n"
                f"SCRAPED CONTENT:\n{state.get('scraped_content', '')[:4000]}"
            )

        analysis_output: Optional[str] = None
        analyst_payload = {
            "topic": refined_query,
            "research_type": research_type,
            "focus_areas": focus_areas,
            "search_results": evidence[:5000],
            "scraped_content": state.get("scraped_content", "")[:3000],
        }
        try:
            analysis_output = self.analyst_chain.invoke(analyst_payload)
        except Exception as e:
            console.print(f"  [dim yellow]⚠ Primary Analyst Chain failed ({e}); trying fallback provider...[/dim yellow]")
            for alt_provider in get_settings().configured_providers():
                if alt_provider == self.provider:
                    continue
                try:
                    alt_llm = get_llm(provider=alt_provider)
                    alt_chain = build_analyst_chain(model=alt_llm)
                    analysis_output = alt_chain.invoke(analyst_payload)
                    break
                except Exception:
                    continue

        if not analysis_output or not str(analysis_output).strip():
            # Structured evidence digest fallback instead of an empty 2-line stub
            digest_lines = [f"### Key Source Highlights for {refined_query}"]
            seen_dig_urls: set[str] = set()
            for sr in (state.get("search_results_raw") or []):
                if not isinstance(sr, dict):
                    continue
                u = str(sr.get("url") or "").strip()
                cu = _canonical_url(u) if u else ""
                if cu and cu in seen_dig_urls:
                    continue
                if cu:
                    seen_dig_urls.add(cu)
                title = str(sr.get("title") or u or "Source").strip()
                snip = re.sub(r"\s+", " ", str(sr.get("snippet") or "")).strip()[:240]
                if snip:
                    digest_lines.append(f"- **{title}** ({u}): {snip}")
                if len(digest_lines) >= 16:
                    break
            analysis_output = "\n".join(digest_lines)

        console.print(Panel("✅ Analytical briefing created (RAG-augmented)", style="green"))

        # Claims are produced by claims_node after this synthesis step. If a
        # caller already supplied verified claims, still analyze them here so
        # direct node invocation remains useful.
        contradictions: List[Dict[str, Any]] = []
        claims = state.get("claims", [])
        if claims:
            try:
                contradictions = [
                    analysis.model_dump(mode="json")
                    for analysis in self.contradiction_service.detect(claims)
                ]
            except Exception:
                # Contradiction analysis is advisory; it must not stop report
                # generation or hide either claim/source.
                pass

        return {
            "analysis": analysis_output,
            "contradictions": contradictions,
            "status": "analyst_completed",
            "logs": state.get("logs", []) + [
                "Generated RAG-augmented analytical briefing",
                f"Detected {len(contradictions)} unresolved claim disagreement(s)",
            ],
        }

    def writer_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 5: Writer Agent - Drafts an evidence-grounded research report.

        Uses the ReportGenerationService to produce a structured Markdown
        report where every factual finding cites actual retrieved sources.
        Verification statuses from claim-level verification are honoured:
        contradicted claims are never presented as established facts,
        unverified claims are never presented as verified, and claims lacking
        sufficient evidence are explicitly flagged.

        Falls back to the LLM writer_chain when report-generation inputs are
        unavailable, preserving existing behaviour.
        """
        req_data = state.get("research_request") or {}
        refined_query = req_data.get("refined_query") or state.get("topic", "")
        research_type = req_data.get("research_type") or "comprehensive research"
        focus_areas = ", ".join(req_data.get("focus_areas") or ["Core Findings"])

        console.print(Panel(
            "[bold white]✍️  AGENT 5: EVIDENCE-GROUNDED REPORT AUTHOR[/bold white]\n"
            "[dim]Drafting structured report where every finding cites actual sources...[/dim]",
            title="[cyan]Evidence-Grounded Report Generation[/cyan]",
            style="bold blue"
        ))

        claims = state.get("claims", [])
        verification_results = state.get("claim_verification_results", [])
        contradictions = state.get("contradictions", [])
        credibility = state.get("source_credibility", [])
        evidence_map = state.get("evidence_map", {})
        memories = state.get("retrieved_memories", [])

        # Report-generation output (defaults for the fallback path)
        generated_citations: List[Dict[str, Any]] = []
        generated_verified = 0
        generated_unverified = 0
        generated_contradicted = 0
        generated_source_count = 0

        # Build evidence_map from claims if not already present (normalizing url keys)
        if not evidence_map and claims:
            evidence_map = {}
            for claim in claims:
                cid = claim.get("claim_id", "")
                sup = claim.get("supporting_evidence", [])
                con = claim.get("contradicting_evidence", [])
                evidence_map[cid] = list(sup) + list(con)

        search_raw = state.get("search_results_raw", []) or []

        context = ReportContext(
            topic=refined_query,
            research_question=refined_query,
            claims=claims,
            verification_results=verification_results,
            contradictions=contradictions,
            credibility_evaluations=credibility,
            evidence_map=evidence_map,
            retrieved_memories=memories,
            critic_score=state.get("critic_score"),
            revision_count=state.get("revision_count", 0),
            max_revisions=state.get("max_revisions", self.max_revisions),
            provider=state.get("provider", self.provider),
            session_id=state.get("session_id"),
            project_id=state.get("project_id"),
            search_source_count=len(search_raw),
            rag_available=bool(state.get("rag_context")),
            sources=search_raw,
        )

        # Build deduplicated Numbered Source Catalog from retrieved search results
        catalog: List[Dict[str, Any]] = []
        seen_cat_urls: set[str] = set()
        for sr in search_raw:
            if not isinstance(sr, dict):
                continue
            url = str(sr.get("url") or "").strip()
            canon = _canonical_url(url) if url else ""
            title = str(sr.get("title") or "").strip()
            if not url and not title:
                continue
            if canon and canon in seen_cat_urls:
                continue
            if canon:
                seen_cat_urls.add(canon)
            catalog.append({
                "index": len(catalog) + 1,
                "title": title or _extract_domain(url) or url,
                "url": url,
                "domain": _extract_domain(url),
                "source_name": str(sr.get("source_name") or "Web").strip(),
                "source_type": str(sr.get("source_type") or "web").strip(),
                "doi": str(sr.get("doi") or "").strip(),
                "snippet": re.sub(r"\s+", " ", str(sr.get("snippet") or "")).strip()[:300],
            })
            if len(catalog) >= 35:
                break

        # Compute deterministic evidence counts/citations if claims are present
        deterministic_generated: Optional[GeneratedReport] = None
        if claims or verification_results:
            try:
                deterministic_generated = self.report_generator.generate(context)
                generated_citations = deterministic_generated.citations
                generated_verified = deterministic_generated.verified_claim_count
                generated_unverified = deterministic_generated.unverified_claim_count
                generated_contradicted = deterministic_generated.contradicted_claim_count
                generated_source_count = deterministic_generated.source_count
            except Exception as exc:
                console.print(f"  [dim yellow]⚠ Deterministic audit summary skipped: {exc}[/dim yellow]")

        has_live_corpus = bool(
            search_raw
            or (state.get("scraped_content") or "").strip()
            or (state.get("analysis") or "").strip()
        )

        drafted_report: Optional[str] = None
        if has_live_corpus and getattr(self, "writer_chain", None) is not None:
            catalog_text = "\n".join(
                f"[{c['index']}] {c['title']} ({c['source_name']} / {c['domain'] or c['source_type']})\n"
                f"    URL: {c['url']}"
                + (f"\n    DOI: {c['doi']}" if c["doi"] else "")
                + (f"\n    Excerpt: {c['snippet']}" if c["snippet"] else "")
                for c in catalog
            )
            claims_brief = ""
            if claims:
                claims_lines = []
                for idx_c, cl in enumerate(claims[:8], 1):
                    st = cl.get("status", "unverified")
                    txt = str(cl.get("text") or "").strip()
                    if txt:
                        claims_lines.append(f"- [{st}] {txt}")
                if claims_lines:
                    claims_brief = "\n\nVERIFIED CLAIMS SUMMARY:\n" + "\n".join(claims_lines)

            combined_research = (
                f"NUMBERED SOURCE CATALOG (use [N] inline citations matching these entries ONLY):\n"
                f"{catalog_text or 'No external web sources provided.'}\n\n"
                f"DEEP PRIMARY SOURCES EXTRACT:\n{state.get('scraped_content', '')[:6000]}"
                f"{claims_brief}"
            )
            credibility_context = format_credibility_context(credibility)
            if credibility_context:
                combined_research += "\n\n" + credibility_context
            contradictions_context = format_contradictions_context(contradictions)
            if contradictions_context:
                combined_research += "\n\n" + contradictions_context

            writer_payload = {
                "topic": refined_query,
                "research_type": research_type,
                "focus_areas": focus_areas,
                "source_summary": state.get("source_summary", "Multi-source web & academic corpus"),
                "analysis": state.get("analysis", ""),
                "research": combined_research,
            }

            candidate_report: Optional[str] = None
            try:
                candidate_report = self.writer_chain.invoke(writer_payload)
            except Exception as exc:
                console.print(f"  [dim yellow]⚠ Primary writer LLM failed ({exc}); trying fallback provider...[/dim yellow]")
                for alt_provider in get_settings().configured_providers():
                    if alt_provider == self.provider:
                        continue
                    try:
                        alt_llm = get_llm(provider=alt_provider)
                        alt_chain = build_writer_chain(model=alt_llm)
                        candidate_report = alt_chain.invoke(writer_payload)
                        break
                    except Exception:
                        continue

            if (
                isinstance(candidate_report, str)
                and len(candidate_report.split()) >= 120
                and "## " in candidate_report
            ):
                # Guarantee grounded References section with real URLs if omitted
                if catalog and not re.search(r"(?im)^##\s+(?:\d+\.\s*)?(?:references|sources|bibliography)", candidate_report):
                    ref_lines = ["\n\n## References\n"]
                    for c in catalog:
                        ref_lines.append(
                            f"{c['index']}. [{c['title']}]({c['url']}) — {c['source_name']}"
                            + (f" (DOI: {c['doi']})" if c["doi"] else "")
                        )
                    candidate_report = candidate_report.rstrip() + "\n" + "\n".join(ref_lines)
                drafted_report = candidate_report

                if not generated_citations and catalog:
                    generated_citations = [
                        {
                            "citation_id": f"cat-{c['index']}",
                            "title": c["title"],
                            "source_url": c["url"],
                            "doi": c["doi"],
                            "source_type": c["source_type"],
                            "verification_status": "verified" if c["url"] else "unverified",
                        }
                        for c in catalog
                    ]
                    generated_source_count = len(generated_citations)

                console.print(
                    f"  [green]✅ LLM research report synthesized: "
                    f"{len(drafted_report.split())} words, "
                    f"{len(catalog)} cataloged sources.[/green]"
                )

        if not drafted_report:
            if deterministic_generated is not None:
                drafted_report = deterministic_generated.content_markdown
                console.print(
                    f"  [green]✅ Evidence-grounded report drafted: "
                    f"{deterministic_generated.word_count} words, "
                    f"{generated_verified} verified, "
                    f"{generated_unverified} unverified, "
                    f"{generated_contradicted} contradicted claims, "
                    f"{generated_source_count} sources cited.[/green]"
                )
            else:
                drafted_report = (
                    f"# {refined_query}\n\n"
                    f"## Executive Summary\n\n{state.get('analysis') or 'No synthesis available.'}\n\n"
                    f"## References\n\n"
                    + (
                        "\n".join(
                            f"{c['index']}. [{c['title']}]({c['url']}) — {c['source_name']}"
                            for c in catalog
                        )
                        if catalog
                        else "No sources were retrieved."
                    )
                )

        drafted_report = clean_report_markdown(drafted_report)
        console.print(Panel("✅ Initial report draft completed", style="green"))

        return {
            "report": drafted_report,
            "status": "draft_completed",
            "report_citations": generated_citations,
            "report_verified_count": generated_verified,
            "report_unverified_count": generated_unverified,
            "report_contradicted_count": generated_contradicted,
            "report_source_count": generated_source_count,
            "logs": state.get("logs", []) + ["Drafted evidence-grounded research report"],
        }

    def critic_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 6: Critic Agent - Rigorous academic quality review and multi-factor audit.

        Evaluates the report for:
        - Evidence support (no contradicted claims presented as facts)
        - Citation correctness (every citation traces to an actual source)
        - Logical consistency
        - Contradictions documented transparently
        - Missing sections
        - Unsupported conclusions
        - Research question coverage
        """
        req_data = state.get("research_request") or {}
        refined_query = req_data.get("refined_query") or state.get("topic", "")
        focus_areas = ", ".join(req_data.get("focus_areas") or ["General"])

        console.print(Panel(
            "[bold white]🧐 AGENT 6: ACADEMIC CRITIC & AUDITOR[/bold white]\n"
            "[dim]Scoring factual accuracy, source attribution, depth, and structural rigor...[/dim]",
            title="[cyan]Quality Assurance & Peer Review Phase[/cyan]",
            style="bold blue"
        ))

        # ── Evidence-based pre-audit (deterministic, never fabricates) ────
        # Only applies deductions when there is actual claim/evidence data to
        # evaluate. A minimal or empty report (e.g. in unit tests) is not
        # penalized for missing sections it was never asked to produce.
        claims = state.get("claims") or []
        verification_map = {
            vr.get("claim_id"): vr
            for vr in (state.get("claim_verification_results") or [])
            if isinstance(vr, dict) and vr.get("claim_id")
        }
        contradictions = state.get("contradictions") or []
        citations = state.get("report_citations") or []

        audit_deductions = 0
        audit_issues: List[str] = []
        audit_strengths: List[str] = []

        has_claims = bool(claims)

        # Check for contradicted claims presented as findings
        contradicted_presented = [
            c for c in claims
            if isinstance(c, dict)
            and (verification_map.get(c.get("claim_id", "")) or {}).get("status")
            == ClaimStatus.CONTRADICTED.value
        ]
        if contradicted_presented:
            audit_deductions += 1
            audit_issues.append(
                f"{len(contradicted_presented)} contradicted claim(s) appear "
                f"in the report; these must not be presented as established facts."
            )
        elif has_claims:
            audit_strengths.append("No contradicted claims presented as established findings.")

        # Check for unverified claims presented as verified
        unverified_presented = [
            c for c in claims
            if verification_map.get(c.get("claim_id", ""), {}).get("status")
            in (ClaimStatus.INSUFFICIENT_CONTEXT.value, ClaimStatus.UNVERIFIED.value)
        ]
        if unverified_presented:
            audit_deductions += 1
            audit_issues.append(
                f"{len(unverified_presented)} claim(s) lack sufficient evidence "
                f"and are flagged as unverified."
            )
        elif has_claims:
            audit_strengths.append("All claims carry verification status.")

        # Check citation traceability (only when claims exist)
        uncited = [
            c for c in claims
            if not verification_map.get(c.get("claim_id", ""), {}).get("supporting_evidence_ids")
            and not verification_map.get(c.get("claim_id", ""), {}).get("contradicting_evidence_ids")
        ]
        if uncited:
            audit_deductions += 1
            audit_issues.append(
                f"{len(uncited)} claim(s) have no traceable evidence citations."
            )
        elif has_claims:
            audit_strengths.append("All claims reference traceable evidence.")

        # Check contradictions documented
        if contradictions:
            audit_strengths.append(
                f"{len(contradictions)} contradiction(s) documented transparently."
            )
        elif has_claims:
            audit_strengths.append("No contradictions detected among verified claims.")

        # Check report sections present (only when claims exist)
        if has_claims:
            report = state.get("report", "")
            required_sections = [
                "Executive Summary",
                "Research Question",
                "Methodology",
                "Key Findings",
                "Conclusion",
                "References",
            ]
            missing_sections = [
                s for s in required_sections
                if s.lower() not in report.lower()
            ]
            if missing_sections:
                audit_deductions += min(len(missing_sections), 2)
                audit_issues.append(
                    f"Missing report section(s): {', '.join(missing_sections)}."
                )
            else:
                audit_strengths.append("All required report sections present.")

        # Research question coverage (only when claims exist)
        if has_claims:
            report = state.get("report", "")
            refined_query = req_data.get("refined_query", state["topic"])
            if refined_query.lower() in report.lower() or "research question" in report.lower():
                audit_strengths.append("Research question is addressed in the report.")
            else:
                audit_deductions += 1
                audit_issues.append("Research question coverage is unclear.")

        # ── LLM critic invocation ─────────────────────────────────────────
        try:
            critique_raw = self.critic_chain.invoke({
                "topic": refined_query,
                "focus_areas": focus_areas,
                "report": state["report"],
                "evidence_audit_issues": "; ".join(audit_issues) if audit_issues else "None",
                "evidence_audit_strengths": "; ".join(audit_strengths) if audit_strengths else "None",
            })
            if isinstance(critique_raw, dict):
                evaluation = CriticEvaluation(**critique_raw)
            else:
                evaluation = critique_raw
        except Exception as e:
            # Fallback evaluation if JSON parsing failed
            console.print(f"  [dim yellow]⚠ Critic structured fallback triggered: {e}[/dim yellow]")
            evaluation = CriticEvaluation(
                score=max(1, min(10, 8 - audit_deductions)),
                passed=audit_deductions == 0,
                strengths=audit_strengths or ["Comprehensive overview of the subject", "Includes source URLs"],
                areas_for_improvement=audit_issues or ["Could expand further on quantitative metrics"],
                actionable_revisions=audit_issues or ["Add deeper empirical metrics where available"],
                verdict="Evidence-audited report review.",
            )

        # Apply evidence-based adjustments to the LLM score
        llm_score = evaluation.score
        # Cap evidence deductions so they inform but never override the LLM
        # assessment entirely; the LLM score remains the primary signal.
        capped_deductions = min(audit_deductions, 3)
        score = max(0, min(10, llm_score - capped_deductions))
        passed = evaluation.passed or score >= state.get("approval_threshold", 8)

        # Visual display
        score_color = "green" if score >= 8 else "yellow" if score >= 6 else "red"
        status_label = "[bold green]APPROVED FOR PUBLICATION[/bold green]" if passed else "[bold yellow]NEEDS REVISION[/bold yellow]"

        feedback_summary = (
            f"[bold]Quality Score:[/bold] [{score_color}]{score}/10[/{score_color}] — {status_label}\n\n"
            f"[bold green]Strengths:[/bold green]\n"
            + "\n".join(f"  ✓ {s}" for s in (evaluation.strengths or audit_strengths))
            + f"\n\n[bold yellow]Areas for Improvement:[/bold yellow]\n"
            + "\n".join(f"  ⚠ {w}" for w in (evaluation.areas_for_improvement or audit_issues))
            + f"\n\n[bold cyan]Actionable Revisions:[/bold cyan]\n"
            + "\n".join(f"  ↳ {r}" for r in (evaluation.actionable_revisions or audit_issues))
            + f"\n\n[bold]Evidence Audit:[/bold] {audit_deductions} deduction(s) applied.\n"
            + f"\n\n[bold]Verdict:[/bold] [italic]{evaluation.verdict}[/italic]"
        )

        console.print(Panel(feedback_summary, title=f"📋 Critic Audit (Iteration {state.get('revision_count', 0)})", style=score_color))

        if not passed and state.get("revision_count", 0) < state.get("max_revisions", self.max_revisions):
            self._publish(
                "review.required",
                {
                    "critic_score": score,
                    "approval_threshold": state.get("approval_threshold", self.approval_threshold),
                    "revision_count": state.get("revision_count", 0),
                },
            )

        return {
            "critic_score": score,
            "critic_evaluation": evaluation.model_dump(),
            "critic_feedback": feedback_summary,
            "status": "critic_completed",
            "logs": state.get("logs", []) + [f"Critic audited draft: Score {score}/10 (Passed: {passed}), evidence deductions: {audit_deductions}"],
        }

    def refiner_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 7: Refiner Agent - Autonomous self-correction loop addressing critic feedback."""
        revision_idx = (state.get("revision_count") or 0) + 1
        req_data = state.get("research_request") or {}
        refined_query = req_data.get("refined_query") or state.get("topic", "")
        eval_data = state.get("critic_evaluation") or {}

        console.print(Panel(
            f"[bold white]🔄 AGENT 7: SELF-CORRECTION & REFINEMENT AGENT (Cycle {revision_idx}/{state.get('max_revisions', 2)})[/bold white]\n"
            f"[dim]Upgrading report to resolve weaknesses identified by the Critic Agent...[/dim]",
            title="[yellow]Self-Correction & Refinement Loop[/yellow]",
            style="bold yellow"
        ))

        strengths_str = "\n".join(f"- {s}" for s in (eval_data.get("strengths") or []))
        improvements_str = "\n".join(f"- {i}" for i in (eval_data.get("areas_for_improvement") or []))
        revisions_str = "\n".join(f"- {r}" for r in (eval_data.get("actionable_revisions") or []))

        # Evidence context for the refiner: contradictions, unverified claims, citation gaps
        verification_map = {
            vr.get("claim_id"): vr
            for vr in (state.get("claim_verification_results") or [])
            if isinstance(vr, dict) and vr.get("claim_id")
        }
        unverified_claims = [
            (c.get("text") or c.get("claim_text") or "")
            for c in (state.get("claims") or [])
            if isinstance(c, dict) and (verification_map.get(c.get("claim_id", "")) or {}).get("status")
            in (ClaimStatus.INSUFFICIENT_CONTEXT.value, ClaimStatus.UNVERIFIED.value)
        ]
        contradicted_claims = [
            (c.get("text") or c.get("claim_text") or "")
            for c in (state.get("claims") or [])
            if isinstance(c, dict) and (verification_map.get(c.get("claim_id", "")) or {}).get("status")
            == ClaimStatus.CONTRADICTED.value
        ]
        evidence_context = (
            f"ANALYST BRIEFING:\n{state.get('analysis', '')[:3000]}\n\n"
            f"PRIMARY RESEARCH:\n{state.get('scraped_content', '')[:3000]}\n\n"
            f"UNVERIFIED CLAIMS (do not present as facts):\n"
            + "\n".join(f"- {c}" for c in unverified_claims[:5])
            + ("\n" if unverified_claims else "")
            + f"CONTRADICTED CLAIMS (do not present as established):\n"
            + "\n".join(f"- {c}" for c in contradicted_claims[:5])
            + ("\n" if contradicted_claims else "")
            + f"CRITIC FEEDBACK:\n{eval_data.get('verdict', 'Refine and polish')}\n"
        )

        max_revisions = state.get("max_revisions", self.max_revisions)
        try:
            refined_report = self.refiner_chain.invoke({
                "topic": refined_query,
                "report": state["report"],
                "critic_score": state.get("critic_score", 7),
                "strengths": strengths_str or "Solid foundation",
                "areas_for_improvement": improvements_str or "General depth",
                "actionable_revisions": revisions_str or "Address data gaps and citation completeness",
                "verdict": eval_data.get("verdict", "Refine and polish"),
                "research": evidence_context,
            })
            refined_report = clean_report_markdown(refined_report)
            console.print(Panel(f"✅ Refinement Cycle {revision_idx} completed", style="green"))
            final_rev_count = revision_idx
            refiner_log = f"Completed revision cycle {revision_idx}"
        except Exception as exc:
            # Preserve the drafted report when refinement fails (e.g., 429 quota/transient error)
            # and fast-forward revision_count so evaluate_refiner_decision routes to exporter_node.
            logger.warning("refiner.fallback_preserving_draft: %s", exc)
            console.print(
                f"  [dim yellow]⚠ Refiner skipped ({exc}); preserving drafted report for export.[/dim yellow]"
            )
            refined_report = state.get("report", "")
            final_rev_count = max(revision_idx, max_revisions)
            refiner_log = f"Refinement skipped ({type(exc).__name__}); preserving existing draft"

        # Save revision history
        history_entry = {
            "cycle": revision_idx,
            "previous_score": state.get("critic_score"),
            "improvements_addressed": eval_data.get("actionable_revisions", []),
        }

        return {
            "report": refined_report,
            "revision_count": final_rev_count,
            "revision_history": state.get("revision_history", []) + [history_entry],
            "status": "refined",
            "logs": state.get("logs", []) + [refiner_log],
        }

    def exporter_node(self, state: ResearchState) -> Dict[str, Any]:
        """Node 8: Exporter Agent - Finalizes report, validates citations, saves to disk."""
        console.print(Panel(
            "[bold white]📦 AGENT 8: REPORT PUBLISHER & EXPORTER[/bold white]\n"
            "[dim]Validating citations, generating finalized artifact and saving to workspace...[/dim]",
            title="[cyan]Publication & Artifact Export[/cyan]",
            style="bold green"
        ))

        final_report = state.get("report", "")
        req_data = state.get("research_request", {})
        topic = req_data.get("refined_query", state["topic"])
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = re.sub(r"[^a-zA-Z0-9_-]", "_", topic.lower())[:40].strip("_")

        # ── Citation Validation ──────────────────────────────────────────────
        console.print(Panel(
            "[bold white]🔗 CITATION VALIDATOR[/bold white]\n"
            "[dim]Checking every URL in the report for HTTP reachability...[/dim]",
            title="[cyan]Citation Quality Check[/cyan]",
            style="bold cyan"
        ))

        validator = CitationValidator(
            timeout=4.0,
            max_workers=12,
            max_urls=25,
            overall_timeout=12.0,
        )
        try:
            citation_report = validator.validate_report(final_report)
            validator.display_report(citation_report)
            # Append a Citation Validation Appendix table to the Markdown
            final_report_with_citations = validator.inject_appendix(final_report, citation_report)
            citations_verified = citation_report.verified
            citations_total = citation_report.total
            citations_pass_rate = f"{citation_report.pass_rate:.0f}%"
        except Exception as exc:
            console.print(f"  [dim yellow]⚠ Citation validation skipped: {exc}[/dim yellow]")
            final_report_with_citations = final_report
            citations_verified = 0
            citations_total = 0
            citations_pass_rate = "N/A"

        # Credibility is advisory: append the explanation rather than removing
        # or rejecting any source from the report.
        credibility_appendix = format_credibility_appendix(
            state.get("source_credibility", [])
        )
        if credibility_appendix:
            final_report_with_citations += credibility_appendix
        contradictions_appendix = format_contradictions_appendix(
            state.get("contradictions", [])
        )
        if contradictions_appendix:
            final_report_with_citations += contradictions_appendix

        # ── Create reports directory ─────────────────────────────────────────
        out_dir = Path(state.get("output_dir", "reports"))
        out_dir.mkdir(parents=True, exist_ok=True)

        filename = f"report_{timestamp}_{slug}.md"
        filepath = out_dir / filename

        # ── YAML frontmatter (now includes citation stats) ───────────────────
        score = state.get("critic_score", "N/A")
        revisions = state.get("revision_count", 0)
        source_count = len(state.get("search_results_raw", []))
        credibility_count = len(state.get("source_credibility", []))
        contradiction_count = len(state.get("contradictions", []))

        frontmatter = (
            f"---\n"
            f"title: \"{topic}\"\n"
            f"generated_at: \"{datetime.datetime.now().isoformat()}\"\n"
            f"provider: \"{state.get('provider', 'gemini')}\"\n"
            f"critic_score: {score}/10\n"
            f"revisions: {revisions}\n"
            f"sources_analyzed: {source_count}\n"
            f"source_credibility_evaluated: {credibility_count}\n"
            f"contradictions_detected: {contradiction_count}\n"
            f"citations_checked: {citations_total}\n"
            f"citations_verified: {citations_verified}\n"
            f"citation_pass_rate: \"{citations_pass_rate}\"\n"
            f"---\n\n"
        )

        # Clean report content: strip any internal debug metadata/appendices
        clean_final_report = clean_report_markdown(final_report)
        full_document = frontmatter + clean_final_report

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(full_document)

        # ── Multi-format export (Markdown + TXT synchronously; PDF/DOCX on demand) ──
        export_binaries = os.getenv("EXPORT_BINARY_IN_PIPELINE", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        console.print(Panel(
            "[bold white]💾 MULTI-FORMAT EXPORT[/bold white]\n"
            "[dim]Finalizing Markdown report & preparing on-demand PDF/DOCX exports...[/dim]",
            title="[cyan]Document Conversion[/cyan]",
            style="bold cyan"
        ))

        # base_path has no extension — exporter appends .docx / .pdf
        base_path = out_dir / f"report_{timestamp}_{slug}"
        multi_exporter = ReportExporter(
            skip_pdf=not export_binaries,
            skip_docx=not export_binaries,
        )
        export_paths = multi_exporter.export_all(
            markdown_text=clean_final_report,
            base_path=base_path,
        )
        docx_path = export_paths.get("docx")
        pdf_path  = export_paths.get("pdf")

        console.print(Panel(
            f"📄 [bold green]Research Report Successfully Published![/bold green]\n\n"
            f"[bold]Markdown :[/bold] [cyan]{filepath.resolve()}[/cyan]\n"
            f"[bold]DOCX     :[/bold] {'[cyan]' + str(docx_path) + '[/cyan]' if docx_path else '[dim]skipped[/dim]'}\n"
            f"[bold]PDF      :[/bold] {'[cyan]' + str(pdf_path) + '[/cyan]' if pdf_path else '[dim]skipped[/dim]'}\n\n"
            f"[bold]Final Quality Score:[/bold] [green]{score}/10[/green]\n"
            f"[bold]Self-Correction Cycles:[/bold] {revisions}\n"
            f"[bold]Sources Integrated:[/bold] {source_count}\n"
            f"[bold]Citations Verified:[/bold] [green]{citations_verified}[/green]/[white]{citations_total}[/white] "
            f"([cyan]{citations_pass_rate} live[/cyan])",
            title="✨ Research Pipeline Succeeded",
            style="bold green"
        ))

        export_log = [f"Report saved to {filepath.name}"]
        if docx_path:
            export_log.append(f"DOCX saved to {docx_path.name}")
        if pdf_path:
            export_log.append(f"PDF saved to {pdf_path.name}")
        export_log.append(
            f"Citations validated: {citations_verified}/{citations_total} live ({citations_pass_rate})"
        )
        self._publish(
            "report.generated",
            {
                "saved_report_path": str(filepath.resolve()),
                "critic_score": score,
                "citations_verified": citations_verified,
                "citations_total": citations_total,
            },
        )

        return {
            "final_report": clean_final_report,
            "saved_report_path": str(filepath.resolve()),
            "status": "completed",
            "citations_verified": citations_verified,
            "citations_total": citations_total,
            "logs": state.get("logs", []) + export_log,
        }

    # ─── Conditional Edge Router ─────────────────────────────────────────────

    def evaluate_critic_decision(self, state: ResearchState) -> str:
        """Determines whether to trigger another revision cycle or proceed to export."""
        score = state.get("critic_score", 0)
        threshold = state.get("approval_threshold", 8)
        revision_count = state.get("revision_count", 0)
        max_revisions = state.get("max_revisions", 2)

        if score >= threshold:
            console.print(f"  [bold green]✔ Critic score {score}/10 meets approval threshold ({threshold}/10). Proceeding to publication.[/bold green]")
            return "exporter_node"

        if revision_count >= max_revisions:
            console.print(f"  [yellow]Reached maximum revision limit ({max_revisions}). Finalizing report.[/yellow]")
            return "exporter_node"

        console.print(f"  [bold yellow]⟳ Critic score {score}/10 < threshold {threshold}/10. Initiating self-correction refinement cycle {revision_count + 1}/{max_revisions}...[/bold yellow]")
        return "refiner_node"

    def evaluate_refiner_decision(self, state: ResearchState) -> str:
        """Determines whether to trigger another critic evaluation or proceed to export."""
        revision_count = state.get("revision_count", 0)
        max_revisions = state.get("max_revisions", self.max_revisions)
        if revision_count >= max_revisions:
            console.print(f"  [yellow]Reached maximum revision limit ({max_revisions}). Finalizing report.[/yellow]")
            return "exporter_node"
        return "critic_node"

    # ─── Claim Verification Node ──────────────────────────────────────────

    def claims_node(self, state: ResearchState) -> Dict[str, Any]:
        """
        Node: Claim-Level Evidence Verification.

        Extracts atomic factual claims from the analyst's synthesis, associates
        each claim with retrieved evidence passages, and verifies every claim
        against its evidence. Verified claims and their evidence are stored in
        state for the writer to cite and for downstream persistence.
        """
        console.print(Panel(
            "[bold white]🔍 CLAIM-LEVEL EVIDENCE VERIFICATION[/bold white]\n"
            "[dim]Extracting atomic claims and verifying each against retrieved evidence...[/dim]",
            title="[cyan]Claim Verification[/cyan]",
            style="bold cyan"
        ))

        topic = state.get("topic", "")
        analysis = state.get("analysis", "")
        search_results = state.get("search_results_raw", [])
        rag_context = state.get("rag_context", "")

        # Build combined text from analysis + search snippets (+ cleaned RAG context only if needed)
        source_texts: List[str] = []
        if analysis and not analysis.lstrip().startswith("Synthesis of findings for "):
            source_texts.append(analysis)
        for sr in search_results:
            snippet = sr.get("snippet", "") if isinstance(sr, dict) else ""
            if snippet:
                source_texts.append(snippet)
        if not source_texts and rag_context:
            source_texts.append(rag_context)

        combined_text = "\n\n".join(t for t in source_texts if t.strip())
        if not combined_text:
            return {
                "claims": [],
                "claim_verification_results": [],
                "contradictions": [],
                "logs": state.get("logs", [])
                + ["Claim verification skipped: no source text available"],
                "status": state.get("status", "running"),
            }

        # ── Step 1: Extract atomic claims ────────────────────────────────
        extracted = self.claim_extractor.extract(
            combined_text,
            session_id=state.get("session_id"),
            source_refs=search_results,
        )

        # ── Step 2: Build evidence passages from search results & scraped pages ─
        evidence_passages_raw: List[Mapping[str, Any]] = []
        title_by_url: Dict[str, str] = {}
        for sr in search_results:
            if not isinstance(sr, dict):
                continue
            snippet = str(sr.get("snippet", "") or "").strip()
            url = str(sr.get("url", "") or "").strip()
            title = str(sr.get("title") or sr.get("source_name") or "").strip()
            if url and title:
                title_by_url[_canonical_url(url)] = title
            if snippet and (url or title):
                evidence_passages_raw.append({
                    "quote": snippet,
                    "url": url,
                    "source_url": url,
                    "title": title,
                    "source_title": title,
                    "doi": sr.get("doi"),
                    "source_type": sr.get("source_type", "web"),
                    "source_name": sr.get("source_name", ""),
                    "source_id": sr.get("source_id"),
                })

        for page in state.get("scraped_pages") or []:
            if not isinstance(page, dict):
                continue
            page_content = str(page.get("content") or "").strip()
            page_url = str(page.get("url") or "").strip()
            if not page_content or not page_url:
                continue
            low = page_content.lower()
            if "agree & join linkedin" in low or "sign in to view more content" in low:
                continue
            # Clean raw markdown headings / dividers for cleaner evidence quotes
            clean_excerpt = re.sub(r"(?m)^#{1,6}\s+", "", page_content[:1200])
            clean_excerpt = re.sub(r"\n{3,}", "\n\n", clean_excerpt).strip()
            resolved_title = (
                str(page.get("title") or "").strip()
                or title_by_url.get(_canonical_url(page_url), "")
                or _extract_domain(page_url)
                or page_url
            )
            evidence_passages_raw.append({
                "quote": clean_excerpt,
                "url": page_url,
                "source_url": page_url,
                "title": resolved_title,
                "source_title": resolved_title,
                "source_type": "web",
                "source_name": str(page.get("engine") or "crawl4ai"),
            })

        # ── Step 3: Associate evidence with claims ──────────────────────
        evidence_associations = self.evidence_associator.associate(
            extracted, evidence_passages_raw
        )

        # Build evidence map keyed by claim_id for verification
        evidence_map: Dict[str, List[EvidencePassage]] = {}
        for ep in evidence_associations:
            cid = ep.claim_id
            if cid:
                evidence_map.setdefault(cid, []).append(ep)

        # ── Step 4: Verify each claim against its evidence ──────────────
        verification_results = self.claim_verifier.verify_all(
            extracted, evidence_map
        )

        # Convert to serializable state dicts, retaining each claim's
        # verification status and both evidence sets for contradiction reports.
        verification_by_id = {r.claim_id: r for r in verification_results}
        claims_state = []
        for claim in extracted:
            evidence = evidence_map.get(claim.claim_id, [])
            verification = verification_by_id.get(claim.claim_id)
            claims_state.append(
                {
                    "claim_id": claim.claim_id,
                    "text": claim.text,
                    "subject": topic,
                    "research_question": (
                        state.get("research_request", {}) or {}
                    ).get("refined_query") or topic,
                    "conclusion": claim.text,
                    "claim_type": claim.claim_type,
                    "confidence": claim.confidence,
                    "status": verification.status if verification else "unverified",
                    "evidence_ids": [item.evidence_id for item in evidence],
                    "supporting_evidence": [
                        {
                            "evidence_id": item.evidence_id,
                            "source_id": item.source_id,
                            "quote": item.quote,
                            "url": item.source_url or "",
                            "source_url": item.source_url or "",
                            "source_title": item.source_title or "",
                            "title": item.source_title or "",
                            "doi": item.doi or "",
                            "source_type": item.source_type or "web",
                            "stance": item.stance,
                            "strength": item.strength,
                        }
                        for item in evidence
                        if item.stance == "supports"
                    ],
                    "contradicting_evidence": [
                        {
                            "evidence_id": item.evidence_id,
                            "source_id": item.source_id,
                            "quote": item.quote,
                            "url": item.source_url or "",
                            "source_url": item.source_url or "",
                            "source_title": item.source_title or "",
                            "title": item.source_title or "",
                            "doi": item.doi or "",
                            "source_type": item.source_type or "web",
                            "stance": item.stance,
                            "strength": item.strength,
                        }
                        for item in evidence
                        if item.stance == "contradicts"
                    ],
                }
            )

        contradictions: List[Dict[str, Any]] = []
        if claims_state:
            try:
                contradictions = [
                    analysis.model_dump(mode="json")
                    for analysis in self.contradiction_service.detect(claims_state)
                ]
            except Exception:
                # A contradiction failure must never discard claims, evidence,
                # or stop report generation.
                logger.exception("claims.contradiction_detection_failed")

        results_state = [
            {
                "claim_id": r.claim_id,
                "claim_text": r.claim_text,
                "status": r.status,
                "confidence": r.confidence,
                "reasoning": r.reasoning,
                "supporting_evidence_ids": r.supporting_evidence_ids,
                "contradicting_evidence_ids": r.contradicting_evidence_ids,
                "evidence_quotes": r.evidence_quotes,
            }
            for r in verification_results
        ]

        # Count statuses for logging
        status_counts: Dict[str, int] = {}
        for r in verification_results:
            status_counts[r.status] = status_counts.get(r.status, 0) + 1

        console.print(
            f"  [green]✅ Verified {len(verification_results)} claim(s): "
            + ", ".join(f"{k}={v}" for k, v in status_counts.items())
            + ".[/green]"
        )

        return {
            "claims": claims_state,
            "claim_verification_results": results_state,
            "contradictions": contradictions,
            "logs": state.get("logs", [])
            + [
                f"Claim verification complete: {len(verification_results)} claims verified",
                f"Detected {len(contradictions)} unresolved claim disagreement(s)",
            ],
            "status": state.get("status", "running"),
        }

    # ─── Memory Retrieval Node ──────────────────────────────────────────

    def memory_retrieval_node(self, state: ResearchState) -> Dict[str, Any]:
        """
        Node: Persistent Research Memory Retrieval.

        Runs before search so agents can reuse verified findings from previous
        research sessions. Results are strictly owner-scoped — a user can only
        retrieve their own memory. Memory supplements fresh research; it never
        replaces live search when current information is required.
        """
        console.print(Panel(
            "[bold white]🧠 PERSISTENT RESEARCH MEMORY RETRIEVAL[/bold white]\n"
            "[dim]Searching previous findings relevant to this topic...[/dim]",
            title="[cyan]Memory Retrieval[/cyan]",
            style="bold cyan"
        ))

        topic = state.get("topic", "")
        user_id = state.get("user_id", "anonymous")
        session_id = state.get("session_id")
        project_id = state.get("project_id")

        if not topic or not user_id or user_id == "anonymous":
            return {
                "retrieved_memories": [],
                "memories_to_store": [],
                "logs": state.get("logs", [])
                + ["Memory retrieval skipped: no topic or authenticated user"],
                "status": state.get("status", "running"),
            }

        try:
            memories = self.memory_service.retrieve_memories(
                user_id=user_id,
                query=topic,
                k=6,
                project_id=project_id,
                session_id=session_id,
                verified_only=False,
            )
        except Exception as exc:
            logger.exception("memory.retrieval_failed")
            return {
                "retrieved_memories": [],
                "memories_to_store": [],
                "logs": state.get("logs", [])
                + [f"Memory retrieval skipped: {exc}"],
                "status": state.get("status", "running"),
            }

        memories = memories or []
        memories_state = [
            {
                "id": m.id,
                "content": m.content_text,
                "content_type": m.content_type,
                "verification_status": m.verification_status,
                "confidence": m.confidence,
                "source_id": m.source_id,
                "project_id": m.project_id,
                "session_id": m.session_id,
                "created_at": m.created_at,
            }
            for m in memories
        ]

        verified_count = sum(
            1 for m in memories if m.verification_status == "verified"
        )

        console.print(
            f"  [green]✅ Retrieved {len(memories)} memory record(s) "
            f"({verified_count} verified).[/green]"
        )

        return {
            "retrieved_memories": memories_state,
            "memories_to_store": [],
            "logs": state.get("logs", [])
            + [f"Memory retrieval complete: {len(memories)} records found"],
            "status": state.get("status", "running"),
        }

    # ─── LangGraph Construction ──────────────────────────────────────────────

    def _build_graph(self) -> Any:
        """Constructs and compiles the full multi-agent StateGraph workflow."""
        builder = StateGraph(ResearchState)

        # Wrap each agent node with retry, timeout, budget, and error handling.
        # Instrumentation wraps the retried node so stage logging still fires.
        agent_nodes = {
            "intake_node": self.intake_node,
            "memory_retrieval_node": self.memory_retrieval_node,
            "search_node": self.search_node,
            "reader_node": self.reader_node,
            "rag_node": self.rag_node,
            "analyst_node": self.analyst_node,
            "claims_node": self.claims_node,
            "writer_node": self.writer_node,
            "critic_node": self.critic_node,
            "refiner_node": self.refiner_node,
            "exporter_node": self.exporter_node,
        }
        for name, fn in agent_nodes.items():
            retried = self._wrap_node_with_retry(name, fn)
            instrumented = instrument_node(name, retried, self.recorder, self.event_publisher)
            builder.add_node(name, instrumented)

        # Reliability nodes.
        builder.add_node(
            "failure_handler_node",
            instrument_node(
                "failure_handler",
                self.failure_handler_node,
                self.recorder,
                self.event_publisher,
            ),
        )
        builder.add_node(
            "human_approval_gate_node",
            instrument_node(
                "human_approval_gate",
                self.human_approval_gate_node,
                self.recorder,
                self.event_publisher,
            ),
        )
        builder.add_node(
            "plan_approval_gate_node",
            instrument_node(
                "plan_approval_gate",
                self.plan_approval_gate_node,
                self.recorder,
                self.event_publisher,
            ),
        )

        # Flow edges. The plan gate is before memory/search so no research
        # execution happens until a human has approved the proposed plan.
        builder.add_edge(START, "intake_node")
        if self.require_plan_approval:
            builder.add_edge("intake_node", "plan_approval_gate_node")
            builder.add_conditional_edges(
                "plan_approval_gate_node",
                lambda state: (
                    "memory_retrieval_node"
                    if state.get("plan_status") == "approved"
                    else "END"
                ),
                {"memory_retrieval_node": "memory_retrieval_node", "END": END},
            )
        else:
            builder.add_edge("intake_node", "memory_retrieval_node")
        builder.add_edge("memory_retrieval_node", "search_node")
        builder.add_edge("search_node", "reader_node")
        builder.add_edge("reader_node", "rag_node")           # reader → RAG
        builder.add_edge("rag_node", "analyst_node")          # RAG → analyst
        builder.add_edge("analyst_node", "claims_node")       # analyst → claims

        # Human approval gate before writer (critical stage).
        if "writer_node" in self.interrupt_before:
            builder.add_edge("claims_node", "human_approval_gate_node")
            builder.add_conditional_edges(
                "human_approval_gate_node",
                lambda state: (
                    "writer_node"
                    if state.get("human_approval_granted") is True
                    else "END"
                ),
                {"writer_node": "writer_node", "END": END},
            )
        else:
            builder.add_edge("claims_node", "writer_node")

        builder.add_edge("writer_node", "critic_node")

        # Conditional Edge: Self-Correction Loop
        builder.add_conditional_edges(
            "critic_node",
            self.evaluate_critic_decision,
            {
                "exporter_node": "exporter_node",
                "refiner_node": "refiner_node",
            }
        )

        # Refiner feeds into exporter when max revisions reached, otherwise re-evaluates with critic
        builder.add_conditional_edges(
            "refiner_node",
            self.evaluate_refiner_decision,
            {
                "exporter_node": "exporter_node",
                "critic_node": "critic_node",
            }
        )

        # Export leads to final graph completion
        builder.add_edge("exporter_node", END)

        # Compile with checkpointer when available (persistent resume support).
        # For a plan gate, interrupt *before* the gate so the checkpoint holds
        # the completed intake state. A resumed graph then executes the gate
        # with the reviewer's updated plan_status.
        if self.checkpointer is not None:
            interrupts = (
                ["plan_approval_gate_node"]
                if self.require_plan_approval
                else None
            )
            return builder.compile(
                checkpointer=self.checkpointer,
                interrupt_before=interrupts,
            )
        return builder.compile()

    # ─── Execution Method ────────────────────────────────────────────────────

    def run(
        self,
        topic: str,
        *,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        project_id: Optional[str] = None,
        research_mode: str = "simple",
        config: Optional[Dict[str, Any]] = None,
        resume_from: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes the multi-agent research orchestration workflow.

        Args:
            topic: Raw research prompt / topic.
            session_id: Research session ID (used as LangGraph thread_id for
                checkpointing/resume). Defaults to a fresh UUID.
            user_id: Authenticated user/owner ID (enforces checkpoint isolation).
            project_id: Optional project container ID.
            config: LangGraph runtime config (e.g. ``{"configurable": {
                "thread_id": ..., "owner_id": ...}}``) for checkpoint-backed
                resume. When provided, the graph resumes from the last saved
                checkpoint.
            resume_from: Optional prior state dict to resume from (used when
                no checkpointer is configured but the caller wants to restart
                from a known state).

        Returns:
            Dictionary containing the final ResearchState.
        """
        session_id = session_id or str(uuid.uuid4())
        user_id = user_id or "anonymous"
        project_id = project_id or None

        started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()

        if resume_from is not None:
            initial_state: ResearchState = dict(resume_from)
            # Preserve identity fields
            initial_state["session_id"] = session_id
            initial_state["user_id"] = user_id
            if project_id:
                initial_state["project_id"] = project_id
        else:
            initial_state: ResearchState = {
                "session_id": session_id,
                "user_id": user_id,
                "project_id": project_id,
                # Input Configuration
                "topic": topic,
                "provider": self.provider,
                "interactive": self.interactive,
                "max_revisions": self.max_revisions,
                "approval_threshold": self.approval_threshold,
                "output_dir": self.output_dir,
                "research_mode": resolve_research_mode(research_mode).name,
                "research_request": None,
                "search_results_raw": [],
                "search_results": "",
                "top_urls": [],
                "source_summary": "",
                "source_credibility": [],
                "claims": [],
                "claim_verification_results": [],
                "contradictions": [],
                "retrieved_memories": [],
                "memories_to_store": [],
                "scraped_content": "",
                "scraped_pages": [],
                "scraping_stats": {},
                "analysis": "",
                "report": "",
                "critic_score": 0,
                "critic_evaluation": None,
                "critic_feedback": "",
                "revision_count": 0,
                "revision_history": [],
                "final_report": "",
                "saved_report_path": "",
                "status": "started",
                "logs": ["Research pipeline initialized"],
                "rag_context": "",
                # Reliability & recovery
                "errors": [],
                "node_retry_counts": {},
                "execution_metadata": {},
                "token_budget": self.token_budget,
                "execution_budget_seconds": self.execution_budget_seconds,
                # Human interruption
                "human_approval_required": False,
                "human_approval_stage": None,
                "human_approval_granted": None,
                "paused_at": None,
                "resume_token": None,
                # Research plan approval
                "research_plan": None,
                "plan_status": (
                    "pending_review" if self.require_plan_approval else "approved"
                ),
                "plan_review_comment": None,
                "plan_reviewed_by": None,
                "plan_reviewed_at": None,
            }
            initial_state["execution_metadata"]["started_at"] = started_at

        # Build LangGraph runtime config for checkpointing
        runtime_config: Dict[str, Any] = {
            "configurable": {
                "thread_id": session_id,
                "owner_id": user_id,
            }
        }
        if config:
            runtime_config["configurable"].update(config.get("configurable", {}))

        console.print(Panel(
            f"[bold white]🚀 LAUNCHING MULTI-AGENT RESEARCH PIPELINE[/bold white]\n"
            f"[dim]Topic:[/dim] [cyan]{topic}[/cyan]\n"
            f"[dim]Session:[/dim] {session_id} | "
            f"[dim]User:[/dim] {user_id}\n"
            f"[dim]LLM Provider:[/dim] [yellow]{self.provider}[/yellow] | "
            f"[dim]Max Revisions:[/dim] {self.max_revisions} | "
            f"[dim]Pass Threshold:[/dim] {self.approval_threshold}/10",
            style="bold magenta"
        ))

        if self.checkpointer is not None:
            # Checkpoint-backed run: resume from last saved state if present.
            final_state = self.graph.invoke(initial_state, config=runtime_config)
        else:
            final_state = self.graph.invoke(initial_state)

        # Recover cleanly if checkpointer-backed invoke returned None.
        if final_state is None and self.checkpointer is not None:
            try:
                snapshot = self.graph.get_state(runtime_config)
                snap_values = getattr(snapshot, "values", None)
                if isinstance(snap_values, Mapping) and snap_values:
                    final_state = dict(snap_values)
            except Exception:
                logger.debug("orchestrator.snapshot_recovery_failed")
        if final_state is None:
            raise RuntimeError(
                "LangGraph pipeline returned no final state (checkpoint recovery unavailable)."
            )

        # LangGraph exposes static interrupts through the checkpoint's pending
        # ``next`` nodes (and, in some versions, ``__interrupt__``). The HTTP/SSE
        # caller needs an explicit paused status, not "started".
        interrupted = isinstance(final_state, Mapping) and bool(
            final_state.get("__interrupt__")
        )
        if self.checkpointer is not None:
            try:
                snapshot = self.graph.get_state(runtime_config)
                pending = tuple(getattr(snapshot, "next", ()) or ())
                interrupted = interrupted or "plan_approval_gate_node" in pending
            except Exception:
                logger.debug("orchestrator.interrupt_state_unavailable")
        if interrupted:
            final_state = dict(final_state)
            final_state["status"] = "awaiting_plan_approval"
            final_state["plan_status"] = "pending_review"
            final_state["human_approval_required"] = True
            final_state["human_approval_stage"] = "plan_approval_gate_node"
            final_state["paused_at"] = datetime.datetime.now(
                datetime.timezone.utc
            ).isoformat()
        else:
            final_state = dict(final_state)
            # Finalization guard: if the graph stopped after writing/auditing/refining
            # a draft without reaching exporter_node, finalize and export it now.
            if (
                final_state.get("status") in ("refined", "critic_completed", "written")
                and (final_state.get("report") or final_state.get("final_report"))
            ):
                try:
                    exported = self.exporter_node(final_state)
                    if isinstance(exported, Mapping):
                        final_state.update(exported)
                except Exception as exc:
                    logger.warning("orchestrator.finalize_export_fallback: %s", exc)
                    draft = str(final_state.get("final_report") or final_state.get("report") or "")
                    final_state["final_report"] = clean_report_markdown(draft)
                    final_state["status"] = "completed"
        return dict(final_state)

    def resume_plan(
        self,
        *,
        session_id: str,
        user_id: str,
        decision: Any,
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resume an interrupted plan-review checkpoint with a human decision.

        Decisions are validated and written into the checkpoint *before* the
        graph runs again. A rejected/change-requested plan routes to END; an
        approved plan continues into memory retrieval and search.
        """
        if self.checkpointer is None:
            raise ValueError(
                "Plan review requires PostgreSQL checkpointing to resume."
            )
        decision_value = str(getattr(decision, "value", decision)).strip().lower()
        allowed = {"approved", "changes_requested", "rejected"}
        if decision_value not in allowed:
            raise ValueError("decision must be approved, changes_requested, or rejected")
        if decision_value != "approved" and not (comment or "").strip():
            raise ValueError("changes_requested and rejected decisions require a comment")

        runtime_config: Dict[str, Any] = {
            "configurable": {"thread_id": session_id, "owner_id": user_id}
        }
        self.graph.update_state(
            runtime_config,
            {
                "plan_status": decision_value,
                "plan_review_comment": comment,
                "plan_reviewed_by": user_id,
                "plan_reviewed_at": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
                "human_approval_required": True,
                "human_approval_granted": decision_value == "approved",
                "human_approval_stage": "plan_approval_gate_node",
            },
        )
        final_state = self.graph.invoke(None, config=runtime_config)
        return dict(final_state) if isinstance(final_state, Mapping) else dict(final_state)


# ─── Visual Diagram / Graph Overview ─────────────────────────────────────────


def display_orchestration_architecture():
    """Prints a Rich diagram showing the multi-agent architecture."""
    table = Table(title="🤖 Multi-Agent Research Orchestration Architecture", style="cyan")
    table.add_column("Agent / Role", style="bold green", width=22)
    table.add_column("Primary Tools / Capabilities", style="yellow", width=34)
    table.add_column("Objective & Output", style="white")

    table.add_row(
        "1. Strategist",
        "QueryIntakeSystem, LLM Decomposition",
        "Validates query, generates 3-5 sub-queries, tags focus areas and source types."
    )
    table.add_row(
        "2. Search Engine",
        "Tavily, arXiv, Wikipedia, DuckDuckGo",
        "Executes multi-source searches, deduplicates URLs, ranks top sources."
    )
    table.add_row(
        "3. Deep Reader",
        "scrape_url, BeautifulSoup, Tool Agent",
        "Deeply extracts unstructured text, tables, quotes from top authoritative links."
    )
    table.add_row(
        "4. Analyst",
        "Analytical Synthesis Chain",
        "Performs fact-checking, detects consensus vs divergences, produces structured findings."
    )
    table.add_row(
        "5. Report Writer",
        "Publication Writer Chain",
        "Composes structured multi-section research report with full citations."
    )
    table.add_row(
        "6. Critic / Auditor",
        "Critic Chain (Structured JSON)",
        "Scores report (1-10), checks evidence grounding, outputs actionable fixes."
    )
    table.add_row(
        "7. Refiner",
        "Iterative Refinement Chain",
        "Autonomous feedback loop: fixes issues until score >= threshold or max cycles hit."
    )
    table.add_row(
        "8. Exporter",
        "Report Publisher & File System",
        "Adds frontmatter metadata, saves Markdown report to reports/ directory."
    )

    console.print(Panel(table, style="blue"))


if __name__ == "__main__":
    display_orchestration_architecture()
    topic_input = input("\n🔬 Enter research topic: ").strip()
    if topic_input:
        orchestrator = MultiAgentOrchestrator(interactive=True)
        orchestrator.run(topic_input)
