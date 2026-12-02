"""Regression tests verifying every ServiceContainer property and wiring."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.factory import create_app
from app.security.dependencies import get_current_user
from app.services.container import ServiceContainer


def test_all_container_services_instantiate_cleanly(tmp_path: Path) -> None:
    settings = dataclasses.replace(
        get_settings(),
        app_env="test",
        database_url="",
        reports_dir=tmp_path / "reports",
        exports_dir=tmp_path / "reports" / "exports",
        sessions_db_path=tmp_path / "sessions.db",
        chroma_dir=tmp_path / "chroma",
        log_file=None,
    )
    settings.ensure_directories()
    container = ServiceContainer(settings)

    try:
        # Exercise every service & repository property to guard against NameError/TypeError.
        assert container.sessions is not None
        assert container.reports is not None
        assert container.chat is not None
        assert container.research is not None
        assert container.report_management is not None
        assert container.projects is not None
        assert container.documents is not None
        assert container.document_chat is not None
        assert container.report_comparison is not None
        assert container.agent_history is not None
        assert container.event_journal is not None
        assert container.research_stream is not None
        assert container.storage_service is not None
        assert container.cache is not None
        assert container.database is not None
        assert container.jobs is not None
        assert container.storage is not None
        assert container.events is not None
        assert container.source_credibility_service is not None
        assert container.source_credibility_repository is not None
        assert container.contradiction_service is not None
        assert container.contradiction_repository is not None
        assert container.claim_repository is not None
        assert container.completeness_repository is not None
        assert container.completeness_service is not None
        assert container.source_repository is not None
        assert container.source_service is not None
        assert container.notification_repository is not None
        assert container.notification_service is not None
        assert container.memory_service is not None
        assert container.review_repository is not None
        assert container.review_service is not None
        assert container.usage is not None
        assert container.monitoring is not None
        assert container.health is not None
        assert container.report_generator is not None
        assert container.research_executor is not None
    finally:
        container.shutdown()


def test_previously_crashing_routes_return_valid_http_responses(tmp_path: Path) -> None:
    settings = dataclasses.replace(
        get_settings(),
        app_env="test",
        database_url="",
        reports_dir=tmp_path / "reports",
        exports_dir=tmp_path / "reports" / "exports",
        sessions_db_path=tmp_path / "sessions.db",
        chroma_dir=tmp_path / "chroma",
        log_file=None,
    )
    application = create_app(settings)
    application.dependency_overrides[get_current_user] = lambda: {"user_id": "wiring-user"}

    with TestClient(application, raise_server_exceptions=False) as client:
        assert client.get("/memory").status_code == 200
        assert client.get("/memory/stats").status_code == 200
        assert client.get("/knowledge").status_code == 200
        assert client.get("/notifications").status_code == 200
        assert client.get("/notifications/unread").status_code == 200
        assert client.get("/usage/summary").status_code == 200
        assert client.get("/usage/providers").status_code == 200
        assert client.get("/usage/models").status_code == 200
        comp = client.post(
            "/research/0123456789abcdef0123456789abcdef/completeness/evaluate",
            json={
                "topic": "Test topic",
                "claims": [],
                "verification_results": [],
                "contradictions": [],
                "sources": [],
            },
        )
        assert comp.status_code in (200, 404)
