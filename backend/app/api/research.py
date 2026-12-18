"""Research endpoints: the multi-agent pipeline (SSE) and follow-up chat."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.errors import BadRequestError, EventStreamUnavailableError
from app.events import ResearchStreamService
from app.schemas.errors import ApiError
from app.schemas.requests import ChatRequest, ResearchRunRequest
from app.schemas.responses import ChatResponse
from app.security.dependencies import get_current_user
from app.services.chat_service import ChatService
from app.services.container import (
    get_chat_service,
    get_research_service,
    get_research_stream_service,
)
from app.services.research_service import ResearchService

router = APIRouter()


@router.post(
    "/research",
    tags=["Research"],
    summary="Start a research job and stream live progress via SSE",
    response_description=(
        "A text/event-stream of SSE events. Each event is a JSON object with "
        "keys: event, message, agent (optional), data (optional). The `data` "
        "payload of the `complete` event matches ResearchResponse."
    ),
    responses={
        200: {
            "description": "Server-Sent Events stream (`text/event-stream`).",
            "content": {
                "text/event-stream": {
                    "schema": {"$ref": "#/components/schemas/ResearchEvent"}
                }
            },
        },
        401: {"model": ApiError, "description": "Authentication required."},
        503: {
            "model": ApiError,
            "description": "Every configured LLM provider failed.",
        },
    },
)
async def run_research(
    request: ResearchRunRequest,
    current_user: dict = Depends(get_current_user),
    service: ResearchService = Depends(get_research_service),
) -> StreamingResponse:
    """Start a multi-agent research pipeline and stream progress as SSE."""
    user_id = str(current_user.get("user_id") or "").strip()
    return StreamingResponse(
        service.stream(request, user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",  # Disable Nginx buffering
            "Connection": "keep-alive",
        },
    )


@router.get(
    "/research/{research_id}/events",
    tags=["Research"],
    summary="Reconnectable SSE stream for a distributed research run",
    response_description=(
        "A text/event-stream of research events. Frames carry an SSE `id` equal to the "
        "event sequence number; reconnect with Last-Event-ID to replay missed events."
    ),
    responses={
        200: {"description": "Server-Sent Events stream (`text/event-stream`)."},
        401: {"model": ApiError, "description": "Authentication required."},
        404: {"model": ApiError, "description": "Research run not found."},
        503: {"model": ApiError, "description": "Event transport is unavailable."},
    },
)
async def stream_research_events(
    request: Request,
    research_id: str = Path(
        ..., pattern=r"^[a-zA-Z0-9_-]+$", description="Research id."
    ),
    last_event_id: Optional[str] = Query(
        None, description="Sequence number to replay after (query fallback for EventSource)."
    ),
    last_event_id_header: Optional[str] = Header(None, alias="Last-Event-ID"),
    current_user: dict = Depends(get_current_user),
    service: ResearchStreamService = Depends(get_research_stream_service),
) -> StreamingResponse:
    """Stream a queued/running research run with replay after reconnect.

    The authenticated identity is always derived from the JWT; a research id
    cannot be used to subscribe to another user's private event stream.
    """
    raw_sequence = (last_event_id_header or last_event_id or "0").strip()
    try:
        last_sequence = int(raw_sequence)
    except (TypeError, ValueError) as exc:
        raise BadRequestError("Last-Event-ID must be a non-negative sequence number.") from exc
    if last_sequence < 0:
        raise BadRequestError("Last-Event-ID must be a non-negative sequence number.")

    user_id = str(current_user.get("user_id") or "")
    try:
        service.ensure_available()
    except EventStreamUnavailableError:
        # Redis isn't configured — yield a single SSE error event so the
        # frontend gets a proper stream response instead of an HTTP error.
        async def _unavailable_stream():
            yield (
                "event: error\n"
                'data: {"event": "error", "message": '
                '"Real-time progress stream is not available '
                '(Redis event bus not configured).", '
                '"data": {"error_code": "stream_unavailable"}}\n\n'
            )
        return StreamingResponse(
            _unavailable_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )
    service.authorize(research_id, user_id)
    return StreamingResponse(
        service.stream(
            research_id=research_id,
            user_id=user_id,
            last_sequence=last_sequence,
            request=request,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


def _build_session_chat_context(container: Any, session_id: str, owner_id: str) -> str:
    """Assemble owner-scoped report, source, and claim context for session follow-up chat."""
    if not container or not session_id or not owner_id:
        return ""
    blocks: List[str] = []
    sess = container.sessions.get_session(session_id, user_id=owner_id)
    if not isinstance(sess, dict):
        return ""

    topic = str(sess.get("topic") or sess.get("title") or sess.get("query") or "").strip()
    if topic:
        blocks.append(f"INVESTIGATION TOPIC: {topic}")

    report_text = str(sess.get("report_content") or sess.get("final_report") or "").strip()
    saved_path = sess.get("saved_report_path")
    if not report_text and saved_path:
        try:
            fname = Path(str(saved_path)).name
            resolved = container.reports.resolve_path(fname, user_id=owner_id)
            if resolved.is_file():
                report_text = resolved.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            report_text = ""

    if not report_text:
        try:
            rep_rows, _ = container.report_management.list_reports(session_id, owner_id, limit=1)
            rep = rep_rows[0] if rep_rows else None
            if isinstance(rep, dict):
                report_text = str(
                    rep.get("content_markdown") or rep.get("content") or rep.get("markdown") or ""
                ).strip()
        except Exception:
            pass

    if report_text:
        blocks.append(f"GENERATED RESEARCH REPORT:\n{report_text[:7500]}")

    sources = sess.get("search_results_raw") or sess.get("sources") or []
    if not sources:
        try:
            src_rows, _ = container.source_service.list_sources(
                owner_id=owner_id, session_id=session_id, limit=10
            )
            sources = src_rows or []
        except Exception:
            sources = []
    if sources:
        src_lines = []
        for idx, src in enumerate(sources[:10], start=1):
            if not isinstance(src, dict):
                continue
            title = str(src.get("title") or src.get("url") or f"Source {idx}").strip()
            url = str(src.get("url") or "").strip()
            snippet = str(src.get("snippet") or src.get("content") or "")[:160].strip()
            line = f"[{idx}] {title}" + (f" ({url})" if url else "")
            if snippet:
                line += f" — {snippet}"
            src_lines.append(line)
        if src_lines:
            blocks.append("VERIFIED SOURCES:\n" + "\n".join(src_lines))

    claims = sess.get("claims") or sess.get("claim_verification_results") or []
    if claims:
        claim_lines = []
        for cl in claims[:10]:
            if not isinstance(cl, dict):
                continue
            txt = str(cl.get("text") or cl.get("claim_text") or "").strip()
            st = str(cl.get("status") or cl.get("verification_status") or "verified")
            if txt:
                claim_lines.append(f"- ({st}) {txt}")
        if claim_lines:
            blocks.append("EXTRACTED & VERIFIED CLAIMS:\n" + "\n".join(claim_lines))

    return "\n\n".join(blocks)[:10_000]


def _build_project_chat_context(
    container: Any, project_id: str, owner_id: str, question: str
) -> str:
    """Assemble owner-scoped project overview, sessions, documents, and memory context."""
    if not container or not project_id or not owner_id:
        return ""
    project = container.projects.get_project(project_id, owner_id)
    blocks: List[str] = [
        f"PROJECT: {project.get('name', 'Untitled Project')}\n"
        f"DOMAIN: {project.get('research_domain') or 'general'}\n"
        f"DESCRIPTION: {project.get('description') or 'None'}"
    ]

    try:
        all_sessions = container.sessions.list_sessions(user_id=owner_id) or []
        proj_sessions = [
            s for s in all_sessions if str(s.get("project_id") or "") == str(project_id)
        ]
        if proj_sessions:
            sess_blocks = []
            for s in proj_sessions[:5]:
                sid = str(s.get("id") or s.get("session_id") or "")
                title = str(s.get("title") or s.get("topic") or s.get("query") or sid)
                status = str(s.get("status") or "unknown")
                excerpt = str(s.get("report_content") or s.get("final_report") or "")[:1200].strip()
                if not excerpt and sid:
                    try:
                        full_s = container.sessions.get_session(sid, user_id=owner_id)
                        if isinstance(full_s, dict):
                            excerpt = str(
                                full_s.get("report_content") or full_s.get("final_report") or ""
                            )[:1200].strip()
                    except Exception:
                        pass
                if not excerpt and s.get("saved_report_path"):
                    try:
                        fname = Path(str(s["saved_report_path"])).name
                        resolved = container.reports.resolve_path(fname, user_id=owner_id)
                        if resolved.is_file():
                            excerpt = resolved.read_text(encoding="utf-8", errors="ignore")[:1200].strip()
                    except Exception:
                        pass
                entry = f"• Session '{title}' [{status}]"
                if excerpt:
                    entry += f"\n  Report excerpt: {excerpt}"
                sess_blocks.append(entry)
            blocks.append("PROJECT RESEARCH SESSIONS:\n" + "\n".join(sess_blocks))
    except Exception:
        pass

    try:
        docs_res = container.documents.list_documents(
            owner_id, project_id=project_id, limit=6
        )
        docs = docs_res[0] if isinstance(docs_res, tuple) else (docs_res or [])
        if docs:
            doc_blocks = []
            for idx, doc in enumerate(docs[:4], start=1):
                if not isinstance(doc, dict):
                    continue
                did = str(doc.get("document_id") or doc.get("id") or "")
                name = str(doc.get("original_filename") or did)
                preview_txt = ""
                try:
                    prev = container.documents.get_document_preview(did, owner_id)
                    pages = prev.get("pages") or []
                    if pages:
                        preview_txt = " ".join(str(p.get("text") or "")[:600] for p in pages[:2])
                    elif prev.get("preview_text"):
                        preview_txt = str(prev["preview_text"])[:1200]
                except Exception:
                    pass
                if not preview_txt and did:
                    try:
                        from app.infrastructure.postgres_bridge import get_document_chunks

                        pg_chunks = get_document_chunks(did, owner_id) or []
                        if pg_chunks:
                            preview_txt = " ".join(
                                str(ch.get("content") or "")[:400] for ch in pg_chunks[:3]
                            ).strip()
                    except Exception:
                        pass
                doc_blocks.append(
                    f"[DOC {idx}: {name}]\n{preview_txt[:1200].strip() or 'Metadata indexed (no text preview available).'}"
                )
            blocks.append("PROJECT REFERENCE DOCUMENTS:\n" + "\n\n".join(doc_blocks))
    except Exception:
        pass

    try:
        from knowledge_base import is_local_chroma_allowed

        settings_obj = getattr(container, "settings", None)
        has_cloud = bool(
            settings_obj
            and getattr(settings_obj, "chroma_api_key", "")
            and getattr(settings_obj, "chroma_tenant", "")
            and getattr(settings_obj, "chroma_database", "")
        )
        if has_cloud or is_local_chroma_allowed(settings_obj):
            from app.services.research_memory_store import ResearchMemoryStore

            store = ResearchMemoryStore(settings=settings_obj, user_id=owner_id, project_id=project_id)
            mems = store.search_memories(query=question, k=6) or []
            if mems:
                mem_lines = [
                    f"[MEMORY {i}] {str(m.get('content') or '')[:500]}"
                    for i, m in enumerate(mems, start=1)
                    if m.get("content")
                ]
                if mem_lines:
                    blocks.append("RETRIEVED PROJECT PASSAGES:\n" + "\n".join(mem_lines))
    except Exception:
        pass

    return "\n\n".join(blocks)[:10_000]


@router.post(
    "/chat",
    response_model=ChatResponse,
    tags=["Research"],
    summary="Ask a grounded chat or follow-up question",
    responses={
        401: {"model": ApiError, "description": "Authentication required."},
        404: {"model": ApiError, "description": "Referenced project not found."},
        503: {
            "model": ApiError,
            "description": "Every configured LLM provider failed.",
        },
    },
)
async def chat(
    request: ChatRequest,
    raw_request: Request,
    current_user: dict = Depends(get_current_user),
    service: ChatService = Depends(get_chat_service),
) -> ChatResponse:
    """Multi-turn chat grounded in an active research session or project when specified."""
    owner_id = str(current_user.get("user_id") or "")
    container = getattr(getattr(raw_request, "app", None), "state", None)
    container = getattr(container, "container", None)

    grounded_context = ""
    if request.project_id:
        grounded_context = await run_in_threadpool(
            _build_project_chat_context,
            container,
            request.project_id,
            owner_id,
            request.message,
        )
    elif request.session_id:
        grounded_context = await run_in_threadpool(
            _build_session_chat_context,
            container,
            request.session_id,
            owner_id,
        )

    if grounded_context or request.history:
        reply, provider = await run_in_threadpool(
            lambda: service.complete(
                request.message,
                context=grounded_context or None,
                history=request.history,
            )
        )
    else:
        reply, provider = await run_in_threadpool(service.complete, request.message)
    return ChatResponse(reply=reply, provider=provider)
