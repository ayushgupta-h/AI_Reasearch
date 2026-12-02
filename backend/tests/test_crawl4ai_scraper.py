"""
tests/test_crawl4ai_scraper.py
==============================
Tests for the 200-source Crawl4AI scraper, expanded academic search adapters,
RAG page indexing, and orchestrator reader_node integration.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import httpx
import pytest

from pydantic import ValidationError

from app.config import Settings, resolve_research_mode
from app.schemas.requests import ResearchRunRequest
from app.services.crawl4ai_scraper import Crawl4AIScraperService
from knowledge_base import ResearchKnowledgeBase
from orchestrator import MultiAgentOrchestrator
from search_sources import (
    CrossrefSearch,
    FirecrawlSearch,
    OpenAlexSearch,
    PubMedSearch,
    SemanticScholarSearch,
)


def _make_settings(**overrides: Any) -> Settings:
    params: Dict[str, Any] = {
        "firecrawl_api_key": "",
        "firecrawl_base_url": "https://api.firecrawl.dev",
        "firecrawl_batch_size": 50,
        "firecrawl_max_concurrency": 10,
        "firecrawl_poll_interval_seconds": 0.05,
        "firecrawl_timeout_seconds": 30,
        "crawl4ai_base_url": "http://crawl4ai.local:11235",
        "crawl4ai_api_token": "secret-token-123",
        "crawl4ai_batch_size": 20,
        "crawl4ai_concurrency": 4,
        "crawl4ai_timeout_seconds": 30,
        "scraper_max_urls": 200,
        "scraper_max_chars_per_page": 8000,
    }
    params.update(overrides)
    return Settings(**params)


class TestCrawl4AIScraperService:
    def test_filter_urls_drops_binaries_duplicates_and_caps_at_200(self) -> None:
        raw = [
            "https://example.com/image.png",
            "https://example.com/archive.zip",
            "ftp://example.com/file",
            "not-a-url",
            "https://example.com/page-1",
            "https://example.com/page-1",  # duplicate
        ] + [f"https://example.com/doc-{i}" for i in range(250)]

        filtered = Crawl4AIScraperService._filter_urls(raw, max_urls=200)
        assert len(filtered) == 200
        assert "https://example.com/image.png" not in filtered
        assert "https://example.com/archive.zip" not in filtered
        assert "ftp://example.com/file" not in filtered
        assert filtered.count("https://example.com/page-1") == 1

    @pytest.mark.asyncio
    async def test_remote_crawl4ai_batches_200_urls_and_handles_partial_batch_failure(
        self,
    ) -> None:
        urls = [f"https://source-{i}.example.org/article" for i in range(200)]
        crawl_calls: List[List[str]] = []
        seen_auth_headers: List[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/health":
                return httpx.Response(200, json={"status": "ok"})
            if request.url.path == "/crawl":
                seen_auth_headers.append(request.headers.get("authorization", ""))
                payload = json.loads(request.content.decode("utf-8"))
                batch_urls = payload["urls"]
                crawl_calls.append(batch_urls)
                # Simulate batch #2 (index 1) failing with HTTP 500
                if len(crawl_calls) == 2:
                    return httpx.Response(500, json={"error": "worker overloaded"})
                results = []
                for idx, u in enumerate(batch_urls):
                    long_body = ("Detailed verified evidence passage for research synthesis. " * 6).strip()
                    if idx % 2 == 0:
                        # Newer Crawl4AI dict markdown format (prefers fit_markdown)
                        results.append(
                            {
                                "url": u,
                                "success": True,
                                "status_code": 200,
                                "title": f"Title for {u}",
                                "markdown": {
                                    "fit_markdown": f"# Fit {u}\n\n{long_body}",
                                    "raw_markdown": f"# Raw {u}\n\n{long_body}",
                                },
                            }
                        )
                    else:
                        # Plain string markdown format
                        results.append(
                            {
                                "url": u,
                                "success": True,
                                "status_code": 200,
                                "title": f"Title for {u}",
                                "markdown": f"# Plain {u}\n\n{long_body}",
                            }
                        )
                return httpx.Response(200, json={"results": results})
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        orig_async_client = httpx.AsyncClient

        def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return orig_async_client(*args, **kwargs)

        service = Crawl4AIScraperService(_make_settings())
        with patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            batch_result = await service.scrape_urls(urls)

        assert batch_result.engine == "crawl4ai_remote"
        assert batch_result.attempted == 200
        # 10 batches of 20 URLs; 1 batch failed (20 failed), 9 succeeded (180 succeeded)
        assert len(crawl_calls) == 10
        assert all(len(b) == 20 for b in crawl_calls)
        assert all(h == "Bearer secret-token-123" for h in seen_auth_headers)
        assert batch_result.succeeded == 180
        assert batch_result.failed == 20
        fit_pages = [p for p in batch_result.pages if p.content.startswith("# Fit ")]
        plain_pages = [p for p in batch_result.pages if p.content.startswith("# Plain ")]
        assert len(fit_pages) == 90
        assert len(plain_pages) == 90

    @pytest.mark.asyncio
    async def test_falls_back_to_httpx_when_base_url_unset_or_health_fails(
        self,
    ) -> None:
        urls = [f"https://example.com/article-{i}" for i in range(15)]

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "crawl4ai.local":
                return httpx.Response(503)
            html = (
                "<html><head><title>Test Page</title></head>"
                "<body><nav>Nav</nav><main><p>"
                + ("Evidence-backed analysis sentence with factual metrics. " * 6)
                + "</p></main></body></html>"
            )
            return httpx.Response(
                200, text=html, headers={"content-type": "text/html; charset=utf-8"}
            )

        transport = httpx.MockTransport(handler)
        orig_async_client = httpx.AsyncClient

        def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return orig_async_client(*args, **kwargs)

        # Case 1: Unconfigured CRAWL4AI_BASE_URL
        svc_unset = Crawl4AIScraperService(_make_settings(crawl4ai_base_url=""))
        with patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            res_unset = await svc_unset.scrape_urls(urls)
        assert res_unset.engine == "httpx_lxml_fallback"
        assert res_unset.succeeded == 15
        assert all("Nav" not in p.content for p in res_unset.pages)

        # Case 2: Unhealthy remote worker triggers fallback
        svc_down = Crawl4AIScraperService(_make_settings())
        with patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            res_down = await svc_down.scrape_urls(urls)
        assert res_down.engine == "httpx_lxml_fallback"
        assert res_down.succeeded == 15

    def test_check_health_states(self) -> None:
        # 1. Not configured -> fallback_httpx
        svc_fallback = Crawl4AIScraperService(_make_settings(crawl4ai_base_url=""))
        h1 = svc_fallback.check_health()
        assert h1["status"] == "not_configured"
        assert h1["mode"] == "fallback_httpx"

        # 2. Remote operational
        svc_remote = Crawl4AIScraperService(_make_settings())
        ok_resp = MagicMock(status_code=200)
        with patch("app.services.crawl4ai_scraper.httpx.get", return_value=ok_resp):
            h2 = svc_remote.check_health()
        assert h2["status"] == "operational"
        assert h2["mode"] == "remote_worker"
        assert h2["details"]["max_urls"] == 200

        # 3. Remote unavailable
        with patch(
            "app.services.crawl4ai_scraper.httpx.get",
            side_effect=httpx.ConnectError("Connection refused"),
        ):
            h3 = svc_remote.check_health()
        assert h3["status"] == "unavailable"
        assert h3["error_message"] is not None


class TestExpandedAcademicSearchSources:
    def test_openalex_search_reconstructs_inverted_abstract(self) -> None:
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "results": [
                {
                    "id": "https://openalex.org/W123",
                    "title": "Large Scale Crawl Verification",
                    "doi": "https://doi.org/10.1234/example",
                    "publication_year": 2025,
                    "type": "article",
                    "open_access": {"oa_url": "https://arxiv.org/pdf/2501.00001"},
                    "primary_location": {
                        "landing_page_url": "https://journal.example/1",
                        "source": {"display_name": "Journal of AI"},
                    },
                    "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
                    "abstract_inverted_index": {
                        "Verification": [0],
                        "improves": [1],
                        "accuracy.": [2],
                    },
                }
            ]
        }
        with patch("search_sources.requests.get", return_value=mock_resp):
            results = OpenAlexSearch().search("crawl verification", max_results=10)
        assert len(results) == 1
        assert results[0].source_name == "OpenAlex"
        assert results[0].snippet == "Verification improves accuracy."
        assert results[0].authors == ["Ada Lovelace"]
        assert results[0].peer_reviewed is True

    def test_semantic_scholar_search(self) -> None:
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "data": [
                {
                    "title": "Graph RAG Benchmarks",
                    "url": "https://www.semanticscholar.org/paper/1",
                    "openAccessPdf": {"url": "https://arxiv.org/pdf/2501.00002.pdf"},
                    "abstract": "Detailed empirical study.",
                    "year": 2025,
                    "venue": "NeurIPS",
                    "authors": [{"name": "Alan Turing"}],
                    "externalIds": {"DOI": "10.5555/s2"},
                }
            ]
        }
        with patch("search_sources.requests.get", return_value=mock_resp):
            results = SemanticScholarSearch().search("graph rag", max_results=10)
        assert len(results) == 1
        assert results[0].url == "https://arxiv.org/pdf/2501.00002.pdf"
        assert results[0].doi == "10.5555/s2"

    def test_pubmed_search(self) -> None:
        esearch_resp = MagicMock()
        esearch_resp.raise_for_status = MagicMock()
        esearch_resp.json.return_value = {"esearchresult": {"idlist": ["39000123"]}}

        esummary_resp = MagicMock()
        esummary_resp.raise_for_status = MagicMock()
        esummary_resp.json.return_value = {
            "result": {
                "uids": ["39000123"],
                "39000123": {
                    "title": "Clinical NLP Evaluation",
                    "fulljournalname": "NEJM AI",
                    "pubdate": "2025 Jan",
                    "authors": [{"name": "Grace Hopper"}],
                    "articleids": [{"idtype": "doi", "value": "10.1056/ai001"}],
                },
            }
        }
        with patch(
            "search_sources.requests.get", side_effect=[esearch_resp, esummary_resp]
        ):
            results = PubMedSearch().search("clinical nlp", max_results=5)
        assert len(results) == 1
        assert results[0].url == "https://pubmed.ncbi.nlm.nih.gov/39000123/"
        assert results[0].doi == "10.1056/ai001"
        assert results[0].peer_reviewed is True

    def test_crossref_search(self) -> None:
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "message": {
                "items": [
                    {
                        "DOI": "10.1000/xyz",
                        "URL": "https://doi.org/10.1000/xyz",
                        "title": ["Distributed Web Crawling"],
                        "publisher": "ACM",
                        "container-title": ["TOIS"],
                        "author": [{"given": "Tim", "family": "Berners-Lee"}],
                        "issued": {"date-parts": [[2024, 5, 1]]},
                        "abstract": "<jats:p>Clean abstract text.</jats:p>",
                    }
                ]
            }
        }
        with patch("search_sources.requests.get", return_value=mock_resp):
            results = CrossrefSearch().search("web crawling", max_results=5)
        assert len(results) == 1
        assert results[0].authors == ["Tim Berners-Lee"]
        assert results[0].snippet == "Clean abstract text."


class TestRagAndOrchestratorIntegration:
    def test_index_scraped_pages_preserves_per_page_metadata(self, tmp_path: Any) -> None:
        from langchain_core.embeddings import FakeEmbeddings

        kb = ResearchKnowledgeBase(
            topic="crawl4ai-test",
            persist_dir=str(tmp_path / "chroma"),
            embeddings=FakeEmbeddings(size=384),
        )
        captured_metas: List[Dict[str, Any]] = []

        def fake_index(texts: List[str], metas: Any = None, source_label: str = "source") -> int:
            captured_metas.extend(metas or [])
            return len(texts)

        with patch.object(kb, "index", side_effect=fake_index):
            count = kb.index_scraped_pages(
                [
                    {
                        "url": "https://a.org/1",
                        "title": "Doc A",
                        "content": "Full body content for page A.",
                        "engine": "crawl4ai_remote",
                    },
                    {
                        "url": "https://b.org/2",
                        "title": "Doc B",
                        "content": "Full body content for page B.",
                        "engine": "crawl4ai_remote",
                    },
                ]
            )
        assert count == 2
        assert captured_metas[0]["url"] == "https://a.org/1"
        assert captured_metas[1]["url"] == "https://b.org/2"
        assert captured_metas[0]["type"] == "scraped_page"

    def test_reader_node_handles_more_than_10_urls_and_populates_scraping_stats(
        self,
    ) -> None:
        with patch("orchestrator.get_llm", return_value=MagicMock()), \
             patch("orchestrator.build_reader_agent", return_value=MagicMock()), \
             patch("orchestrator.build_analyst_chain", return_value=MagicMock()), \
             patch("orchestrator.build_writer_chain", return_value=MagicMock()), \
             patch("orchestrator.build_critic_chain", return_value=MagicMock()), \
             patch("orchestrator.build_refiner_chain", return_value=MagicMock()):
            orc = MultiAgentOrchestrator()

        urls = [f"https://site-{i}.example.com/page" for i in range(25)]

        def handler(request: httpx.Request) -> httpx.Response:
            html = (
                "<html><head><title>Sample</title></head><body><p>"
                + ("Multi-source verification evidence block. " * 6)
                + "</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})

        transport = httpx.MockTransport(handler)
        orig_async_client = httpx.AsyncClient

        def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return orig_async_client(*args, **kwargs)

        orc.llm.invoke.return_value = MagicMock(content="Extracted synthesis of 25 sources.")
        state: Dict[str, Any] = {
            "topic": "AI verification",
            "top_urls": urls,
            "research_mode": "medium",
            "search_results": "snippet summary",
            "research_request": {"refined_query": "AI verification"},
            "logs": [],
        }

        isolated_settings = _make_settings(crawl4ai_base_url="", firecrawl_api_key="")
        with patch("orchestrator.get_settings", return_value=isolated_settings), \
             patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            out = orc.reader_node(state)  # type: ignore[arg-type]

        assert out["status"] == "reader_completed"
        assert out["scraping_stats"]["attempted"] == 25
        assert out["scraping_stats"]["succeeded"] == 25
        assert out["scraping_stats"]["research_mode"] == "medium"
        assert len(out["scraped_pages"]) == 25
        assert "Extracted synthesis" in out["scraped_content"]


class TestFirecrawlAndResearchModes:
    @pytest.mark.asyncio
    async def test_firecrawl_batches_200_urls_polls_and_paginates(self) -> None:
        urls = [f"https://fc-source-{i}.example.com/article" for i in range(200)]
        submitted_batches: List[List[str]] = []
        auth_headers: List[str] = []
        poll_counts: Dict[str, int] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            auth_headers.append(request.headers.get("authorization", ""))
            path = request.url.path
            if request.method == "POST" and path == "/v1/batch/scrape":
                payload = json.loads(request.content.decode("utf-8"))
                batch_urls = payload["urls"]
                submitted_batches.append(batch_urls)
                job_id = f"job-{len(submitted_batches)}"
                poll_counts[job_id] = 0
                return httpx.Response(200, json={"success": True, "id": job_id})

            if request.method == "GET" and path.startswith("/v1/batch/scrape/"):
                job_id = path.rsplit("/", 1)[-1]
                poll_counts[job_id] = poll_counts.get(job_id, 0) + 1
                if poll_counts[job_id] == 1:
                    return httpx.Response(200, json={"status": "processing"})
                batch_idx = int(job_id.split("-")[1]) - 1
                batch_urls = submitted_batches[batch_idx]
                long_md = ("Firecrawl extracted primary source evidence. " * 6).strip()
                # Split first batch across a `next` pagination cursor to exercise cursor handling
                if batch_idx == 0 and request.url.params.get("skip") != "25":
                    items = [
                        {
                            "markdown": f"# Article\n\n{long_md}",
                            "metadata": {"sourceURL": u, "title": f"Title {u}", "statusCode": 200},
                        }
                        for u in batch_urls[:25]
                    ]
                    return httpx.Response(
                        200,
                        json={
                            "status": "completed",
                            "data": items,
                            "next": f"https://api.firecrawl.dev/v1/batch/scrape/{job_id}?skip=25",
                        },
                    )
                start_slice = 25 if batch_idx == 0 else 0
                items = [
                    {
                        "markdown": f"# Article\n\n{long_md}",
                        "metadata": {"sourceURL": u, "title": f"Title {u}", "statusCode": 200},
                    }
                    for u in batch_urls[start_slice:]
                ]
                return httpx.Response(200, json={"status": "completed", "data": items})

            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        orig_async_client = httpx.AsyncClient

        def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return orig_async_client(*args, **kwargs)

        svc = Crawl4AIScraperService(
            _make_settings(
                firecrawl_api_key="fc-test-key",
                crawl4ai_base_url="",
            )
        )
        with patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            result = await svc.scrape_urls(urls, max_urls=200)

        assert result.engine == "firecrawl"
        assert result.attempted == 200
        assert result.succeeded == 200
        assert len(submitted_batches) == 4
        assert all(len(b) == 50 for b in submitted_batches)
        assert all(h == "Bearer fc-test-key" for h in auth_headers)

    @pytest.mark.asyncio
    async def test_firecrawl_failure_falls_back_to_httpx(self) -> None:
        urls = [f"https://example.org/p-{i}" for i in range(6)]

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "api.firecrawl.dev":
                return httpx.Response(402, json={"error": "Payment required"})
            html = (
                "<html><head><title>Fallback Doc</title></head><body><p>"
                + ("Fallback HTML extraction text with facts. " * 6)
                + "</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})

        transport = httpx.MockTransport(handler)
        orig_async_client = httpx.AsyncClient

        def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return orig_async_client(*args, **kwargs)

        svc = Crawl4AIScraperService(
            _make_settings(firecrawl_api_key="fc-test-key", crawl4ai_base_url="")
        )
        with patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            result = await svc.scrape_urls(urls, max_urls=20)

        assert result.engine == "httpx_lxml_fallback"
        assert result.succeeded == 6

    def test_firecrawl_search_adapter(self) -> None:
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "success": True,
            "data": [
                {
                    "url": "https://docs.firecrawl.dev/features/batch-scrape",
                    "title": "Firecrawl Batch Scrape",
                    "description": "Batch scrape hundreds of URLs concurrently.",
                }
            ],
        }
        with patch.dict("os.environ", {"FIRECRAWL_API_KEY": "fc-test-key"}):
            src = FirecrawlSearch()
            assert src.is_available() is True
            with patch("search_sources.requests.post", return_value=mock_resp):
                results = src.search("batch scrape", max_results=20)
        assert len(results) == 1
        assert results[0].source_name == "Firecrawl Search"
        assert results[0].url == "https://docs.firecrawl.dev/features/batch-scrape"

    def test_research_mode_specs_and_request_validation(self) -> None:
        assert resolve_research_mode("simple").max_sources == 20
        assert resolve_research_mode("medium").max_sources == 60
        assert resolve_research_mode("deep").max_sources == 200
        assert resolve_research_mode(None).name == "simple"

        for mode in ("simple", "medium", "deep"):
            req = ResearchRunRequest(topic="Evaluate multi-agent RAG", research_mode=mode)  # type: ignore[arg-type]
            assert req.research_mode == mode

        with pytest.raises(ValidationError):
            ResearchRunRequest(topic="Evaluate multi-agent RAG", research_mode="ultra")  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "mode,expected_limit",
        [("simple", 20), ("medium", 60), ("deep", 200)],
    )
    def test_reader_node_enforces_research_mode_budgets(
        self, mode: str, expected_limit: int
    ) -> None:
        with patch("orchestrator.get_llm", return_value=MagicMock()), \
             patch("orchestrator.build_reader_agent", return_value=MagicMock()), \
             patch("orchestrator.build_analyst_chain", return_value=MagicMock()), \
             patch("orchestrator.build_writer_chain", return_value=MagicMock()), \
             patch("orchestrator.build_critic_chain", return_value=MagicMock()), \
             patch("orchestrator.build_refiner_chain", return_value=MagicMock()):
            orc = MultiAgentOrchestrator()

        urls = [f"https://budget-{i}.example.net/doc" for i in range(250)]

        def handler(request: httpx.Request) -> httpx.Response:
            html = (
                "<html><head><title>Doc</title></head><body><p>"
                + ("Verified empirical evidence paragraph for budget test. " * 6)
                + "</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})

        transport = httpx.MockTransport(handler)
        orig_async_client = httpx.AsyncClient

        def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = transport
            return orig_async_client(*args, **kwargs)

        orc.llm.invoke.return_value = MagicMock(content="Synthesis summary.")
        isolated_settings = _make_settings(crawl4ai_base_url="", firecrawl_api_key="")
        state: Dict[str, Any] = {
            "topic": "Verification budgets",
            "research_mode": mode,
            "top_urls": urls,
            "search_results": "snippets",
            "research_request": {"refined_query": "Verification budgets"},
            "logs": [],
        }

        with patch("orchestrator.get_settings", return_value=isolated_settings), \
             patch("app.services.crawl4ai_scraper.httpx.AsyncClient", side_effect=client_factory):
            out = orc.reader_node(state)  # type: ignore[arg-type]

        assert out["scraping_stats"]["research_mode"] == mode
        assert out["scraping_stats"]["attempted"] == expected_limit
        assert out["scraping_stats"]["succeeded"] == expected_limit
