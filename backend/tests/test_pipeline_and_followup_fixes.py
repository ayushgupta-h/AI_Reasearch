"""Unit & API regression tests for pipeline finalization and multi-workspace follow-up chat."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.factory import create_app
from app.infrastructure.ports import ResearchExecutionRequest
from app.schemas.requests import ResearchRunRequest
from app.security.dependencies import get_current_user
from app.services.chat_service import GROUNDED_SYSTEM_PROMPT, SYSTEM_PROMPT, ChatService
from app.services.research_service import ResearchService


def _test_settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        env={
            "APP_ENV": "test",
            "SHARE_SECRET": "x" * 32,
            "GEMINI_API_KEY": "g-key",
            "GROQ_API_KEY": "r-key",
            "DATABASE_URL": "",
            "REPORTS_DIR": str(tmp_path / "reports"),
            "DATA_DIR": str(tmp_path / "data"),
            "CHROMA_DIR": str(tmp_path / "chroma"),
        }
    )


class TestPipelineRefinedAndNullRecovery:
    def test_refiner_node_preserves_report_on_rate_limit(self) -> None:
        from orchestrator import MultiAgentOrchestrator

        orch = MultiAgentOrchestrator.__new__(MultiAgentOrchestrator)
        orch.max_revisions = 2
        failing_chain = MagicMock()
        failing_chain.invoke.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED")
        orch.refiner_chain = failing_chain

        state = {
            "topic": "DNA storage",
            "report": "# DNA Storage\n\nExisting solid report.",
            "critic_score": 7,
            "revision_count": 0,
            "max_revisions": 2,
            "critic_evaluation": {"actionable_revisions": ["Add citations"]},
            "logs": [],
        }
        out = orch.refiner_node(state)

        assert out["report"] == "# DNA Storage\n\nExisting solid report."
        assert out["status"] == "refined"
        assert out["revision_count"] >= 2

    def test_orchestrator_run_finalizes_refined_status_via_exporter(self) -> None:
        from orchestrator import MultiAgentOrchestrator

        orch = MultiAgentOrchestrator.__new__(MultiAgentOrchestrator)
        orch.provider = "gemini"
        orch.interactive = False
        orch.max_revisions = 1
        orch.approval_threshold = 8
        orch.output_dir = "reports"
        orch.token_budget = 0
        orch.execution_budget_seconds = 0
        orch.require_plan_approval = False
        orch.checkpointer = None
        orch.graph = MagicMock()
        orch.graph.invoke.return_value = {
            "topic": "DNA data storage",
            "status": "refined",
            "report": "# DNA Data Storage\n\nDrafted synthesis.",
            "final_report": "",
        }
        orch.exporter_node = MagicMock(
            return_value={
                "final_report": "# DNA Data Storage\n\nFinalized synthesis.",
                "saved_report_path": "reports/dna.md",
                "status": "completed",
            }
        )

        final_state = orch.run("DNA data storage", session_id="sess-refined-1", user_id="u1")

        orch.exporter_node.assert_called_once()
        assert final_state["status"] == "completed"
        assert "Finalized synthesis" in final_state["final_report"]

    def test_orchestrator_run_handles_none_state_without_typeerror(self) -> None:
        from orchestrator import MultiAgentOrchestrator

        orch = MultiAgentOrchestrator.__new__(MultiAgentOrchestrator)
        orch.provider = "groq"
        orch.interactive = False
        orch.max_revisions = 1
        orch.approval_threshold = 8
        orch.output_dir = "reports"
        orch.token_budget = 0
        orch.execution_budget_seconds = 0
        orch.require_plan_approval = False
        orch.checkpointer = None
        orch.graph = MagicMock()
        orch.graph.invoke.return_value = None

        with pytest.raises(RuntimeError, match="returned no final state"):
            orch.run("DNA data storage", session_id="sess-none-1", user_id="u1")

    def test_research_service_accepts_refined_with_report(self, tmp_path: Path) -> None:
        import queue
        import threading

        settings = _test_settings(tmp_path)
        executor = MagicMock()
        executor.execute.return_value = {
            "topic": "DNA storage",
            "status": "refined",
            "report": "# DNA Storage\n\nComplete analysis.",
            "final_report": "",
            "search_results_raw": [],
        }
        sessions = MagicMock()
        sessions.save_session.return_value = "res-refined-ok"

        svc = ResearchService(
            settings=settings,
            sessions=sessions,
            executor=executor,
        )
        req = ResearchRunRequest(
            topic="DNA storage",
            provider="gemini",
            max_revisions=1,
            approval_threshold=8,
        )
        ev_queue: "queue.Queue" = queue.Queue()
        svc._execute(
            request=req,
            user_id="user-1",
            event_queue=ev_queue,
            research_id="res-refined-ok",
            cancel_event=threading.Event(),
            started=0.0,
        )
        sessions.save_session.assert_called_once()


class TestGroundedDetailedFollowUpChats:
    def test_chat_service_uses_detailed_prompts_and_history(self, tmp_path: Path) -> None:
        assert "180 words" not in SYSTEM_PROMPT.lower()
        assert "executive takeaway" in GROUNDED_SYSTEM_PROMPT.lower()

        service = ChatService(_test_settings(tmp_path))
        captured_messages = []

        def fake_build(provider: str, model_override=None):
            llm = MagicMock()

            def invoke(msgs):
                captured_messages.append(msgs)
                return SimpleNamespace(content="### Detailed Follow-Up\n\n- Expanded point [1].")

            llm.invoke.side_effect = invoke
            return llm

        service._build_llm = fake_build
        reply, provider = service.complete(
            "Elaborate on point 1.",
            context="GENERATED RESEARCH REPORT:\nPoint 1 explains phosphoramidite synthesis [1].",
            history=[
                {"role": "user", "content": "How does DNA data storage encode bits?"},
                {"role": "assistant", "content": "Bases A/C/G/T map binary pairs to nucleotides."},
            ],
        )

        assert provider == "gemini"
        assert "Detailed Follow-Up" in reply
        sent = captured_messages[0]
        assert sent[0] == ("system", GROUNDED_SYSTEM_PROMPT)
        assert any("WORKSPACE RESEARCH CONTEXT" in m[1] for m in sent if m[0] == "system")
        assert ("user", "How does DNA data storage encode bits?") in sent
        assert ("assistant", "Bases A/C/G/T map binary pairs to nucleotides.") in sent
        assert sent[-1] == ("user", "Elaborate on point 1.")

    def test_post_chat_passes_session_and_project_context(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("APP_ENV", "test")
        monkeypatch.setenv("DATABASE_URL", "")
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        app = create_app(settings=_test_settings(tmp_path))
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "owner-chat-1"}

        container = app.state.container
        proj = container.projects.create_project(
            "owner-chat-1",
            SimpleNamespace(
                name="Bio Storage Lab",
                description="Synthesize DNA storage findings",
                research_domain="biotech",
                status=SimpleNamespace(value="active"),
            ),
        )
        proj_id = proj["project_id"]

        captured: dict = {}

        def fake_complete(message: str, *, context=None, history=None, system_prompt=None):
            captured["message"] = message
            captured["context"] = context
            captured["history"] = history
            return "### Project Synthesis\n\nDetailed grounded answer.", "gemini"

        monkeypatch.setattr(container.chat, "complete", fake_complete)
        client = TestClient(app)

        res = client.post(
            "/chat",
            json={
                "project_id": proj_id,
                "message": "Compare our key hypotheses.",
                "history": [
                    {"role": "user", "content": "What is this project about?"},
                    {"role": "assistant", "content": "It investigates DNA storage."},
                ],
            },
        )
        assert res.status_code == 200
        assert "Detailed grounded answer" in res.json()["reply"]
        assert "Bio Storage Lab" in (captured.get("context") or "")
        assert len(captured.get("history") or []) == 2

    def test_comparison_chat_loads_prior_messages_for_followups(self, tmp_path: Path, monkeypatch) -> None:
        from app.infrastructure import postgres_bridge
        from app.services.report_comparison_service import ReportComparisonService

        comp_id = f"cmp-{uuid.uuid4().hex[:10]}"
        owner_id = "user-cmp-followup"
        fake_comp = {
            "comparison_id": comp_id,
            "owner_id": owner_id,
            "report_a_id": "rep-a",
            "report_a_type": "document",
            "report_b_id": "rep-b",
            "report_b_type": "document",
            "analysis_json": {"executive_summary": "Report A uses phosphoramidite; B uses enzymatic synthesis."},
            "differences_json": [{"category": "Method", "description": "Chemical vs enzymatic synthesis."}],
        }
        prior = [
            {"role": "user", "content": "Which synthesis method scales better?", "owner_id": owner_id},
            {"role": "assistant", "content": "Report B highlights longer enzymatic strands.", "owner_id": owner_id},
        ]

        monkeypatch.setattr(postgres_bridge, "get_report_comparison", lambda cid, uid: fake_comp)
        monkeypatch.setattr(postgres_bridge, "list_comparison_messages", lambda cid, uid: prior)
        monkeypatch.setattr(postgres_bridge, "save_comparison_message", lambda msg: None)

        doc_svc = MagicMock()
        session_svc = MagicMock()
        chat_svc = ChatService(_test_settings(tmp_path))
        captured_history = {}

        def fake_complete_messages(sys_p, user_p, history=None):
            captured_history["history"] = history
            return "### Enzymatic Follow-Up\n\nReport B reports higher length yield [Report B: General].", "gemini"

        chat_svc.complete_messages = fake_complete_messages

        svc = ReportComparisonService(
            settings=_test_settings(tmp_path),
            chat_service=chat_svc,
            document_service=doc_svc,
            session_service=session_svc,
            report_service=MagicMock(),
        )
        svc.extract_report = lambda rid, rtype, uid: {
            "id": rid,
            "title": f"Report {rid}",
            "type": rtype,
            "created_at": "2026-12-02",
            "page_count": 3,
            "full_text": "Synthesis findings paragraph with concrete metrics.",
            "sections": [{"title": "Methodology", "content": "Detailed synthesis metrics over 100 cycles."}],
        }

        result = svc.chat(comp_id, owner_id, "Elaborate on that strand length advantage.")

        assert "Enzymatic Follow-Up" in result["message"]
        assert captured_history["history"] is not None
        assert len(captured_history["history"]) == 2
        assert captured_history["history"][0]["content"] == "Which synthesis method scales better?"

    def test_research_run_and_export_accept_detailed_multiline_topics(self) -> None:
        from app.schemas.requests import ExportRequest, ResearchRunRequest

        long_prompt = (
            "Find open AI/ML engineering internships in 2026 with strict criteria:\n"
            "- Location (Bengaluru / Remote India / Global Remote)\n"
            "- Key Tech Stack & Eligibility\n"
            "- Direct Application Link (official career page, YC Work at a Startup, Wellfound, or LinkedIn)\n"
            + ("Include application deadlines, stipend ranges, and verification notes. " * 18)
        )
        assert len(long_prompt) > 900

        req = ResearchRunRequest(topic=long_prompt, research_mode="simple")
        assert len(req.topic) > 900

        exp = ExportRequest(content="# Report\n\nBody text.", topic=long_prompt[:600], format="pdf")
        assert len(exp.topic or "") == 600


class TestPipelineHangAndDeliveryFixes:
    def test_export_pdf_uses_reportlab_by_default_without_weasyprint(self, tmp_path: Path, monkeypatch) -> None:
        import builtins
        import report_exporter

        monkeypatch.delenv("ENABLE_WEASYPRINT", raising=False)
        real_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name == "weasyprint":
                raise AssertionError("weasyprint should not be imported by default")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", guarded_import)
        out_path, engine = report_exporter._export_pdf("# Title\n\nBody with <tag> & **bold** text.", tmp_path / "out.pdf")

        assert engine == "reportlab"
        assert out_path.is_file()
        assert out_path.read_bytes()[:4] == b"%PDF"

    def test_exporter_node_completes_without_pdf_or_docx_blocking(self, tmp_path: Path, monkeypatch) -> None:
        import report_exporter
        from orchestrator import MultiAgentOrchestrator

        monkeypatch.delenv("EXPORT_BINARY_IN_PIPELINE", raising=False)
        monkeypatch.setattr(
            report_exporter,
            "_export_pdf",
            MagicMock(side_effect=AssertionError("_export_pdf must not run synchronously inside exporter_node")),
        )
        monkeypatch.setattr(
            report_exporter,
            "_export_docx",
            MagicMock(side_effect=AssertionError("_export_docx must not run synchronously inside exporter_node")),
        )

        orch = MultiAgentOrchestrator.__new__(MultiAgentOrchestrator)
        orch._publish = MagicMock()

        state = {
            "topic": "Fast export verification",
            "report": "# Fast Export Verification\n\nGrounded synthesis.",
            "output_dir": str(tmp_path),
            "logs": [],
            "search_results_raw": [],
            "source_credibility": [],
            "contradictions": [],
            "critic_score": 9,
            "revision_count": 0,
            "provider": "gemini",
        }
        out = orch.exporter_node(state)

        assert out["status"] == "completed"
        assert Path(out["saved_report_path"]).is_file()
        assert not list(tmp_path.glob("*.pdf"))
        assert not list(tmp_path.glob("*.docx"))

    def test_research_service_emits_complete_even_if_memory_ingestion_blocks(self, tmp_path: Path, monkeypatch) -> None:
        import queue
        import threading
        import time
        from app.services import research_memory_service

        blocker = threading.Event()
        called = threading.Event()

        class SlowMemoryService:
            def store_memory(self, *args, **kwargs):
                called.set()
                blocker.wait(timeout=3.0)

        monkeypatch.setattr(research_memory_service, "ResearchMemoryService", SlowMemoryService)

        sessions = MagicMock()
        executor = MagicMock()
        executor.execute.return_value = {
            "status": "completed",
            "final_report": "# Complete Report\n\nDelivered immediately.",
            "executive_summary": "Long enough executive summary to trigger background memory ingestion safely.",
            "search_results_raw": [{"source_id": "s1", "title": "Paper", "url": "https://example.com"}],
            "claims": [],
            "logs": [],
            "critic_score": 9,
            "revision_count": 0,
        }
        svc = ResearchService(settings=_test_settings(tmp_path), sessions=sessions, executor=executor)
        q_out: "queue.Queue" = queue.Queue()
        cancel = threading.Event()
        req = ResearchRunRequest(topic="Non-blocking SSE test", provider="gemini", research_mode="simple")

        started = time.perf_counter()
        svc.run_blocking(
            request=req,
            user_id="user-1",
            event_queue=q_out,
            research_id="res-fast-1",
            cancel_event=cancel,
        )
        elapsed = time.perf_counter() - started
        blocker.set()

        events = []
        while not q_out.empty():
            events.append(q_out.get_nowait())

        assert elapsed < 1.5
        complete_events = [item for item in events if item and item[0] == "complete"]
        assert len(complete_events) == 1
        assert complete_events[0][1]["final_report"] == "# Complete Report\n\nDelivered immediately."

    def test_citation_validator_respects_max_urls_and_overall_timeout(self, monkeypatch) -> None:
        import time
        from citation_validator import CitationValidator

        validator = CitationValidator(timeout=2.0, max_workers=4, max_urls=3, overall_timeout=0.2)

        def slow_check(url: str):
            time.sleep(1.5)
            raise RuntimeError("should have timed out")

        monkeypatch.setattr(validator, "_check_url", slow_check)
        started = time.perf_counter()
        report = validator.validate_urls([
            "https://one.example.com",
            "https://two.example.com",
            "https://three.example.com",
            "https://four.example.com",
        ])
        elapsed = time.perf_counter() - started

        assert report.total == 3
        assert report.verified == 0
        assert all(r.status_label == "timeout" for r in report.results)
        assert elapsed < 1.0
