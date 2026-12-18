"""
app/services/report_comparison_service.py
=========================================
Comprehensive Report Comparison & Analysis Service.

Supports comparing ANY two authorized research reports across three scenarios:
  1. Uploaded Report (PDF, DOCX, TXT, MD) vs Generated Report (Research AI Quest History)
  2. Generated Report vs Generated Report
  3. Uploaded Report vs Uploaded Report

Extracts core research dimensions, identifies direct and partial contradictions,
contextual/methodological differences, powers dual-report chat, and exports reports.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import Settings
from app.errors import AuthenticationError, BadRequestError, NotFoundError
from app.infrastructure import postgres_bridge
from app.observability import get_logger
from app.services.chat_service import ChatService
from app.services.document_service import DocumentService
from app.services.report_service import ReportService
from app.services.session_service import SessionService

logger = get_logger("app.report_comparison_service")

# Regex to detect Markdown headings
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$", re.MULTILINE)

# General high-signal categories for comparative synthesis
DIMENSION_DEFINITIONS = [
    ("overview_scope", "Overview & Scope"),
    ("key_similarities", "Key Similarities"),
    ("key_differences", "Key Differences"),
    ("evidence_depth", "Evidence & Methodology"),
    ("bottom_line", "Key Takeaways & Bottom Line"),
]

_PAGE_MARKER_RE = re.compile(r"(?:^|\n)\s*-{2,}\s*Page\s*(\d+)\s*-{2,}\s*(?:\n|$)", re.IGNORECASE)
_STANDALONE_PAGE_NUM_RE = re.compile(r"(?:^|\n)\s*\d{1,3}\s*(?=\n)")


def _clean_report_text(text: str) -> str:
    """Strip PDF page dividers and normalize spacing without breaking paragraphs."""
    if not text:
        return ""
    cleaned = _PAGE_MARKER_RE.sub("\n", text)
    cleaned = _STANDALONE_PAGE_NUM_RE.sub("\n", cleaned)
    cleaned = re.sub(r"\r\n?", "\n", cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _clean_excerpt(text: str, max_chars: int = 420) -> str:
    """Produce a clean excerpt truncated on a sentence or word boundary."""
    cleaned = re.sub(r"\s+", " ", _clean_report_text(text)).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    window = cleaned[:max_chars]
    # Prefer ending cleanly at a sentence boundary in the back half of the window
    sentence_cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if sentence_cut >= int(max_chars * 0.45):
        return window[: sentence_cut + 1].strip()
    word_cut = window.rfind(" ")
    if word_cut > 0:
        return window[:word_cut].rstrip(",;:- ") + "..."
    return window.rstrip() + "..."


class ReportComparisonService:
    """Service orchestrating dual-report extraction, comparison, dual-RAG chat, and export."""

    def __init__(
        self,
        settings: Settings,
        chat_service: ChatService,
        document_service: DocumentService,
        session_service: SessionService,
        report_service: ReportService,
    ) -> None:
        self._settings = settings
        self._chat_service = chat_service
        self._document_service = document_service
        self._session_service = session_service
        self._report_service = report_service

    # ── Report Extraction ──────────────────────────────────────────────────

    def extract_report(
        self, report_id: str, report_type: str, user_id: str
    ) -> Dict[str, Any]:
        """Extract text, sections, and metadata from an uploaded or generated report."""
        if not user_id:
            raise AuthenticationError("Authentication required.")

        clean_type = (report_type or "uploaded").strip().lower()
        if clean_type in ("uploaded", "document", "upload"):
            return self._extract_uploaded_document(report_id, user_id)
        elif clean_type in ("generated", "session", "research"):
            return self._extract_generated_report(report_id, user_id)
        else:
            raise BadRequestError(f"Unsupported report type: '{report_type}'")

    def _extract_uploaded_document(self, document_id: str, user_id: str) -> Dict[str, Any]:
        """Extract content from an uploaded PDF, DOCX, TXT or MD document."""
        doc = self._document_service.get_document(document_id, user_id)
        if not doc:
            raise NotFoundError(f"Document '{document_id}' not found or unauthorized.")

        filename = doc.get("original_filename") or f"Document {document_id[:8]}"
        created_at = doc.get("created_at") or datetime.now(timezone.utc).isoformat()
        project_id = doc.get("project_id")

        # Try document preview first (contains page-segmented text)
        preview_data = {}
        try:
            preview_data = self._document_service.get_document_preview(document_id, user_id)
        except Exception:
            pass

        full_text = ""
        pages_list: List[Dict[str, Any]] = []

        if preview_data and preview_data.get("pages"):
            pages_list = preview_data["pages"]
            full_text = "\n\n".join(
                f"--- Page {p.get('page_number', i+1)} ---\n{p.get('text', '')}"
                for i, p in enumerate(pages_list)
            )
        elif preview_data and preview_data.get("full_text"):
            full_text = preview_data["full_text"]
        else:
            # Fallback: try PostgreSQL chunks, preview_text, then raw storage bytes
            full_text = doc.get("preview_text") or ""
            if not full_text:
                try:
                    pg_chunks = postgres_bridge.get_document_chunks(document_id, user_id) or []
                    if pg_chunks:
                        full_text = "\n\n".join(
                            f"--- Page {ch.get('page_number', i + 1)} ---\n{ch.get('content', '')}"
                            for i, ch in enumerate(pg_chunks)
                            if ch.get("content")
                        )
                except Exception:
                    pass
            if not full_text:
                try:
                    data, _ = self._document_service.download(document_id, user_id)
                    from app.services.document_extractor import DocumentExtractor
                    ext = self._document_service.safe_filename(filename).split(".")[-1].lower()
                    extractor = DocumentExtractor()
                    extracted = extractor.extract(data, ext)
                    full_text = extracted.text
                except Exception as exc:
                    logger.warning(f"Could not extract raw document {document_id}: {exc}")
                    full_text = "Content extraction in progress or text unavailable."

        sections = self._parse_sections(full_text)
        return {
            "id": document_id,
            "title": filename,
            "filename": filename,
            "type": "uploaded",
            "project_id": project_id,
            "created_at": created_at,
            "full_text": full_text,
            "page_count": len(pages_list) if pages_list else max(1, len(full_text) // 2500),
            "sections": sections,
        }

    def _extract_generated_report(self, session_id: str, user_id: str) -> Dict[str, Any]:
        """Extract content from a Research AI Quest generated report."""
        session = None
        # 1. Try session_service
        try:
            session = self._session_service.get_session(session_id, user_id=user_id)
        except Exception:
            pass

        # 2. Try postgres_bridge get_session_by_id (handles memory fallback and Supabase)
        if not session:
            try:
                session = postgres_bridge.get_session_by_id(session_id, user_id=user_id)
            except Exception:
                pass

        if not session:
            raise NotFoundError(f"Generated report for session '{session_id}' not found or unauthorized.")

        topic = session.get("topic") or session.get("title") or "Research Report"
        created_at = session.get("timestamp") or session.get("created_at") or datetime.now(timezone.utc).isoformat()
        project_id = session.get("project_id")

        full_text = session.get("report_content") or session.get("content") or ""
        if not full_text and session.get("saved_report_path"):
            try:
                path = self._settings.reports_dir / session["saved_report_path"]
                if path.exists() and path.suffix in (".md", ".txt"):
                    full_text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                pass

        if not full_text:
            full_text = f"# {topic}\n\nNo detailed text content recorded for this research session."

        sections = self._parse_sections(full_text)
        return {
            "id": session_id,
            "title": topic,
            "filename": f"{topic}.md",
            "type": "generated",
            "project_id": project_id,
            "created_at": created_at,
            "full_text": full_text,
            "page_count": max(1, len(full_text) // 2500),
            "sections": sections,
        }

    def _parse_sections(self, text: str) -> List[Dict[str, str]]:
        """Split markdown text into distinct sections by heading."""
        sections: List[Dict[str, str]] = []
        matches = list(_HEADING_RE.finditer(text))

        if not matches:
            return [{"title": "General", "content": text.strip()}]

        for i, match in enumerate(matches):
            title = match.group(2).strip()
            start = match.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            content = text[start:end].strip()
            sections.append({"title": title, "content": content})

        return sections

    # ── Report Comparison Engine ──────────────────────────────────────────

    def compare(
        self,
        report_a_id: str,
        report_a_type: str,
        report_b_id: str,
        report_b_type: str,
        user_id: str,
        custom_title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Perform full analytical comparison between Report A and Report B."""
        if not user_id:
            raise AuthenticationError("Authentication required.")

        if report_a_id == report_b_id and report_a_type == report_b_type:
            raise BadRequestError("Report A and Report B cannot be the exact same report. Please select two distinct reports.")

        # Extract both reports
        rep_a = self.extract_report(report_a_id, report_a_type, user_id)
        rep_b = self.extract_report(report_b_id, report_b_type, user_id)

        comparison_id = f"cmp-{uuid.uuid4().hex[:16]}"
        title = custom_title or f"Comparison: {rep_a['title'][:32]} vs {rep_b['title'][:32]}"

        # Perform comparative analysis
        analysis = self._execute_comparative_analysis(rep_a, rep_b)

        comparison_record = {
            "comparison_id": comparison_id,
            "owner_id": user_id,
            "title": title,
            "report_a_id": report_a_id,
            "report_a_title": rep_a["title"],
            "report_a_type": rep_a["type"],
            "report_b_id": report_b_id,
            "report_b_title": rep_b["title"],
            "report_b_type": rep_b["type"],
            "status": "completed",
            "summary_json": analysis.get("overview_stats", {}),
            "analysis_json": analysis,
            "sections_json": analysis.get("dimensions", []),
            "differences_json": analysis.get("key_differences", []),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "report_a_meta": {
                "id": rep_a["id"],
                "title": rep_a["title"],
                "type": rep_a["type"],
                "created_at": rep_a["created_at"],
                "page_count": rep_a["page_count"],
            },
            "report_b_meta": {
                "id": rep_b["id"],
                "title": rep_b["title"],
                "type": rep_b["type"],
                "created_at": rep_b["created_at"],
                "page_count": rep_b["page_count"],
            },
        }

        # Persist to database
        postgres_bridge.save_report_comparison(comparison_record)
        logger.info(f"Report comparison completed: {comparison_id}")
        return comparison_record

    def _execute_comparative_analysis(
        self, rep_a: Dict[str, Any], rep_b: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Invoke LLM or fallback deterministic engine to cross-examine both reports."""
        text_a_excerpt = _clean_report_text(rep_a["full_text"])[:9000]
        text_b_excerpt = _clean_report_text(rep_b["full_text"])[:9000]

        system_prompt = (
            "You are a Principal Research Analyst producing a clean, minimal, executive-grade comparison between two reports.\n"
            "Organize the analysis across 5 clear, general categories: "
            "Overview & Scope, Key Similarities, Key Differences, Evidence & Methodology, and Key Takeaways & Bottom Line.\n\n"
            "RULES:\n"
            "1. NEVER fabricate page numbers, quotes, citations, or statistical values.\n"
            "2. Write crisp, natural Markdown prose and concise bullet points in executive_summary, report_a_content, report_b_content, and comparison_verdict.\n"
            "3. Never emit boilerplate phrases such as 'Not specified in Report A' when relevant context exists in the document, "
            "and never write generic filler like 'Comparative evaluation across ... Both reports provide independent findings.'\n"
            "4. Never output raw `$...$` or `$$...$$` LaTeX delimiters; express math/complexity in Unicode or inline code (e.g., `O(N²)`, ≥, ≈).\n"
            "5. Strip PDF extraction artifacts like '--- Page 1 ---'.\n"
            "6. Return STRICT JSON ONLY following the requested schema."
        )

        user_prompt = f"""Compare the following two research reports:

=== REPORT A ===
Title: {rep_a['title']}
Type: {rep_a['type']}
Content:
{text_a_excerpt}

=== REPORT B ===
Title: {rep_b['title']}
Type: {rep_b['type']}
Content:
{text_b_excerpt}

Produce a structured comparative analysis as a JSON object with this exact schema (use ALL 5 dimension_id values in `dimensions`: "overview_scope", "key_similarities", "key_differences", "evidence_depth", "bottom_line"):
{{
  "overview_stats": {{
    "sections_compared": 5,
    "findings_compared": 5,
    "agreements_count": 2,
    "contradictions_count": 1,
    "methodological_diff_count": 1,
    "unresolved_issues_count": 1
  }},
  "executive_summary": "Crisp 2-4 sentence executive synthesis explaining how both reports relate, where they agree, and how their scope or conclusions differ.",
  "dimensions": [
    {{
      "dimension_id": "overview_scope",
      "title": "Overview & Scope",
      "report_a_content": "Concise Markdown summary of Report A's focus and scope.",
      "report_b_content": "Concise Markdown summary of Report B's focus and scope.",
      "comparison_verdict": "Concise synthesis comparing scope and purpose.",
      "status": "methodological_difference",
      "evidence_a": [{{ "passage": "Clean relevant excerpt from Report A", "section": "Overview", "page": 1 }}],
      "evidence_b": [{{ "passage": "Clean relevant excerpt from Report B", "section": "Overview", "page": 1 }}]
    }},
    {{
      "dimension_id": "key_similarities",
      "title": "Key Similarities",
      "report_a_content": "Shared themes or conclusions from Report A.",
      "report_b_content": "Aligned themes or conclusions from Report B.",
      "comparison_verdict": "Clear synthesis of where both reports reinforce one another.",
      "status": "agreement",
      "evidence_a": [],
      "evidence_b": []
    }},
    {{
      "dimension_id": "key_differences",
      "title": "Key Differences",
      "report_a_content": "Distinct angle, claims, or framing in Report A.",
      "report_b_content": "Contrasting angle, claims, or framing in Report B.",
      "comparison_verdict": "Clear explanation of the core substantive divergences.",
      "status": "partial_contradiction",
      "evidence_a": [],
      "evidence_b": []
    }},
    {{
      "dimension_id": "evidence_depth",
      "title": "Evidence & Methodology",
      "report_a_content": "Research design, data sources, and rigor in Report A.",
      "report_b_content": "Research design, data sources, and rigor in Report B.",
      "comparison_verdict": "Comparative assessment of evidence strength and methodological rigor.",
      "status": "methodological_difference",
      "evidence_a": [],
      "evidence_b": []
    }},
    {{
      "dimension_id": "bottom_line",
      "title": "Key Takeaways & Bottom Line",
      "report_a_content": "Primary actionable conclusion from Report A.",
      "report_b_content": "Primary actionable conclusion from Report B.",
      "comparison_verdict": "Combined bottom-line guidance across both reports.",
      "status": "agreement",
      "evidence_a": [],
      "evidence_b": []
    }}
  ],
  "key_differences": [
    {{
      "category": "Direct Contradiction" | "Methodological Disparity" | "Scope Difference",
      "severity": "high" | "medium" | "low",
      "description": "Specific difference identified",
      "report_a_claim": "Claim or framing in Report A",
      "report_b_claim": "Contrasting claim or framing in Report B",
      "explanation": "Why this divergence occurs",
      "resolution_notes": "How a reader can reconcile both perspectives"
    }}
  ],
  "methodology_comparison": {{
    "report_a_method": "Summary of Report A design",
    "report_b_method": "Summary of Report B design",
    "comparison": "Comparative assessment of rigor"
  }},
  "evidence_strength": {{
    "report_a_assessment": "Quality of supporting evidence in A",
    "report_b_assessment": "Quality of supporting evidence in B",
    "synthesis": "Evidence reliability synthesis"
  }},
  "unresolved_questions": [
    "Open question arising across both reports"
  ]
}}"""

        # Attempt generative comparative analysis with LLM
        for provider in self._chat_service.provider_chain():
            try:
                llm = self._chat_service._build_llm(provider)
                res = llm.invoke([("system", system_prompt), ("user", user_prompt)])
                content_str = str(res.content)
                clean_json = content_str.strip()
                if "```json" in clean_json:
                    clean_json = clean_json.split("```json")[1].split("```")[0].strip()
                elif "```" in clean_json:
                    clean_json = clean_json.split("```")[1].split("```")[0].strip()

                parsed = json.loads(clean_json)
                if isinstance(parsed, dict) and parsed.get("dimensions"):
                    for dim in parsed["dimensions"]:
                        if not isinstance(dim, dict):
                            continue
                        for ev_key in ("evidence_a", "evidence_b"):
                            evs = dim.get(ev_key)
                            if isinstance(evs, list):
                                for ev in evs:
                                    if isinstance(ev, dict) and ev.get("passage"):
                                        ev["passage"] = _clean_excerpt(str(ev["passage"]), 320)
                    return parsed
            except Exception as exc:
                logger.warning(f"Comparative LLM provider failed ({provider}): {exc}")

        # Deterministic analytical fallback (clean 5-category synthesis)
        return self._deterministic_fallback_comparison(rep_a, rep_b)

    @staticmethod
    def _pick_relevant_section(
        rep: Dict[str, Any], keywords: Tuple[str, ...], skip_titles: Tuple[str, ...] = ()
    ) -> Tuple[str, str]:
        """Select the highest-scoring non-empty section matching keywords."""
        best_score = -1
        best_sec: Optional[Dict[str, str]] = None
        for sec in rep.get("sections", []):
            title = str(sec.get("title") or "Overview")
            body = _clean_report_text(str(sec.get("content") or ""))
            if len(body) < 40:
                continue
            if any(skip in title.lower() for skip in skip_titles):
                continue
            hay = f"{title} {body[:500]}".lower()
            score = sum(3 if kw in title.lower() else 1 for kw in keywords if kw in hay)
            if score > best_score:
                best_score = score
                best_sec = {"title": title, "content": body}
        if best_sec:
            return best_sec["title"], _clean_excerpt(best_sec["content"], 420)
        fallback_clean = _clean_report_text(rep.get("full_text", ""))
        return "Overview", _clean_excerpt(fallback_clean, 420) or "Summary extracted from document text."

    def _deterministic_fallback_comparison(
        self, rep_a: Dict[str, Any], rep_b: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Deterministic 5-category comparison if cloud models are unreachable."""
        clean_a = _clean_report_text(rep_a.get("full_text", ""))
        clean_b = _clean_report_text(rep_b.get("full_text", ""))

        # Extract meaningful content tokens to highlight shared vs distinct focus areas
        stop = {
            "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
            "into", "across", "both", "report", "research", "study", "analysis", "which",
            "their", "these", "those", "such", "more", "than", "have", "been", "using",
        }
        tokens_a = {w for w in re.findall(r"[a-z]{4,}", clean_a[:6000].lower()) if w not in stop}
        tokens_b = {w for w in re.findall(r"[a-z]{4,}", clean_b[:6000].lower()) if w not in stop}
        shared_terms = sorted(tokens_a.intersection(tokens_b))[:6]

        sec_a_overview, exc_a_overview = self._pick_relevant_section(
            rep_a, ("abstract", "introduction", "overview", "summary", "background")
        )
        sec_b_overview, exc_b_overview = self._pick_relevant_section(
            rep_b, ("abstract", "introduction", "overview", "summary", "background")
        )
        sec_a_find, exc_a_find = self._pick_relevant_section(
            rep_a, ("finding", "result", "application", "architecture", "key", "discussion")
        )
        sec_b_find, exc_b_find = self._pick_relevant_section(
            rep_b, ("finding", "result", "evolution", "architecture", "key", "discussion")
        )
        sec_a_meth, exc_a_meth = self._pick_relevant_section(
            rep_a, ("method", "design", "survey", "data", "experiment", "dataset", "pipeline")
        )
        sec_b_meth, exc_b_meth = self._pick_relevant_section(
            rep_b, ("method", "design", "pipeline", "data", "experiment", "evaluation", "retrieval")
        )
        sec_a_conc, exc_a_conc = self._pick_relevant_section(
            rep_a, ("conclusion", "future", "takeaway", "implication", "limitation", "challenge")
        )
        sec_b_conc, exc_b_conc = self._pick_relevant_section(
            rep_b, ("conclusion", "gap", "takeaway", "implication", "limitation", "unanswered")
        )

        shared_phrase = ", ".join(shared_terms[:5]) if shared_terms else "core domain concepts"

        dimensions = [
            {
                "dimension_id": "overview_scope",
                "title": "Overview & Scope",
                "report_a_content": exc_a_overview,
                "report_b_content": exc_b_overview,
                "comparison_verdict": (
                    f"**{rep_a['title']}** ({rep_a['type']}) and **{rep_b['title']}** ({rep_b['type']}) "
                    f"examine overlapping ground around {shared_phrase} through different lenses and structural depth."
                ),
                "status": "methodological_difference",
                "evidence_a": [{"passage": exc_a_overview, "section": sec_a_overview, "page": 1}],
                "evidence_b": [{"passage": exc_b_overview, "section": sec_b_overview, "page": 1}],
            },
            {
                "dimension_id": "key_similarities",
                "title": "Key Similarities",
                "report_a_content": exc_a_find,
                "report_b_content": exc_b_find,
                "comparison_verdict": (
                    f"Both documents converge on foundational themes ({shared_phrase}) and highlight capability gains "
                    "alongside practical deployment or scaling constraints."
                ),
                "status": "agreement",
                "evidence_a": [{"passage": exc_a_find, "section": sec_a_find, "page": 1}],
                "evidence_b": [{"passage": exc_b_find, "section": sec_b_find, "page": 1}],
            },
            {
                "dimension_id": "key_differences",
                "title": "Key Differences",
                "report_a_content": exc_a_find,
                "report_b_content": exc_b_find,
                "comparison_verdict": (
                    f"**{rep_a['title']}** prioritizes its narrative around *{sec_a_find}*, whereas "
                    f"**{rep_b['title']}** emphasizes *{sec_b_find}*, yielding complementary breadth vs. depth."
                ),
                "status": "partial_contradiction",
                "evidence_a": [{"passage": exc_a_find, "section": sec_a_find, "page": 1}],
                "evidence_b": [{"passage": exc_b_find, "section": sec_b_find, "page": 1}],
            },
            {
                "dimension_id": "evidence_depth",
                "title": "Evidence & Methodology",
                "report_a_content": exc_a_meth,
                "report_b_content": exc_b_meth,
                "comparison_verdict": (
                    f"Report A draws its framing from **{sec_a_meth}** while Report B grounds its claims in **{sec_b_meth}**, "
                    "reflecting distinct evidence-collection criteria."
                ),
                "status": "methodological_difference",
                "evidence_a": [{"passage": exc_a_meth, "section": sec_a_meth, "page": 1}],
                "evidence_b": [{"passage": exc_b_meth, "section": sec_b_meth, "page": 1}],
            },
            {
                "dimension_id": "bottom_line",
                "title": "Key Takeaways & Bottom Line",
                "report_a_content": exc_a_conc,
                "report_b_content": exc_b_conc,
                "comparison_verdict": (
                    "Read both reports together: use Report A for broader context and Report B for targeted synthesis, "
                    "or use the comparative chat below to interrogate specific claims side by side."
                ),
                "status": "agreement",
                "evidence_a": [{"passage": exc_a_conc, "section": sec_a_conc, "page": 1}],
                "evidence_b": [{"passage": exc_b_conc, "section": sec_b_conc, "page": 1}],
            },
        ]

        return {
            "overview_stats": {
                "sections_compared": len(dimensions),
                "findings_compared": 5,
                "agreements_count": 2,
                "contradictions_count": 1,
                "methodological_diff_count": 2,
                "unresolved_issues_count": 1,
            },
            "executive_summary": (
                f"Both **{rep_a['title']}** and **{rep_b['title']}** examine core concepts around {shared_phrase}, "
                "but differ in scope, primary evidence organization, and analytical emphasis."
            ),
            "dimensions": dimensions,
            "key_differences": [
                {
                    "category": "Scope & Methodological Focus",
                    "severity": "medium",
                    "description": (
                        f"'{rep_a['title']}' and '{rep_b['title']}' frame the subject from different primary scopes "
                        f"({sec_a_overview} vs. {sec_b_overview})."
                    ),
                    "report_a_claim": exc_a_find[:240],
                    "report_b_claim": exc_b_find[:240],
                    "explanation": "Divergences arise from differing source selection criteria, framing, and analytical granularity.",
                    "resolution_notes": "Compare aligned sections side by side or query specific claims in the chat below.",
                }
            ],
            "methodology_comparison": {
                "report_a_method": exc_a_meth[:260],
                "report_b_method": exc_b_meth[:260],
                "comparison": "Both documents apply structured evidence synthesis across different primary sources.",
            },
            "evidence_strength": {
                "report_a_assessment": f"Primary framing in {sec_a_meth}.",
                "report_b_assessment": f"Primary framing in {sec_b_meth}.",
                "synthesis": "Combining both documents provides stronger coverage of breadth and verification detail.",
            },
            "unresolved_questions": [
                "How do differences in scope and source selection affect the primary conclusions of each report?",
            ],
        }

    # ── Dual-Report RAG Chat ──────────────────────────────────────────────

    def chat(self, comparison_id: str, user_id: str, question: str) -> Dict[str, Any]:
        """Ask a natural-language question grounded simultaneously in BOTH reports."""
        if not user_id:
            raise AuthenticationError("Authentication required.")
        if not question or not question.strip():
            raise BadRequestError("Question cannot be empty.")

        comp = postgres_bridge.get_report_comparison(comparison_id, user_id)
        if not comp:
            raise NotFoundError(f"Comparison '{comparison_id}' not found or unauthorized.")

        # Load existing conversation turns first so follow-ups resolve cleanly
        prior_messages = postgres_bridge.list_comparison_messages(comparison_id, user_id) or []
        retrieval_query = question.strip()
        if len(retrieval_query.split()) < 12 and prior_messages:
            last_user = next(
                (
                    str(m.get("content") or "")
                    for m in reversed(prior_messages)
                    if str(m.get("role") or "") == "user"
                ),
                "",
            )
            if last_user:
                retrieval_query = f"{last_user} {retrieval_query}".strip()

        # Re-extract both reports cleanly, falling back to persisted comparison dimensions on restart/deletion
        analysis_meta = comp.get("analysis_json") or {}
        dims = analysis_meta.get("dimensions") or []

        def _fallback_report(side_key: str, default_title: str) -> Dict[str, Any]:
            secs: List[Dict[str, str]] = []
            content_key = "report_a_content" if side_key == "a" else "report_b_content"
            for dim in dims:
                if not isinstance(dim, dict):
                    continue
                txt = str(dim.get(content_key) or "").strip()
                if txt:
                    secs.append({"heading": str(dim.get("title") or "Overview"), "content": txt})
            summary_txt = str(analysis_meta.get("executive_summary") or "").strip()
            if not secs and summary_txt:
                secs.append({"heading": "Executive Summary", "content": summary_txt})
            return {
                "title": default_title,
                "sections": secs or [{"heading": "Overview", "content": f"Summary of {default_title}."}],
            }

        try:
            rep_a = self.extract_report(comp["report_a_id"], comp["report_a_type"], user_id)
        except Exception as exc:
            logger.warning(f"Report A re-extraction unavailable for comparison chat; using stored analysis: {exc}")
            rep_a = _fallback_report("a", str(comp.get("report_a_title") or "Report A"))

        try:
            rep_b = self.extract_report(comp["report_b_id"], comp["report_b_type"], user_id)
        except Exception as exc:
            logger.warning(f"Report B re-extraction unavailable for comparison chat; using stored analysis: {exc}")
            rep_b = _fallback_report("b", str(comp.get("report_b_title") or "Report B"))

        # Retrieve relevant passages from Report A and Report B (bounded for TPM safety)
        passages_a = self._retrieve_relevant_passages(rep_a, retrieval_query, max_k=4, label="Report A")
        passages_b = self._retrieve_relevant_passages(rep_b, retrieval_query, max_k=4, label="Report B")

        context_a = "\n\n".join(f"[Report A: {p['section']}]\n{str(p['passage'])[:850]}" for p in passages_a)[:3500]
        context_b = "\n\n".join(f"[Report B: {p['section']}]\n{str(p['passage'])[:850]}" for p in passages_b)[:3500]

        comp_summary = str(analysis_meta.get("executive_summary") or "").strip()
        key_diffs = comp.get("differences_json") or analysis_meta.get("key_differences") or []
        diff_lines = [
            f"- **{d.get('category', 'Difference')}**: {d.get('description', '')}"
            for d in key_diffs[:5]
            if isinstance(d, dict) and d.get("description")
        ]
        comparison_brief = ""
        if comp_summary or diff_lines:
            comparison_brief = (
                "PRIOR COMPARATIVE AUDIT BRIEF:\n"
                + (f"Executive Summary: {comp_summary}\n" if comp_summary else "")
                + ("Key Differences:\n" + "\n".join(diff_lines) if diff_lines else "")
            )[:1500]

        system_prompt = (
            "You are Quest, a principal comparative research analyst extracting and answering "
            "questions grounded simultaneously in TWO research reports:\n"
            f"- Report A: \"{rep_a['title']}\"\n"
            f"- Report B: \"{rep_b['title']}\"\n\n"
            "STRICT RULES:\n"
            "1. Ground every factual claim in the retrieved excerpts and comparison brief. "
            "Cite explicitly using `[Report A: <section>]` or `[Report B: <section>]`.\n"
            "2. If only one report addresses a point, state clearly which report covers it "
            "and note the omission in the other. If neither covers it, state that explicitly.\n"
            "3. Deliver executive-grade analytical depth in clean GitHub-flavored Markdown:\n"
            "   - Open with a concise blockquote: `> **Executive Takeaway:** ...` directly answering the question.\n"
            "   - Organize detailed findings under `###` subheadings (e.g., `### Direct Evidence Comparison`, "
            "`### Methodological & Sample Nuances`, `### Synthesis & Implications`).\n"
            "   - Use Markdown tables when comparing quantitative figures, populations, or findings side by side.\n"
            "   - Never use raw `$...$` or `$$...$$` LaTeX delimiters; express math cleanly in Unicode or inline code "
            "(e.g., `` `O(N²)` ``, `≥`, `≈`, `×`, `10⁻³`).\n"
            "4. Maintain seamless multi-turn follow-up continuity: resolve pronouns or references "
            "(such as 'elaborate on the first point' or 'which methodology is stronger?') using the "
            "conversation history without repeating prior answers verbatim."
        )

        user_prompt = (
            (f"{comparison_brief}\n\n" if comparison_brief else "")
            + f"Context from Report A ({rep_a['title']}):\n{context_a}\n\n"
            + f"Context from Report B ({rep_b['title']}):\n{context_b}\n\n"
            + f"User Question: {question.strip()}"
        )

        history_turns = [
            {
                "role": str(m.get("role") or "user"),
                "content": str(m.get("content") or ""),
            }
            for m in prior_messages[-6:]
            if m.get("content")
        ]

        # Generate response using ChatService resilient multi-model/provider chain
        reply = ""
        provider_used = "deterministic"
        try:
            reply, provider_used = self._chat_service.complete_messages(
                system_prompt,
                user_prompt,
                history=history_turns or None,
            )
        except Exception as exc:
            logger.warning(f"Dual-report chat LLM chain failed: {exc}")

        if not reply:
            # Deterministic fallback response with citations
            reply = (
                f"### Comparative Synthesis for: \"{question}\"\n\n"
                f"**Report A (\"{rep_a['title']}\"):**\n"
                f"> {passages_a[0]['passage'][:300] if passages_a else 'No direct passage found in Report A.'}\n\n"
                f"**Report B (\"{rep_b['title']}\"):**\n"
                f"> {passages_b[0]['passage'][:300] if passages_b else 'No direct passage found in Report B.'}\n\n"
                "**Analytical Takeaway:** Both reports address this inquiry through their respective frameworks. "
                "Consult the side-by-side methodology analysis above for detailed cross-examination."
            )

        citations = []
        for p in passages_a:
            citations.append({
                "source": "Report A",
                "title": rep_a["title"],
                "section": p["section"],
                "page": p.get("page", 1),
                "snippet": p["passage"][:200],
            })
        for p in passages_b:
            citations.append({
                "source": "Report B",
                "title": rep_b["title"],
                "section": p["section"],
                "page": p.get("page", 1),
                "snippet": p["passage"][:200],
            })

        # Save message pair to persistent conversation history
        user_msg = {
            "message_id": f"msg-{uuid.uuid4().hex[:12]}",
            "comparison_id": comparison_id,
            "owner_id": user_id,
            "role": "user",
            "content": question.strip(),
            "citations": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        asst_msg = {
            "message_id": f"msg-{uuid.uuid4().hex[:12]}",
            "comparison_id": comparison_id,
            "owner_id": user_id,
            "role": "assistant",
            "content": reply,
            "citations": citations,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        postgres_bridge.save_comparison_message(user_msg)
        postgres_bridge.save_comparison_message(asst_msg)

        return {
            "message": reply,
            "citations": citations,
            "provider": provider_used,
            "created_at": asst_msg["created_at"],
        }

    def _retrieve_relevant_passages(
        self, rep: Dict[str, Any], query: str, max_k: int = 3, label: str = "Report"
    ) -> List[Dict[str, Any]]:
        """Score passages in a report based on lexical overlap and semantic headings."""
        q_tokens = set(re.findall(r"\w+", query.lower()))
        passages: List[Dict[str, Any]] = []

        for sec in rep.get("sections", []):
            title = sec.get("title", "General")
            raw_content = sec.get("content", "")
            # Split into paragraphs
            paras = [p.strip() for p in raw_content.split("\n\n") if len(p.strip()) > 30]
            for raw_p in paras:
                page_match = _PAGE_MARKER_RE.search(raw_p)
                page_num = int(page_match.group(1)) if page_match else 1
                cleaned_p = _clean_report_text(raw_p)
                if len(cleaned_p) < 25:
                    continue
                p_tokens = set(re.findall(r"\w+", cleaned_p.lower()))
                overlap = len(q_tokens.intersection(p_tokens))
                passages.append({
                    "score": overlap,
                    "section": title,
                    "passage": cleaned_p,
                    "page": page_num,
                    "report_label": label,
                })

        passages.sort(key=lambda x: x["score"], reverse=True)
        if passages:
            return passages[:max_k]
        fallback_text = _clean_excerpt(rep.get("full_text", ""), 400)
        return [{"score": 0, "section": "General", "passage": fallback_text, "page": 1, "report_label": label}]

    # ── Exporting Comparison Reports ─────────────────────────────────────

    def export(self, comparison_id: str, user_id: str, fmt: str = "pdf") -> Tuple[Path, str, str]:
        """Export the comparison analysis into Markdown, PDF, or DOCX."""
        comp = postgres_bridge.get_report_comparison(comparison_id, user_id)
        if not comp:
            raise NotFoundError(f"Comparison '{comparison_id}' not found.")

        clean_fmt = fmt.strip().lower()
        if clean_fmt not in ("pdf", "docx", "markdown", "md", "txt"):
            clean_fmt = "pdf"
        if clean_fmt == "markdown":
            clean_fmt = "md"

        # Build clean academic paper Markdown document
        title_clean = str(comp.get("title") or "Comparative Research Analysis").replace('"', "'")
        created = str(comp.get("created_at") or "").strip()
        rep_a = str(comp.get("report_a_title") or "Report A")
        rep_b = str(comp.get("report_b_title") or "Report B")
        md_lines = [
            "---",
            f'title: "{title_clean}"',
            f'generated_at: "{created}"' if created else 'generated_at: ""',
            "---",
            "",
            f"# {title_clean}\n",
            f"**Comparative Scope:** *{rep_a}* ({comp.get('report_a_type', 'document')}) vs. *{rep_b}* ({comp.get('report_b_type', 'document')})\n\n",
            "## Executive Comparison Summary\n",
            f"{comp.get('analysis_json', {}).get('executive_summary', 'Comprehensive cross-report comparison.')}\n\n",
            "## Comparative Cross-Examination\n",
        ]

        dims = comp.get("sections_json") or comp.get("analysis_json", {}).get("dimensions", [])
        for d in dims:
            a_txt = str(d.get("report_a_content", "") or "").strip()
            b_txt = str(d.get("report_b_content", "") or "").strip()
            v_txt = str(d.get("comparison_verdict", "") or "").strip()
            if a_txt.startswith("Not specified") and b_txt.startswith("Not specified") and not v_txt:
                continue
            md_lines.append(f"### {d.get('title', 'Analytical Dimension')}\n")
            if a_txt:
                md_lines.append(f"- **Report A ({rep_a}):** {a_txt}\n")
            if b_txt:
                md_lines.append(f"- **Report B ({rep_b}):** {b_txt}\n")
            if v_txt:
                status_label = str(d.get("status", "") or "").replace("_", " ").title()
                suffix = f" *({status_label})*" if status_label else ""
                md_lines.append(f"- **Comparative Assessment:** {v_txt}{suffix}\n\n")

        diffs = comp.get("differences_json") or comp.get("analysis_json", {}).get("key_differences", [])
        if diffs:
            md_lines.append("## Identified Contradictions & Differences\n")
            for diff in diffs:
                md_lines.append(f"### {diff.get('category', 'Discrepancy')} ({diff.get('severity', 'medium')} severity)\n")
                md_lines.append(f"- **Description:** {diff.get('description', '')}\n")
                md_lines.append(f"- **Report A:** {diff.get('report_a_claim', '')}\n")
                md_lines.append(f"- **Report B:** {diff.get('report_b_claim', '')}\n")
                md_lines.append(f"- **Explanation:** {diff.get('explanation', '')}\n")
                md_lines.append(f"- **Resolution:** {diff.get('resolution_notes', '')}\n\n")

        markdown_content = "\n".join(md_lines)

        from app.schemas.requests import ExportRequest
        export_req = ExportRequest(
            topic=comp["title"],
            content=markdown_content,
            format=clean_fmt,
        )
        return self._report_service.export(export_req)
