"""
backend/tests/test_report_comparison.py
=======================================
End-to-end tests for Report Comparison & Analysis Service and API.
Tests Scenarios A, B, and C, dual-report chat, persistence, authorization, and export.
"""

import json
import uuid
import pytest
from fastapi.testclient import TestClient

from app.factory import create_app
from app.infrastructure import postgres_bridge
from app.security.dependencies import get_current_user


_CURRENT_TEST_USER = {"user_id": "user_111", "email": "user1@example.com"}


def override_get_current_user():
    return _CURRENT_TEST_USER


@pytest.fixture
def client():
    app = create_app()
    app.dependency_overrides[get_current_user] = override_get_current_user
    return TestClient(app)


def _upload_unique_doc(client, name: str, content: str) -> str:
    """Upload a document with unique content to prevent 409 SHA-256 duplicates."""
    unique_content = f"{content}\n\nSeed: {uuid.uuid4().hex}".encode("utf-8")
    res = client.post(
        "/documents/upload",
        files={"file": (name, unique_content, "text/plain")},
    )
    if res.status_code == 201:
        return res.json().get("document_id") or res.json().get("id")
    assert res.status_code == 201, f"Upload failed: {res.text}"
    return ""


def test_comparison_service_scenarios(client):
    """Test Scenarios A, B, and C with actual created documents and sessions."""
    global _CURRENT_TEST_USER
    _CURRENT_TEST_USER = {"user_id": "user_111", "email": "user1@example.com"}

    # 1. Create two uploaded documents with unique content
    doc_a_id = _upload_unique_doc(
        client,
        f"trial_a_{uuid.uuid4().hex[:6]}.txt",
        "# Trial A Methodology\nConducted on 500 patients over 12 weeks. Observed 34% efficacy in symptom reduction.",
    )
    doc_b_id = _upload_unique_doc(
        client,
        f"trial_b_{uuid.uuid4().hex[:6]}.txt",
        "# Trial B Design\nTested on 120 patients for 4 weeks. No statistically significant effect was noted.",
    )

    # 2. Create a generated research session in postgres_bridge
    sess_id = f"sess_comp_test_{uuid.uuid4().hex[:8]}"
    postgres_bridge.persist_session({
        "session_id": sess_id,
        "topic": "Evaluation of Modern AI Agents in Medical Research",
        "timestamp": "2026-11-18T10:00:00Z",
        "user_id": "user_111",
        "status": "completed",
        "report_content": "# Evaluation of Modern AI Agents\n\n## Executive Summary\nAI models demonstrated 42% faster discovery cycles.\n\n## Methodology\nRetrospective meta-analysis of 14 peer-reviewed studies.\n\n## Key Findings\nAccuracy reached 94.2% across verified clinical datasets.",
    })

    # SCENARIO A: Uploaded Report vs Generated Report
    res_a = client.post(
        "/report-comparisons",
        json={
            "report_a_id": doc_a_id,
            "report_a_type": "uploaded",
            "report_b_id": sess_id,
            "report_b_type": "generated",
            "title": "Scenario A: Clinical Trial A vs AI Meta-Analysis",
        },
    )
    assert res_a.status_code == 201
    data_a = res_a.json()
    assert data_a["status"] == "completed"
    assert "dimensions" in data_a["analysis_json"]
    assert len(data_a["analysis_json"]["dimensions"]) > 0
    cmp_a_id = data_a["comparison_id"]

    # SCENARIO B: Generated vs Generated (create second session)
    sess_id_2 = f"sess_comp_test_{uuid.uuid4().hex[:8]}"
    postgres_bridge.persist_session({
        "session_id": sess_id_2,
        "topic": "Impact of Autonomous AI Agents on Labor Markets",
        "timestamp": "2026-11-18T10:05:00Z",
        "user_id": "user_111",
        "status": "completed",
        "report_content": "# Impact on Labor Markets\n\n## Executive Summary\nProductivity rose while employment shifts remained concentrated in routine tasks.\n\n## Methodology\nEconometric survey covering 2,400 enterprises.",
    })
    res_b = client.post(
        "/report-comparisons",
        json={
            "report_a_id": sess_id,
            "report_a_type": "generated",
            "report_b_id": sess_id_2,
            "report_b_type": "generated",
        },
    )
    assert res_b.status_code == 201
    data_b = res_b.json()
    assert data_b["status"] == "completed"

    # SCENARIO C: Uploaded vs Uploaded
    res_c = client.post(
        "/report-comparisons",
        json={
            "report_a_id": doc_a_id,
            "report_a_type": "uploaded",
            "report_b_id": doc_b_id,
            "report_b_type": "uploaded",
        },
    )
    assert res_c.status_code == 201
    data_c = res_c.json()
    assert data_c["status"] == "completed"

    # VALIDATION: Cannot compare identical reports
    res_invalid = client.post(
        "/report-comparisons",
        json={
            "report_a_id": doc_a_id,
            "report_a_type": "uploaded",
            "report_b_id": doc_a_id,
            "report_b_type": "uploaded",
        },
    )
    assert res_invalid.status_code in (400, 422)

    # 3. Test Dual-Report Chat
    chat_res = client.post(
        f"/report-comparisons/{cmp_a_id}/chat",
        json={"question": "What are the biggest differences in sample size between Report A and Report B?"},
    )
    assert chat_res.status_code == 200
    chat_data = chat_res.json()
    assert "message" in chat_data
    assert len(chat_data["message"]) > 10

    # 4. Test List Messages
    msgs_res = client.get(f"/report-comparisons/{cmp_a_id}/messages")
    assert msgs_res.status_code == 200
    msgs = msgs_res.json()["messages"]
    assert len(msgs) >= 2  # user + assistant

    # 5. Test Persistence (List and Get)
    list_res = client.get("/report-comparisons")
    assert list_res.status_code == 200
    comps = list_res.json()["comparisons"]
    assert any(c["comparison_id"] == cmp_a_id for c in comps)

    get_res = client.get(f"/report-comparisons/{cmp_a_id}")
    assert get_res.status_code == 200
    assert get_res.json()["comparison_id"] == cmp_a_id

    # 6. Test Export
    export_res = client.get(f"/report-comparisons/{cmp_a_id}/export?format=markdown")
    assert export_res.status_code == 200
    assert len(export_res.content) > 0


def test_comparison_authorization(client):
    """Ensure User 2 cannot access or compare User 1's private reports."""
    global _CURRENT_TEST_USER
    # User 1 uploads a private document
    _CURRENT_TEST_USER = {"user_id": "user_111", "email": "user1@example.com"}
    doc_id = _upload_unique_doc(
        client,
        f"confidential_{uuid.uuid4().hex[:6]}.txt",
        "# Confidential User 1 Report\nSecret internal findings.",
    )

    # User 2 tries to compare with User 1's document
    _CURRENT_TEST_USER = {"user_id": "user_222", "email": "user2@example.com"}
    bad_comp = client.post(
        "/report-comparisons",
        json={
            "report_a_id": doc_id,
            "report_a_type": "uploaded",
            "report_b_id": "dummy_b",
            "report_b_type": "uploaded",
        },
    )
    assert bad_comp.status_code in (404, 403, 401)


def test_deterministic_fallback_produces_five_general_categories_without_page_markers():
    """Verify deterministic comparison emits 5 clean general categories without '--- Page N ---' noise."""
    from unittest.mock import MagicMock
    from app.config import Settings
    from app.services.report_comparison_service import ReportComparisonService

    svc = ReportComparisonService(
        settings=Settings(),
        chat_service=MagicMock(),
        document_service=MagicMock(),
        session_service=MagicMock(),
        report_service=MagicMock(),
    )
    rep_a = {
        "id": "a",
        "title": "gpt.pdf",
        "type": "uploaded",
        "full_text": "--- Page 1 ---\n1\nSurvey of transformer applications across healthcare and finance.",
        "sections": [
            {
                "title": "Overview",
                "content": "--- Page 1 ---\n1\nSurvey of transformer applications across healthcare, education, and finance.",
            }
        ],
    }
    rep_b = {
        "id": "b",
        "title": "Transformer Architecture Evolution",
        "type": "generated",
        "full_text": "## Overview\nTechnical examination of decoder-only transformer scaling laws and attention.",
        "sections": [
            {
                "title": "Methodology",
                "content": "Multi-stage synthesis across whitepapers evaluating decoder-only transformer attention.",
            }
        ],
    }
    result = svc._deterministic_fallback_comparison(rep_a, rep_b)
    dim_ids = [d["dimension_id"] for d in result["dimensions"]]
    assert dim_ids == [
        "overview_scope",
        "key_similarities",
        "key_differences",
        "evidence_depth",
        "bottom_line",
    ]
    serialized = json.dumps(result)
    assert "--- Page 1 ---" not in serialized
    assert "Not specified in Report A" not in serialized


def test_comparison_chat_survives_missing_underlying_files_and_supports_followup(monkeypatch):
    """Verify dual-report chat and follow-ups fall back to stored dimensions if underlying reports fail."""
    from unittest.mock import MagicMock
    from app.config import Settings
    from app.errors import NotFoundError
    from app.infrastructure import postgres_bridge
    from app.services.report_comparison_service import ReportComparisonService

    fake_comp = {
        "comparison_id": "cmp_fallback_1",
        "owner_id": "u1",
        "report_a_id": "doc_a",
        "report_a_type": "uploaded",
        "report_a_title": "Report Alpha",
        "report_b_id": "sess_b",
        "report_b_type": "generated",
        "report_b_title": "Report Beta",
        "analysis_json": {
            "executive_summary": "Alpha focuses on vision transformers while Beta focuses on decoder LLMs.",
            "dimensions": [
                {
                    "dimension_id": "key_differences",
                    "title": "Key Differences",
                    "report_a_content": "Vision attention benchmark details.",
                    "report_b_content": "Decoder scaling laws analysis.",
                }
            ],
        },
        "differences_json": [{"category": "Scope", "description": "Vision vs Text"}],
    }
    saved_msgs: list[dict] = []
    monkeypatch.setattr(postgres_bridge, "get_report_comparison", lambda cid, uid: fake_comp)
    monkeypatch.setattr(postgres_bridge, "list_comparison_messages", lambda cid, uid: list(saved_msgs))
    monkeypatch.setattr(postgres_bridge, "save_comparison_message", lambda m: saved_msgs.append(m))

    mock_chat = MagicMock()
    mock_chat.complete_messages.return_value = ("Grounded dual-report answer.", "groq")

    svc = ReportComparisonService(
        settings=Settings(),
        chat_service=mock_chat,
        document_service=MagicMock(),
        session_service=MagicMock(),
        report_service=MagicMock(),
    )
    monkeypatch.setattr(svc, "extract_report", MagicMock(side_effect=NotFoundError("ephemeral file gone")))

    res1 = svc.chat("cmp_fallback_1", "u1", "Compare their main focus areas.")
    assert res1["message"] == "Grounded dual-report answer."
    assert len(saved_msgs) == 2

    res2 = svc.chat("cmp_fallback_1", "u1", "Elaborate on the first one.")
    assert res2["message"] == "Grounded dual-report answer."
    _, kwargs = mock_chat.complete_messages.call_args
    assert kwargs.get("history") is not None
    assert len(kwargs["history"]) == 2

