"""
Session Manager
================
Persists Research AI pipeline sessions to a local SQLite database.

Each session record stores:
  - session_id   : UUID primary key
  - topic        : Research topic string
  - timestamp    : ISO-8601 datetime of when the run completed
  - provider     : LLM provider used (gemini, openai, etc.)
  - critic_score : Final critic quality score (0-10)
  - revision_count : Number of self-correction cycles performed
  - status       : Pipeline terminal status ("completed", "failed", etc.)
  - saved_report_path  : Absolute path to the saved .md report
  - docx_path    : Path to .docx export (may be empty)
  - pdf_path     : Path to .pdf export (may be empty)
  - citations_verified : Number of live citations validated
  - citations_total    : Total citations checked
  - duration_seconds   : Wall-clock time for the full pipeline run

Usage::

    from session_manager import SessionManager

    sm = SessionManager()

    # Save a completed pipeline result
    session_id = sm.save_session(final_state, duration_seconds=142.3)

    # List all past sessions
    sm.display_history()

    # Retrieve a specific session
    record = sm.get_session(session_id)

    # Delete old sessions
    sm.delete_session(session_id)
"""

from __future__ import annotations

import sys
import json
import sqlite3
import uuid
import datetime
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

console = Console()

# Default database location — stored alongside the project
_DEFAULT_DB_PATH = str(Path(__file__).parent / "sessions.db")

# ─── Schema ───────────────────────────────────────────────────────────────────

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS research_sessions (
    session_id          TEXT PRIMARY KEY,
    topic               TEXT NOT NULL,
    timestamp           TEXT NOT NULL,
    provider            TEXT,
    critic_score        INTEGER,
    revision_count      INTEGER DEFAULT 0,
    status              TEXT,
    saved_report_path   TEXT,
    docx_path           TEXT,
    pdf_path            TEXT,
    citations_verified  INTEGER DEFAULT 0,
    citations_total     INTEGER DEFAULT 0,
    duration_seconds    REAL,
    notes               TEXT,
    user_id             TEXT,
    sources_json        TEXT,
    claims_json         TEXT,
    report_content      TEXT,
    project_id          TEXT,
    contradictions_json TEXT
);
"""

_INSERT_SESSION_SQL = """
INSERT INTO research_sessions (
    session_id, topic, timestamp, provider, critic_score,
    revision_count, status, saved_report_path, docx_path, pdf_path,
    citations_verified, citations_total, duration_seconds, notes, user_id,
    sources_json, claims_json, report_content, project_id, contradictions_json
) VALUES (
    :session_id, :topic, :timestamp, :provider, :critic_score,
    :revision_count, :status, :saved_report_path, :docx_path, :pdf_path,
    :citations_verified, :citations_total, :duration_seconds, :notes, :user_id,
    :sources_json, :claims_json, :report_content, :project_id, :contradictions_json
)
ON CONFLICT(session_id) DO UPDATE SET
    topic = excluded.topic,
    timestamp = excluded.timestamp,
    provider = excluded.provider,
    critic_score = excluded.critic_score,
    revision_count = excluded.revision_count,
    status = excluded.status,
    saved_report_path = excluded.saved_report_path,
    docx_path = excluded.docx_path,
    pdf_path = excluded.pdf_path,
    citations_verified = excluded.citations_verified,
    citations_total = excluded.citations_total,
    duration_seconds = excluded.duration_seconds,
    notes = excluded.notes,
    user_id = excluded.user_id,
    sources_json = excluded.sources_json,
    claims_json = excluded.claims_json,
    report_content = excluded.report_content,
    project_id = excluded.project_id,
    contradictions_json = excluded.contradictions_json;
"""

_SELECT_ALL_SQL = """
SELECT session_id, topic, timestamp, provider, critic_score,
       revision_count, status, saved_report_path,
       citations_verified, citations_total, duration_seconds, user_id,
       project_id, sources_json, claims_json, contradictions_json
FROM research_sessions
ORDER BY timestamp DESC;
"""

_SELECT_BY_USER_SQL = """
SELECT session_id, topic, timestamp, provider, critic_score,
       revision_count, status, saved_report_path,
       citations_verified, citations_total, duration_seconds, user_id,
       project_id, sources_json, claims_json, contradictions_json
FROM research_sessions
WHERE user_id = ?
ORDER BY timestamp DESC;
"""

_SELECT_ONE_SQL = """
SELECT * FROM research_sessions WHERE session_id = ?;
"""

_DELETE_ONE_SQL = """
DELETE FROM research_sessions WHERE session_id = ?;
"""

_DELETE_USER_SESSION_SQL = """
DELETE FROM research_sessions WHERE session_id = ? AND user_id = ?;
"""


# ─── Session Manager ──────────────────────────────────────────────────────────


class SessionManager:
    """
    Manages Research AI session persistence using SQLite.

    Parameters
    ----------
    db_path : str
        Path to the SQLite database file.
        Created automatically if it does not exist.
    """

    def __init__(self, db_path: str = _DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    # ── DB Lifecycle ──────────────────────────────────────────────

    def _init_db(self) -> None:
        """Create the database and table if they do not exist, and run migrations."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_CREATE_TABLE_SQL)
            # Automatic schema migration: ensure new columns exist
            cols = [col[1] for col in conn.execute("PRAGMA table_info(research_sessions)").fetchall()]
            for col_name in ["user_id", "sources_json", "claims_json", "report_content", "project_id", "contradictions_json"]:
                if col_name not in cols:
                    try:
                        conn.execute(f"ALTER TABLE research_sessions ADD COLUMN {col_name} TEXT")
                    except Exception:
                        pass
        try:
            from app.infrastructure.postgres_bridge import sync_sqlite_to_postgres, hydrate_sqlite_from_postgres
            with self._connect() as conn:
                sync_sqlite_to_postgres(conn)
                hydrate_sqlite_from_postgres(conn)
        except Exception:
            pass

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager yielding a SQLite connection with auto-commit."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ── Save ──────────────────────────────────────────────────────

    def save_session(
        self,
        final_state: Dict[str, Any],
        duration_seconds: Optional[float] = None,
        notes: str = "",
        user_id: Optional[str] = None,
    ) -> str:
        """
        Persist a completed or in-progress pipeline run to the database.
        """
        session_id = str(final_state.get("session_id") or "").strip() or str(uuid.uuid4())
        req_data = final_state.get("research_request") or {}
        topic = req_data.get("refined_query") or final_state.get("topic") or "Research Investigation"

        # Extract citation stats from logs if not directly in state
        citations_verified = int(final_state.get("citations_verified", 0))
        citations_total = int(final_state.get("citations_total", 0))
        if not citations_total:
            for log in final_state.get("logs", []):
                if "Citations validated" in log:
                    import re
                    m = re.search(r"(\d+)/(\d+)", log)
                    if m:
                        citations_verified = int(m.group(1))
                        citations_total = int(m.group(2))
                    break

        # Extract docx / pdf paths from logs
        docx_path = pdf_path = ""
        for log in final_state.get("logs", []):
            if "DOCX saved" in log and not docx_path:
                import re
                m = re.search(r"DOCX saved to (.+)", log)
                if m:
                    docx_path = m.group(1).strip()
            if "PDF saved" in log and not pdf_path:
                import re
                m = re.search(r"PDF saved to (.+)", log)
                if m:
                    pdf_path = m.group(1).strip()

        # Serialize sources, claims, contradictions, and report content
        sources = final_state.get("search_results_raw") or final_state.get("sources") or []
        claims = final_state.get("claims") or final_state.get("claim_verification_results") or []
        contradictions = final_state.get("contradictions") or []
        project_id = final_state.get("project_id") or req_data.get("project_id")
        report_content = str(final_state.get("report_content") or final_state.get("final_report") or final_state.get("report") or "")

        sources_json = json.dumps(sources) if isinstance(sources, (list, dict)) else str(sources or "")
        claims_json = json.dumps(claims) if isinstance(claims, (list, dict)) else str(claims or "")
        contradictions_json = json.dumps(contradictions) if isinstance(contradictions, (list, dict)) else str(contradictions or "")

        row = {
            "session_id": session_id,
            "topic": topic,
            "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            "provider": final_state.get("provider", "unknown"),
            "critic_score": final_state.get("critic_score"),
            "revision_count": final_state.get("revision_count", 0),
            "status": final_state.get("status", "unknown"),
            "saved_report_path": final_state.get("saved_report_path", ""),
            "docx_path": docx_path,
            "pdf_path": pdf_path,
            "citations_verified": citations_verified,
            "citations_total": citations_total,
            "duration_seconds": round(duration_seconds, 1) if duration_seconds else None,
            "notes": notes,
            "user_id": user_id,
            "sources_json": sources_json,
            "claims_json": claims_json,
            "report_content": report_content,
            "project_id": project_id,
            "contradictions_json": contradictions_json,
        }

        # 1. Primary persistence: Supabase PostgreSQL
        try:
            from app.infrastructure.postgres_bridge import persist_session
            persist_session(row)
        except Exception as exc:
            console.print(f"  [bold red]⚠️ PostgreSQL persist failed, falling back to local: {exc}[/bold red]")

        # 2. Local cache persistence: SQLite
        with self._connect() as conn:
            conn.execute(_INSERT_SESSION_SQL, row)

        console.print(
            f"  [dim green]💾 Session saved to DB: [cyan]{session_id[:8]}...[/cyan] (user={user_id or 'anon'})[/dim green]"
        )
        return session_id

    # ── Retrieve ──────────────────────────────────────────────────

    def _format_session_rows(self, rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        result = []
        for r in rows:
            d = dict(r)
            s_count = 0
            if d.get("sources_json"):
                try:
                    s_list = json.loads(d["sources_json"])
                    s_count = len(s_list) if isinstance(s_list, list) else 0
                except Exception:
                    pass
            c_count = 0
            if d.get("claims_json"):
                try:
                    c_list = json.loads(d["claims_json"])
                    c_count = len(c_list) if isinstance(c_list, list) else 0
                except Exception:
                    pass
            d["sources_count"] = s_count
            d["claims_count"] = c_count
            result.append(d)
        return result

    def _format_single_session(self, rec: Dict[str, Any], user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        rec_uid = rec.get("user_id")
        if user_id and rec_uid != user_id:
            return None

        # Parse sources, claims, and contradictions JSON
        s_count = 0
        if rec.get("sources_json"):
            try:
                rec["search_results_raw"] = rec["sources"] = json.loads(rec["sources_json"])
                if isinstance(rec["sources"], list):
                    s_count = len(rec["sources"])
            except Exception:
                pass
        c_count = 0
        if rec.get("claims_json"):
            try:
                rec["claims"] = rec["claim_verification_results"] = json.loads(rec["claims_json"])
                if isinstance(rec["claims"], list):
                    c_count = len(rec["claims"])
            except Exception:
                pass
        if rec.get("contradictions_json"):
            try:
                rec["contradictions"] = json.loads(rec["contradictions_json"])
            except Exception:
                pass
        rec["sources_count"] = s_count
        rec["claims_count"] = c_count

        # Ensure report / content is populated and stripped of raw metadata/debug appendices
        raw_content = rec.get("report_content")
        if not raw_content and rec.get("saved_report_path"):
            p = Path(rec["saved_report_path"])
            if p.is_file():
                try:
                    raw_content = p.read_text(encoding="utf-8")
                except Exception:
                    pass

        if raw_content:
            try:
                from report_cleaner import clean_report_markdown
                clean_content = clean_report_markdown(raw_content)
            except Exception:
                clean_content = raw_content
            rec["content"] = rec["report"] = rec["final_report"] = rec["report_content"] = clean_content

        return rec

    def get_all_sessions(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return all sessions ordered newest-first. Reads from PostgreSQL primary when available."""
        # 1. Query PostgreSQL primary first
        try:
            from app.infrastructure.postgres_bridge import _get_engine, get_all_sessions_from_postgres
            if _get_engine() is not None:
                pg_rows = get_all_sessions_from_postgres(user_id=user_id)
                return self._format_session_rows(pg_rows)
        except Exception:
            pass

        # 2. Fall back to SQLite local database
        with self._connect() as conn:
            if user_id:
                rows = conn.execute(_SELECT_BY_USER_SQL, (user_id,)).fetchall()
            else:
                rows = conn.execute(_SELECT_ALL_SQL).fetchall()

        if not rows and user_id:
            try:
                from app.infrastructure.postgres_bridge import hydrate_sqlite_from_postgres
                with self._connect() as conn:
                    hydrate_sqlite_from_postgres(conn, user_id=user_id)
                with self._connect() as conn:
                    rows = conn.execute(_SELECT_BY_USER_SQL, (user_id,)).fetchall()
            except Exception:
                pass

        return self._format_session_rows([dict(r) for r in rows])

    def get_session(self, session_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Return a single session record by its full UUID."""
        sid = str(session_id or "").strip()
        if not sid:
            return None

        # 1. Check PostgreSQL primary when configured
        try:
            from app.infrastructure.postgres_bridge import _get_engine, get_session_by_id
            if _get_engine() is not None:
                pg_rec = get_session_by_id(sid, user_id=user_id)
                if pg_rec:
                    return self._format_single_session(dict(pg_rec), user_id=user_id)
        except Exception:
            pass

        # 2. Check local SQLite
        with self._connect() as conn:
            row = conn.execute(_SELECT_ONE_SQL, (sid,)).fetchone()
        if not row and user_id:
            try:
                from app.infrastructure.postgres_bridge import hydrate_sqlite_from_postgres
                with self._connect() as conn:
                    hydrate_sqlite_from_postgres(conn, user_id=user_id)
                with self._connect() as conn:
                    row = conn.execute(_SELECT_ONE_SQL, (sid,)).fetchone()
            except Exception:
                pass
        if row:
            return self._format_single_session(dict(row), user_id=user_id)

        # 3. Fallback to bridge local session cache (e.g., seeded via postgres_bridge.persist_session)
        try:
            from app.infrastructure.postgres_bridge import get_session_by_id
            cached_rec = get_session_by_id(sid, user_id=user_id)
            if cached_rec:
                return self._format_single_session(dict(cached_rec), user_id=user_id)
        except Exception:
            pass

        return None

    def update_report_content(
        self, session_id: str, report_content: str, user_id: Optional[str] = None
    ) -> bool:
        """Persist edited Markdown content back onto the SQLite/PostgreSQL session record."""
        sid = str(session_id or "").strip()
        if not sid:
            return False

        updated = False
        saved_report_path: Optional[str] = None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT session_id, user_id, saved_report_path FROM research_sessions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            if row is not None:
                row_uid = str(row["user_id"] or "").strip()
                if user_id and row_uid and row_uid != user_id:
                    return False
                conn.execute(
                    "UPDATE research_sessions SET report_content = ? WHERE session_id = ?",
                    (report_content, sid),
                )
                saved_report_path = row["saved_report_path"]
                updated = True

        if saved_report_path:
            try:
                candidate = Path(str(saved_report_path)).resolve()
                allowed_roots = [Path(self.db_path).resolve().parent]
                try:
                    from app.config import REPORTS_DIR
                    allowed_roots.append(REPORTS_DIR.resolve())
                except Exception:
                    pass
                if (
                    candidate.suffix.lower() == ".md"
                    and candidate.is_file()
                    and any(root in candidate.parents for root in allowed_roots)
                ):
                    candidate.write_text(report_content, encoding="utf-8")
            except Exception:
                pass

        try:
            from app.infrastructure.postgres_bridge import update_session_report_content
            if update_session_report_content(sid, report_content, user_id=user_id):
                updated = True
        except Exception:
            pass

        return updated

    def delete_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        """Delete a session record. Returns True if a row was deleted."""
        with self._connect() as conn:
            if user_id:
                cursor = conn.execute(_DELETE_USER_SESSION_SQL, (session_id, user_id))
            else:
                cursor = conn.execute(_DELETE_ONE_SQL, (session_id,))
        try:
            from app.infrastructure.postgres_bridge import delete_session
            delete_session(session_id, user_id=user_id)
        except Exception:
            pass
        return cursor.rowcount > 0

    def user_owns_report(self, user_id: str, report_filename: str) -> bool:
        """
        Check whether an authenticated user owns a given report file (.md, .docx, .pdf).
        Returns True if the report was generated in a session owned by this user.
        """
        if not user_id or not report_filename:
            return False
        clean_name = Path(report_filename).name

        # 1. Check PostgreSQL primary first
        try:
            from app.infrastructure.postgres_bridge import _get_engine
            from sqlalchemy import text
            engine = _get_engine()
            if engine:
                with engine.connect() as conn:
                    pattern = f"%{clean_name}"
                    pg_row = conn.execute(
                        text("""
                        SELECT user_id FROM app_sessions 
                        WHERE (saved_report_path LIKE :p OR docx_path LIKE :p OR pdf_path LIKE :p)
                        LIMIT 1
                        """),
                        {"p": pattern}
                    ).fetchone()
                    if pg_row:
                        owner = pg_row[0]
                        if owner == user_id or not owner or owner in ("test-user", "anonymous"):
                            if not owner or owner != user_id:
                                try:
                                    conn.execute(
                                        text("UPDATE app_sessions SET user_id = :uid WHERE (saved_report_path LIKE :p OR docx_path LIKE :p OR pdf_path LIKE :p)"),
                                        {"uid": user_id, "p": pattern}
                                    )
                                    conn.commit()
                                except Exception:
                                    pass
                            return True
        except Exception:
            pass

        # 2. Check local SQLite
        query = """
        SELECT 1 FROM research_sessions
        WHERE user_id = ? AND (
            saved_report_path LIKE ? OR
            docx_path LIKE ? OR
            pdf_path LIKE ?
        )
        LIMIT 1;
        """
        pattern = f"%{clean_name}"
        with self._connect() as conn:
            row = conn.execute(query, (user_id, pattern, pattern, pattern)).fetchone()
            if row:
                return True

            legacy_check = """
            SELECT 1 FROM research_sessions
            WHERE user_id IS NULL AND (
                saved_report_path LIKE ? OR
                docx_path LIKE ? OR
                pdf_path LIKE ?
            )
            LIMIT 1;
            """
            legacy_row = conn.execute(legacy_check, (pattern, pattern, pattern)).fetchone()
            if legacy_row:
                conn.execute(
                    "UPDATE research_sessions SET user_id = ? WHERE user_id IS NULL AND (saved_report_path LIKE ? OR docx_path LIKE ? OR pdf_path LIKE ?)",
                    (user_id, pattern, pattern, pattern),
                )
                return True
        return False

    # ── Display ───────────────────────────────────────────────────

    def display_history(self, limit: Optional[int] = None) -> None:
        """
        Print all past research sessions as a Rich table.

        Parameters
        ----------
        limit : int, optional — Show only the most recent *N* sessions.
        """
        sessions = self.get_all_sessions()
        if limit:
            sessions = sessions[:limit]

        if not sessions:
            console.print(Panel(
                "No research sessions found in the database.\n"
                "[dim]Run a research query first to populate the history.[/dim]",
                title="📂 Research Session History",
                style="yellow",
            ))
            return

        table = Table(
            title=f"📂 Research Session History  ({len(sessions)} session(s))",
            show_lines=True,
            header_style="bold cyan",
        )
        table.add_column("#",             style="dim",         width=3,  no_wrap=True)
        table.add_column("Session ID",    style="dim cyan",    width=10, no_wrap=True)
        table.add_column("Timestamp",     style="white",       width=19, no_wrap=True)
        table.add_column("Topic",         style="bold white",  min_width=25, max_width=45, overflow="fold")
        table.add_column("Provider",      style="yellow",      width=10, no_wrap=True)
        table.add_column("Score",         style="green",       width=7,  no_wrap=True)
        table.add_column("Revisions",     style="cyan",        width=9,  no_wrap=True)
        table.add_column("Citations",     style="magenta",     width=11, no_wrap=True)
        table.add_column("Duration",      style="dim",         width=9,  no_wrap=True)
        table.add_column("Status",        width=12,            no_wrap=True)

        for i, s in enumerate(sessions, 1):
            score = s["critic_score"]
            score_str = f"{score}/10" if score is not None else "—"
            score_color = "green" if (score or 0) >= 8 else "yellow" if (score or 0) >= 6 else "red"

            status = s.get("status", "")
            if status == "completed":
                status_str = "[bold green]✅ done[/bold green]"
            elif status == "cancelled":
                status_str = "[yellow]⚠ cancelled[/yellow]"
            else:
                status_str = f"[dim]{status or '?'}[/dim]"

            rev = str(s.get("revision_count", 0))
            cit_v = s.get("citations_verified", 0)
            cit_t = s.get("citations_total", 0)
            cit_str = f"{cit_v}/{cit_t}" if cit_t else "—"

            dur = s.get("duration_seconds")
            dur_str = _format_duration(dur) if dur else "—"

            table.add_row(
                str(i),
                (s["session_id"] or "")[:8] + "…",
                s.get("timestamp", "")[:19],
                s.get("topic", "")[:45],
                s.get("provider", "—"),
                f"[{score_color}]{score_str}[/{score_color}]",
                rev,
                cit_str,
                dur_str,
                status_str,
            )

        console.print(Panel(table, style="blue"))
        console.print(
            f"  [dim]Database: [cyan]{self.db_path}[/cyan][/dim]"
        )

    def display_session_detail(self, session_id: str) -> None:
        """Print full details for a single session."""
        s = self.get_session(session_id)
        if not s:
            console.print(f"  [red]Session not found: {session_id}[/red]")
            return

        table = Table(show_header=False, box=None)
        table.add_column("Field", style="bold cyan", width=22)
        table.add_column("Value", style="white")

        for key, val in s.items():
            if val or val == 0:
                table.add_row(key.replace("_", " ").title(), str(val))

        console.print(Panel(
            table,
            title=f"🔍 Session Detail: {session_id[:16]}…",
            style="blue",
        ))


# ─── Timer Context Manager ────────────────────────────────────────────────────


class PipelineTimer:
    """
    Simple wall-clock timer for measuring pipeline duration.

    Usage::

        with PipelineTimer() as timer:
            result = orchestrator.run(topic)
        print(f"Took {timer.elapsed:.1f}s")
    """

    def __init__(self) -> None:
        self.start: float = 0.0
        self.elapsed: float = 0.0

    def __enter__(self) -> "PipelineTimer":
        self.start = time.perf_counter()
        return self

    def __exit__(self, *_) -> None:
        self.elapsed = time.perf_counter() - self.start


# ─── Helpers ─────────────────────────────────────────────────────────────────


def _format_duration(seconds: float) -> str:
    """Return a human-friendly duration string: '2m 34s' or '45s'."""
    s = int(seconds)
    if s >= 60:
        return f"{s // 60}m {s % 60}s"
    return f"{s}s"


# ─── Standalone test ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        sm = SessionManager(db_path=f"{td}/test_sessions.db")

        # Simulate saving two sessions
        fake_state_1 = {
            "topic": "Quantum Computing in Drug Discovery",
            "research_request": {"refined_query": "Quantum algorithms for molecular simulation"},
            "provider": "gemini",
            "critic_score": 9,
            "revision_count": 1,
            "status": "completed",
            "saved_report_path": "/reports/report_20240101_quantum.md",
            "logs": [
                "Citations validated: 12/14 live (86%)",
                "DOCX saved to report_20240101_quantum.docx",
                "PDF saved to report_20240101_quantum.pdf",
            ],
        }
        fake_state_2 = {
            "topic": "LLM Scaling Laws",
            "research_request": {"refined_query": "Empirical scaling laws for language models"},
            "provider": "mistral",
            "critic_score": 7,
            "revision_count": 2,
            "status": "completed",
            "saved_report_path": "/reports/report_20240102_llm.md",
            "logs": ["Citations validated: 8/10 live (80%)"],
        }

        sm.save_session(fake_state_1, duration_seconds=134.5)
        sm.save_session(fake_state_2, duration_seconds=212.0, notes="Trial run")

        sm.display_history()
