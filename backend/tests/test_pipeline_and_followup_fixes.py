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


class TestLowRamProductionSafeguards:
    def test_lightweight_rag_retrieve_ranks_relevant_passages_without_chroma(self) -> None:
        from knowledge_base import lightweight_rag_retrieve

        search_results = [
            {
                "title": "YC Work at a Startup AI Internships",
                "snippet": "Apply directly on workatastartup.com for Bengaluru and remote ML internships.",
                "url": "https://www.workatastartup.com/jobs",
                "source_name": "tavily",
            },
            {
                "title": "Unrelated Gardening Guide",
                "snippet": "Water tomatoes every morning in warm summer climates.",
                "url": "https://garden.example.com/tomatoes",
                "source_name": "ddg",
            },
        ]
        scraped_pages = [
            {
                "url": "https://careers.example.ai/ml-intern",
                "title": "AI/ML Engineering Intern 2026",
                "content": "Requirements: PyTorch, LLM fine-tuning, open to B.Tech final-year students in Bengaluru.",
                "engine": "httpx",
            }
        ]
        total_chunks, rag_parts = lightweight_rag_retrieve(
            ["AI ML internship Bengaluru PyTorch"],
            search_results,
            scraped_pages,
            k=2,
            max_chars_per_query=2000,
        )

        assert total_chunks >= 3
        assert len(rag_parts) == 1
        assert "PyTorch" in rag_parts[0]
        assert "tomatoes" not in rag_parts[0]

    def test_reader_node_caps_scraped_page_size_and_count(self, monkeypatch) -> None:
        from orchestrator import MultiAgentOrchestrator
        from app.services import crawl4ai_scraper

        huge_text = "word " * 12_000  # ~60 KB per page
        fake_pages = [
            SimpleNamespace(
                url=f"https://example.com/page-{i}",
                title=f"Page {i}",
                content=huge_text,
                word_count=12_000,
                engine="httpx",
                success=True,
            )
            for i in range(40)
        ]
        fake_batch = SimpleNamespace(
            pages=fake_pages,
            attempted=40,
            succeeded=40,
            failed=0,
            engine="httpx",
            elapsed_seconds=0.5,
        )
        fake_scraper = MagicMock()
        fake_scraper.scrape_urls_sync.return_value = fake_batch
        monkeypatch.setattr("orchestrator.Crawl4AIScraperService", lambda _settings: fake_scraper)

        orch = MultiAgentOrchestrator.__new__(MultiAgentOrchestrator)
        orch._publish = MagicMock()
        orch.llm = MagicMock()
        orch.llm.invoke.return_value = SimpleNamespace(content="Synthesized digest")

        out = orch.reader_node({
            "topic": "AI engineering internships",
            "research_mode": "deep",
            "research_request": {"refined_query": "AI engineering internships"},
            "top_urls": [f"https://example.com/page-{i}" for i in range(40)],
            "search_results": "",
            "logs": [],
        })

        assert len(out["scraped_pages"]) <= 25
        assert all(len(p["content"]) <= 3500 for p in out["scraped_pages"])
        assert sum(len(p["content"]) for p in out["scraped_pages"]) <= 95_000

    def test_rag_node_skips_chromadb_in_production_without_cloud_chroma(self, monkeypatch) -> None:
        import builtins
        from orchestrator import MultiAgentOrchestrator

        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.delenv("CHROMA_API_KEY", raising=False)
        monkeypatch.delenv("ENABLE_LOCAL_CHROMA", raising=False)

        real_import = builtins.__import__

        def guard_chromadb(name, *args, **kwargs):
            if name == "chromadb" or name.startswith("chromadb."):
                raise AssertionError("chromadb must not be imported in low-RAM production mode")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", guard_chromadb)

        orch = MultiAgentOrchestrator.__new__(MultiAgentOrchestrator)
        out = orch.rag_node({
            "topic": "AI startups hiring interns",
            "research_request": {
                "refined_query": "AI startups hiring interns",
                "sub_queries": ["YC AI startups engineering intern"],
                "focus_areas": ["Bengaluru"],
            },
            "search_results_raw": [
                {
                    "title": "YC Startup AI Internships",
                    "snippet": "Remote and Bengaluru AI engineering internships open for 2026.",
                    "url": "https://www.workatastartup.com/interns",
                    "source_name": "tavily",
                }
            ],
            "scraped_pages": [],
            "scraped_content": "",
            "logs": [],
        })

        assert out["status"] == "rag_completed"
        assert "YC Startup AI Internships" in out["rag_context"]

    def test_checkpointer_put_avoids_memory_leak_and_get_tuple(self) -> None:
        from app.checkpointing.postgres_checkpointer import PostgresCheckpointer

        class _MockResult:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        class _MockConn:
            def __init__(self):
                self.queries = []

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=()):
                self.queries.append((sql, params))
                if "SELECT checkpoint_id" in sql:
                    return _MockResult([("parent-cp-0",)])
                return _MockResult([])

            def commit(self):
                pass

        class _MockEngine:
            def __init__(self):
                self.conn = _MockConn()

            def connect(self):
                return self.conn

        engine = _MockEngine()
        cp = PostgresCheckpointer(engine=engine)
        cp.get_tuple = MagicMock(side_effect=AssertionError("put() should not call get_tuple()"))

        saved = cp.put(
            {"configurable": {"thread_id": "t-1", "owner_id": "u-1"}},
            {"id": "cp-new", "v": 1, "channel_values": {"topic": "x"}},
            {"step": 1},
            {},
        )

        assert saved["configurable"]["checkpoint_id"] == "cp-new"
        assert cp._memory_store == {}
        insert_params = [p for sql, p in engine.conn.queries if "INSERT INTO langgraph_checkpoints" in sql][0]
        assert insert_params[3] == "parent-cp-0"

    def test_memory_service_disables_chroma_only_in_low_ram_production(self) -> None:
        from app.services.research_memory_service import ResearchMemoryService

        prod_local = Settings.from_env(
            env={"APP_ENV": "production", "SHARE_SECRET": "x" * 32, "DATABASE_URL": ""}
        )
        prod_cloud = Settings.from_env(
            env={
                "APP_ENV": "production",
                "SHARE_SECRET": "x" * 32,
                "DATABASE_URL": "",
                "CHROMA_API_KEY": "ck-1",
                "CHROMA_TENANT": "tenant-1",
                "CHROMA_DATABASE": "db-1",
            }
        )
        dev_local = _test_settings(Path("."))

        assert ResearchMemoryService(settings=prod_local)._use_chroma() is False
        assert ResearchMemoryService(settings=prod_cloud)._use_chroma() is True
        assert ResearchMemoryService(settings=dev_local)._use_chroma() is True

    def test_monitoring_service_skips_chromadb_in_low_ram_production(self, monkeypatch, tmp_path: Path) -> None:
        import builtins
        from app.services.monitoring_service import MonitoringService

        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.delenv("CHROMA_API_KEY", raising=False)
        monkeypatch.delenv("ENABLE_LOCAL_CHROMA", raising=False)

        real_import = builtins.__import__

        def guard_chromadb(name, *args, **kwargs):
            if name == "chromadb" or name.startswith("chromadb."):
                raise AssertionError("chromadb must not be imported by MonitoringService in low-RAM production")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", guard_chromadb)

        prod_settings = Settings.from_env(
            env={
                "APP_ENV": "production",
                "SHARE_SECRET": "x" * 32,
                "DATABASE_URL": "",
                "REPORTS_DIR": str(tmp_path / "reports"),
                "CHROMA_DIR": str(tmp_path / "chroma"),
            }
        )
        svc = MonitoringService(settings=prod_settings)
        infra = {c.id: c for c in svc.get_infrastructure(force_refresh=True)}
        storage = svc.get_storage()

        assert infra["chromadb"].status == "operational"
        assert "Low-RAM Production" in infra["chromadb"].details.get("storage_mode", "")
        assert "Low-RAM Production" in storage.chromadb.get("storage_mode", "")

    def test_document_chat_and_upload_skip_chromadb_in_low_ram_production(self, monkeypatch, tmp_path: Path) -> None:
        from app.services.document_chat_service import DocumentChatService
        from app.services.research_memory_service import ResearchMemoryService

        prod_settings = Settings.from_env(
            env={
                "APP_ENV": "production",
                "SHARE_SECRET": "x" * 32,
                "DATABASE_URL": "",
                "REPORTS_DIR": str(tmp_path / "reports"),
                "CHROMA_DIR": str(tmp_path / "chroma"),
            }
        )
        mem_svc = ResearchMemoryService(settings=prod_settings)
        monkeypatch.setattr(
            "app.services.research_memory_service.ResearchMemoryStore",
            MagicMock(side_effect=AssertionError("ResearchMemoryStore must not be constructed in low-RAM prod")),
        )
        assert mem_svc.add_document_chunks(
            user_id="u1",
            document_id="d1",
            filename="paper.pdf",
            chunks=["chunk 1"],
        ) == 0

        repo = MagicMock()
        repo.get_conversation.return_value = {"conversation_id": "conv-1"}
        repo.get_messages.return_value = []
        repo.add_message.side_effect = lambda **kw: {"message_id": "m1", "created_at": "2026-12-13", **kw}
        doc_svc = MagicMock()
        doc_svc.get_document.return_value = {"original_filename": "paper.pdf", "project_id": None}
        chat_svc = MagicMock()
        chat_svc.settings = prod_settings
        chat_svc.provider_chain.return_value = ["gemini"]
        chat_svc._build_llm.return_value.invoke.return_value = SimpleNamespace(
            content="### Findings\n\nRanked PostgreSQL chunk answer [1]."
        )

        dc = DocumentChatService(
            repository=repo,
            document_service=doc_svc,
            chat_service=chat_svc,
            settings=prod_settings,
        )
        assert dc._use_chroma() is False
        monkeypatch.setattr(
            "app.services.document_chat_service.ResearchMemoryStore",
            MagicMock(side_effect=AssertionError("DocumentChatService must not instantiate ResearchMemoryStore")),
        )
        monkeypatch.setattr(
            "app.infrastructure.postgres_bridge.get_document_chunks",
            lambda did, uid: [
                {"content": "Unrelated filler paragraph.", "page_number": 1},
                {"content": "CRISPR Cas9 off-target editing rate reduced to 0.2% in trials.", "page_number": 4},
            ],
        )

        res = dc.chat_with_document(
            user_id="u1",
            document_id="d1",
            question="What was the CRISPR off-target rate?",
            conversation_id="conv-1",
        )
        assert "Ranked PostgreSQL chunk answer" in res["answer"]
        assert res["citations"][0]["page_number"] == 4

    @pytest.mark.asyncio
    async def test_crawl4ai_scraper_extract_and_stream_respect_byte_limits(self) -> None:
        import httpx
        from unittest.mock import patch
        from app.services.crawl4ai_scraper import Crawl4AIScraperService, _extract_html_text

        giant_html = "<html><head><title>Big</title></head><body><p>" + ("A" * 600_000) + "</p><p>TAIL_MARKER</p></body></html>"
        title, extracted = _extract_html_text(giant_html, max_chars=2000)
        assert title == "Big"
        assert "TAIL_MARKER" not in extracted

        # Verify streamed download caps payload cleanly at max_html_bytes
        big_body = "<html><body><p>" + ("Evidence token " * 8000) + "</p></body></html>"
        transport = httpx.MockTransport(lambda req: httpx.Response(200, content=big_body.encode("utf-8")))
        orig_client = httpx.AsyncClient

        settings = Settings(scraper_max_chars_per_page=8000, app_env="production")
        scraper = Crawl4AIScraperService(settings)
        with patch(
            "app.services.crawl4ai_scraper.httpx.AsyncClient",
            side_effect=lambda *a, **kw: orig_client(*a, **{**kw, "transport": transport}),
        ):
            pages = await scraper._scrape_via_httpx(["https://example.com/huge"], max_html_bytes=1024)

        assert len(pages) == 1
        assert pages[0].success is True
        assert len(pages[0].content) <= 1024


class TestHistoryIsolationAndAcademicExports:
    def test_session_queries_strictly_isolate_new_users_from_null_and_test_rows(self, monkeypatch) -> None:
        from app.infrastructure import postgres_bridge
        from session_manager import SessionManager

        captured_sql: list[str] = []

        class _FakeResult:
            def mappings(self):
                return self

            def fetchall(self):
                return []

            def first(self):
                return None

        class _FakeConn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, stmt, params=None):
                captured_sql.append(str(stmt))
                return _FakeResult()

        class _FakeEngine:
            def connect(self):
                return _FakeConn()

            def begin(self):
                return _FakeConn()

        monkeypatch.setattr(postgres_bridge, "_SCHEMA_INITIALIZED", True)
        monkeypatch.setattr(postgres_bridge, "_get_engine", lambda: _FakeEngine())

        assert postgres_bridge.get_all_sessions_from_postgres(user_id="new-user-123") == []
        assert postgres_bridge.get_session_by_id("sess-1", user_id="new-user-123") is None
        assert captured_sql
        for sql in captured_sql:
            assert "IS NULL" not in sql.upper()
            assert "user_id = :uid" in sql

        sm = SessionManager.__new__(SessionManager)
        assert sm._format_single_session({"session_id": "s1", "user_id": None}, user_id="new-user-123") is None
        assert sm._format_single_session({"session_id": "s1", "user_id": "test-user"}, user_id="new-user-123") is None
        assert sm._format_single_session({"session_id": "s1", "user_id": "anonymous"}, user_id="new-user-123") is None
        assert sm._format_single_session({"session_id": "s1", "user_id": "other-user"}, user_id="new-user-123") is None
        assert sm._format_single_session({"session_id": "s1", "user_id": "new-user-123"}, user_id="new-user-123") is not None

    def test_session_export_endpoint_and_report_fallback_work_without_sqlite_report(self, tmp_path: Path, monkeypatch) -> None:
        from app.infrastructure import postgres_bridge
        from app.schemas.report_management import ReportExportRequest
        from app.services.container import get_report_service, get_session_service
        from app.services.report_management_service import ReportManagementService
        from app.services.report_service import ReportService
        from app.repositories.reports import ReportRepository
        from app.infrastructure.local_storage import LocalObjectStorage
        from app.infrastructure.sqlite_database import SQLiteDatabase

        settings = _test_settings(tmp_path)
        app = create_app(settings)
        owner = "user-export-123"
        hyphen_sid = "11111111-2222-3333-4444-555555555555"

        fake_session = {
            "session_id": hyphen_sid,
            "user_id": owner,
            "topic": "DNA and RNA Structural Differences",
            "timestamp": "2026-12-13T10:00:00",
            "critic_score": 9,
            "sources_count": 12,
            "citations_verified": 8,
            "citations_total": 9,
            "status": "completed",
            "report_content": (
                "# DNA and RNA Structural Differences\n\n"
                "## Abstract\n\n"
                "DNA stores genetic blueprints with deoxyribose, whereas RNA uses ribose [1].\n\n"
                "## References\n\n"
                "1. [Nature Molecular Biology](https://example.org/dna?view=full&id=7)\n"
            ),
        }

        fake_session_svc = MagicMock()
        fake_session_svc.get_session.side_effect = (
            lambda sid, user_id=None: fake_session if (sid == hyphen_sid and user_id == owner) else None
        )
        app.dependency_overrides[get_current_user] = lambda: {"user_id": owner}
        app.dependency_overrides[get_session_service] = lambda: fake_session_svc
        app.dependency_overrides[get_report_service] = lambda: ReportService(settings, fake_session_svc)

        client = TestClient(app)
        for fmt, magic in (("pdf", b"%PDF"), ("docx", b"PK"), ("md", b"# ")):
            res = client.post(
                f"/sessions/{hyphen_sid}/export",
                json={"format": fmt, "citation_style": "apa"},
            )
            assert res.status_code == 200, res.text
            assert magic in res.content[:64]

        # Also verify ReportManagementService.export_report falls back to PostgreSQL when SQLite repo is empty
        monkeypatch.setattr(
            postgres_bridge,
            "get_session_by_id",
            lambda rid, user_id=None: fake_session if (rid == hyphen_sid and user_id == owner) else None,
        )
        db = SQLiteDatabase(settings.sessions_db_path)
        repo = ReportRepository(db)
        rm = ReportManagementService(
            repository=repo,
            storage=LocalObjectStorage(settings.reports_dir),
            exporter=ReportService(settings, fake_session_svc),
        )
        path, fname, _mt = rm.export_report(hyphen_sid, owner, ReportExportRequest(format="pdf"))
        assert path.is_file()
        assert path.read_bytes()[:4] == b"%PDF"

    def test_academic_paper_pdf_and_docx_rendering(self, tmp_path: Path) -> None:
        import zipfile
        from report_exporter import ReportExporter

        academic_md = """---
title: "Comparative Analysis of DNA & RNA Secondary Structures"
generated_at: "2026-12-13T10:00:00"
critic_score: 9/10
sources_analyzed: 14
citations_verified: 6
citations_checked: 6
---

# Comparative Analysis of DNA & RNA Secondary Structures

## Abstract

Deoxyribonucleic acid (**DNA**) and ribonucleic acid (**RNA**) carry *distinct* sugar backbones [1].

## Experimental Evidence

> RNA hydrolysis accelerates under alkaline conditions due to the reactive 2'-hydroxyl group [2].

| Molecule | Sugar | Typical Strandedness | Link |
| --- | --- | --- | --- |
| DNA | Deoxyribose | Double-stranded | [Ref A](https://example.org/dna?a=1&b=2) |
| RNA | Ribose | Single-stranded | [Ref B](https://example.org/rna?x=3&y=4) |

## References

1. [Watson & Crick Study](https://example.org/paper1?id=1&ref=wc)
2. [Alkaline Hydrolysis Kinetics](https://example.org/paper2?id=2&ref=hk)
"""
        exporter = ReportExporter()
        pdf_path = exporter.export_single(academic_md, "pdf", tmp_path / "paper.pdf")
        docx_path = exporter.export_single(academic_md, "docx", tmp_path / "paper.docx")

        pdf_bytes = pdf_path.read_bytes()
        assert pdf_bytes[:4] == b"%PDF"
        assert len(pdf_bytes) > 2000

        with zipfile.ZipFile(docx_path) as zf:
            names = set(zf.namelist())
            assert "word/document.xml" in names
            assert any(n.startswith("word/header") for n in names)
            assert any(n.startswith("word/footer") for n in names)
            doc_xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
            assert "RESEARCH PAPER" in doc_xml
            assert "Comparative Analysis of DNA &amp; RNA Secondary Structures" in doc_xml
            assert "Document Metadata" not in doc_xml
