"""Session history endpoints backed by the SQLite repository."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.errors import BadRequestError, NotFoundError
from app.observability import current_request_id
from app.schemas.common import PaginationMeta
from app.schemas.envelopes import SessionsEnvelope
from app.schemas.errors import ApiError
from app.schemas.requests import ExportRequest
from app.schemas.responses import (
    DeletedSessionResponse,
    SessionRecord,
    SessionsResponse,
)
from app.security.dependencies import get_current_user
from app.services.container import get_report_service, get_session_service
from app.services.report_service import ReportService
from app.services.session_service import SessionService
from report_cleaner import clean_report_markdown

router = APIRouter()


class SessionExportBody(BaseModel):
    """Body accepted by ``POST /sessions/{session_id}/export``."""

    model_config = ConfigDict(extra="ignore")

    format: str = Field("pdf", description="Target format: 'pdf', 'docx', 'md', or 'txt'.")
    citation_style: str = Field("apa", description="Citation style: 'apa', 'mla', or 'harvard'.")
    content: Optional[str] = Field(None, max_length=200_000, description="Optional edited draft Markdown override.")
    topic: Optional[str] = Field(None, max_length=1000, description="Optional report title override.")

    @field_validator("format", mode="before")
    @classmethod
    def _normalise_fmt(cls, value: object) -> str:
        raw = str(value or "pdf").strip().lower().lstrip(".")
        if raw == "markdown":
            return "md"
        if raw not in ("pdf", "docx", "md", "txt"):
            raise ValueError("format must be one of: pdf, docx, md, txt")
        return raw

    @field_validator("citation_style", mode="before")
    @classmethod
    def _normalise_style(cls, value: object) -> str:
        raw = str(value or "apa").strip().lower()
        return raw if raw in ("apa", "mla", "harvard") else "apa"

_ENVELOPE_NOTE = (
    "Flat payload by default (backward compatible); with `envelope=true` the "
    "response is wrapped in the standardized ApiResponse envelope."
)


@router.get(
    "/sessions",
    tags=["System"],
    summary="List research sessions",
    responses={
        200: {
            "description": f"Session history. {_ENVELOPE_NOTE}",
            "content": {
                "application/json": {
                    "schema": {
                        "oneOf": [
                            {"$ref": "#/components/schemas/SessionsResponse"},
                            {"$ref": "#/components/schemas/SessionsEnvelope"},
                        ]
                    }
                }
            },
        },
        401: {"model": ApiError, "description": "Authentication required."},
    },
)
def list_sessions(
    request: Request,
    envelope: bool = Query(False, description="Wrap the payload in ApiResponse."),
    limit: Optional[int] = Query(
        None,
        ge=1,
        le=100,
        description="Page size. Omit to return all sessions (legacy behaviour).",
    ),
    offset: int = Query(0, ge=0, le=1_000_000, description="Number of sessions to skip."),
    current_user: dict = Depends(get_current_user),
    service: SessionService = Depends(get_session_service),
) -> JSONResponse:
    """Return past research sessions scoped to the authenticated user."""
    _ = request
    user_id = str(current_user.get("user_id") or "").strip()
    rows = service.list_sessions(user_id=user_id)
    total = len(rows)

    window = rows[offset:] if limit is None else rows[offset : offset + limit]
    records = [SessionRecord.model_validate(row) for row in window]

    pagination = None
    if limit is not None:
        pagination = PaginationMeta(
            limit=limit,
            offset=offset,
            total=total,
            returned=len(records),
            has_more=offset + len(records) < total,
        )

    payload = SessionsResponse(sessions=records, count=len(records), pagination=pagination)

    if envelope:
        body = SessionsEnvelope(
            data=payload,
            message="Sessions retrieved",
            request_id=current_request_id(),
        ).to_payload(exclude_none=True)
        return JSONResponse(body)

    # Legacy shape: no `pagination` key unless pagination was requested.
    body = payload.model_dump(mode="json")
    if pagination is None:
        body.pop("pagination", None)
    return JSONResponse(body)


@router.delete(
    "/sessions/{session_id}",
    response_model=DeletedSessionResponse,
    tags=["System"],
    responses={
        401: {"model": ApiError, "description": "Authentication required."},
        404: {"model": ApiError, "description": "Session not found or not owned."},
    },
)
def delete_session_endpoint(
    session_id: str,
    current_user: dict = Depends(get_current_user),
    service: SessionService = Depends(get_session_service),
) -> DeletedSessionResponse:
    """Delete a research session record owned by the authenticated user."""
    deleted = service.delete_session(session_id, user_id=current_user["user_id"])
    if not deleted:
        raise NotFoundError("Session not found or not owned by user.")
    return DeletedSessionResponse(status="deleted", session_id=session_id)


@router.post(
    "/sessions/{session_id}/export",
    tags=["Reports"],
    responses={
        400: {"model": ApiError, "description": "Report content missing or invalid format."},
        401: {"model": ApiError, "description": "Authentication required."},
        404: {"model": ApiError, "description": "Session not found or not owned."},
        500: {"model": ApiError, "description": "Export generation failed."},
    },
    summary="Export an owned research session report as PDF, DOCX, Markdown, or TXT",
)
async def export_session_report(
    session_id: str,
    payload: SessionExportBody = Body(default_factory=SessionExportBody),
    current_user: dict = Depends(get_current_user),
    session_service: SessionService = Depends(get_session_service),
    report_service: ReportService = Depends(get_report_service),
) -> FileResponse:
    """Export an owned session's report directly (works across ephemeral container restarts)."""
    user_id = str(current_user.get("user_id") or "").strip()
    session_rec = session_service.get_session(session_id, user_id=user_id)
    if session_rec is None:
        raise NotFoundError("Session not found or not owned by user.")

    raw_md = (
        (payload.content or "").strip()
        or str(session_rec.get("report_content") or session_rec.get("final_report") or session_rec.get("report") or "").strip()
    )
    if not raw_md and session_rec.get("saved_report_path"):
        candidate = Path(str(session_rec["saved_report_path"]))
        if candidate.is_file():
            raw_md = candidate.read_text(encoding="utf-8").strip()
    if not raw_md:
        raise BadRequestError("This research session does not have a generated report to export yet.")

    cleaned_md = clean_report_markdown(raw_md) or raw_md
    topic = (payload.topic or "").strip() or str(session_rec.get("topic") or "Research Report").strip()

    # Include compact paper metadata block for PDF/DOCX header enrichment when none exists.
    export_md = cleaned_md
    if payload.format in ("pdf", "docx") and not cleaned_md.lstrip().startswith("---"):
        safe_title = topic.replace('"', "'")
        ts = str(session_rec.get("timestamp") or "").strip()
        score = session_rec.get("critic_score")
        src_count = session_rec.get("sources_count") or (
            len(session_rec.get("sources", [])) if isinstance(session_rec.get("sources"), list) else 0
        )
        c_ver = session_rec.get("citations_verified")
        c_tot = session_rec.get("citations_total")
        meta_lines = ["---", f'title: "{safe_title}"']
        if ts:
            meta_lines.append(f'generated_at: "{ts}"')
        if score is not None:
            meta_lines.append(f"critic_score: {score}/10")
        if src_count:
            meta_lines.append(f"sources_analyzed: {src_count}")
        if c_ver is not None and c_tot is not None:
            meta_lines.append(f"citations_verified: {c_ver}")
            meta_lines.append(f"citations_checked: {c_tot}")
        meta_lines.append("---\n")
        export_md = ("\n".join(meta_lines) + "\n" + cleaned_md)[:200_000]

    export_req = ExportRequest(
        content=export_md,
        topic=topic[:1000],
        format=payload.format,  # type: ignore[arg-type]
        citation_style=payload.citation_style,  # type: ignore[arg-type]
    )
    path, filename, media_type = await run_in_threadpool(report_service.export, export_req)
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
