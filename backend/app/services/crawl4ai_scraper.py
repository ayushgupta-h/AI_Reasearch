"""
app/services/crawl4ai_scraper.py
==================================
Three-tier 200-source web scraper built around self-hosted Crawl4AI.

Execution tiers:
  1. Remote Crawl4AI Docker worker (``CRAWL4AI_BASE_URL``): full Playwright
     headless Chromium rendering in parallel batches (e.g. 10 × 20 = 200 URLs).
  2. Optional local Crawl4AI Python SDK (``CRAWL4AI_ENABLE_LOCAL_SDK=true``):
     uses ``AsyncWebCrawler`` + ``MemoryAdaptiveDispatcher`` when installed.
  3. Async ``httpx`` + ``BeautifulSoup(lxml)`` + ``pypdf`` fallback: always
     available inside low-RAM containers (e.g. 512 MB Render Starter) with
     per-domain concurrency limits so 200-source extraction never stalls or OOMs.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import io
import os
import time
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from bs4 import BeautifulSoup
import httpx

from app.config import Settings, get_settings
from app.observability import get_logger, redact

logger = get_logger("app.services.crawl4ai_scraper")

_BINARY_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".mp4",
    ".mp3",
    ".zip",
    ".tar",
    ".gz",
    ".exe",
    ".dmg",
)

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


@dataclass
class ScrapedPage:
    """Extracted content and telemetry for a single scraped URL."""

    url: str
    title: str
    content: str
    word_count: int
    status_code: int
    success: bool
    engine: str
    error: Optional[str] = None
    elapsed_ms: float = 0.0


@dataclass
class ScrapeBatchResult:
    """Aggregated outcome across a batch of candidate URLs."""

    pages: List[ScrapedPage]
    attempted: int
    succeeded: int
    failed: int
    engine: str
    elapsed_seconds: float


def _truncate_cleanly(text: str, max_chars: int) -> str:
    """Truncate *text* to *max_chars* without cutting mid-word when possible."""
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cutoff = cleaned.rfind(" ", 0, max_chars)
    if cutoff > max_chars // 2:
        return cleaned[:cutoff].rstrip()
    return cleaned[:max_chars].rstrip()


def _extract_markdown_from_item(item: Dict[str, Any]) -> str:
    """Extract clean markdown/text from a Crawl4AI result item (0.4.x–0.9.x)."""
    md_val = item.get("markdown")
    if isinstance(md_val, dict):
        fit = md_val.get("fit_markdown")
        raw = md_val.get("raw_markdown")
        if isinstance(fit, str) and fit.strip():
            return fit.strip()
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    elif isinstance(md_val, str) and md_val.strip():
        return md_val.strip()

    for key in ("fit_markdown", "markdown_v2", "extracted_content", "text"):
        val = item.get(key)
        if isinstance(val, dict):
            nested = val.get("fit_markdown") or val.get("raw_markdown")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
        elif isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _extract_pdf_text(raw_bytes: bytes, max_chars: int) -> str:
    """Extract readable text from PDF bytes using pypdf."""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(raw_bytes))
        parts: List[str] = []
        total = 0
        for page in reader.pages[:25]:
            page_text = (page.extract_text() or "").strip()
            if page_text:
                parts.append(page_text)
                total += len(page_text)
                if total >= max_chars:
                    break
        return _truncate_cleanly("\n\n".join(parts), max_chars)
    except Exception:
        return ""


def _extract_html_text(html: str, max_chars: int) -> tuple[str, str]:
    """Return ``(title, body_text)`` from raw HTML using BeautifulSoup + lxml."""
    bounded_html = html[:500_000] if len(html) > 500_000 else html
    soup = BeautifulSoup(bounded_html, "lxml")
    try:
        title = ""
        if soup.title and soup.title.string:
            title = soup.title.string.strip()
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
            tag.decompose()
        body_text = soup.get_text(separator=" ", strip=True)
        return title, _truncate_cleanly(body_text, max_chars)
    finally:
        soup.decompose()


class Crawl4AIScraperService:
    """High-concurrency multi-tier web scraper targeting up to 200+ URLs."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()

    @staticmethod
    def _filter_urls(urls: Sequence[str], max_urls: int) -> List[str]:
        """Deduplicate URLs, keep HTTP(S) only, and drop binary asset links."""
        filtered: List[str] = []
        seen: set[str] = set()
        for raw in urls:
            if not isinstance(raw, str):
                continue
            url = raw.strip()
            if not url or not (url.startswith("http://") or url.startswith("https://")):
                continue
            path_lower = urlparse(url).path.lower()
            if any(path_lower.endswith(ext) for ext in _BINARY_EXTENSIONS):
                continue
            if url in seen:
                continue
            seen.add(url)
            filtered.append(url)
            if len(filtered) >= max_urls:
                break
        return filtered

    def _auth_headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._settings.crawl4ai_api_token:
            headers["Authorization"] = f"Bearer {self._settings.crawl4ai_api_token}"
        return headers

    def _parse_crawl4ai_payload(
        self,
        payload: Any,
        requested_urls: Sequence[str],
        engine_name: str,
        elapsed_ms: float,
    ) -> List[ScrapedPage]:
        """Normalize Crawl4AI batch/single JSON responses into ScrapedPage objects."""
        max_chars = self._settings.scraper_max_chars_per_page
        raw_items: List[Dict[str, Any]]
        if isinstance(payload, dict) and isinstance(payload.get("results"), list):
            raw_items = [item for item in payload["results"] if isinstance(item, dict)]
        elif isinstance(payload, list):
            raw_items = [item for item in payload if isinstance(item, dict)]
        elif isinstance(payload, dict):
            raw_items = [payload]
        else:
            raw_items = []

        by_url: Dict[str, Dict[str, Any]] = {}
        for item in raw_items:
            item_url = str(item.get("url") or "").strip()
            if item_url:
                by_url[item_url] = item

        pages: List[ScrapedPage] = []
        for idx, req_url in enumerate(requested_urls):
            item = by_url.get(req_url)
            if item is None and idx < len(raw_items) and not raw_items[idx].get("url"):
                item = raw_items[idx]
            if item is None:
                pages.append(
                    ScrapedPage(
                        url=req_url,
                        title="",
                        content="",
                        word_count=0,
                        status_code=0,
                        success=False,
                        engine=engine_name,
                        error="Missing result in Crawl4AI response",
                        elapsed_ms=elapsed_ms,
                    )
                )
                continue

            content = _truncate_cleanly(_extract_markdown_from_item(item), max_chars)
            meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
            title = str(item.get("title") or meta.get("title") or "").strip()
            status_code = int(item.get("status_code") or (200 if content else 0))
            ok = bool(item.get("success", True)) and len(content) >= 80
            err = item.get("error_message") or item.get("error")
            if not ok and not err:
                err = "Insufficient extracted content"
            pages.append(
                ScrapedPage(
                    url=req_url,
                    title=title,
                    content=content,
                    word_count=len(content.split()),
                    status_code=status_code,
                    success=ok,
                    engine=engine_name,
                    error=str(err) if err and not ok else None,
                    elapsed_ms=elapsed_ms,
                )
            )
        return pages

    async def _scrape_via_remote_crawl4ai(
        self, urls: List[str]
    ) -> Optional[List[ScrapedPage]]:
        """Scrape *urls* in parallel batches via a remote Crawl4AI Docker worker."""
        base_url = self._settings.crawl4ai_base_url.rstrip("/")
        if not base_url:
            return None

        headers = self._auth_headers()
        timeout_cfg = httpx.Timeout(
            connect=5.0,
            read=float(self._settings.crawl4ai_timeout_seconds),
            write=30.0,
            pool=10.0,
        )

        try:
            async with httpx.AsyncClient(timeout=timeout_cfg) as client:
                health = await client.get(f"{base_url}/health", timeout=5.0)
                if health.status_code >= 400:
                    logger.warning(
                        "crawl4ai.health_unhealthy status=%s; falling back",
                        health.status_code,
                    )
                    return None

                batch_size = max(1, self._settings.crawl4ai_batch_size)
                batches = [
                    urls[i : i + batch_size] for i in range(0, len(urls), batch_size)
                ]
                sem = asyncio.Semaphore(max(1, self._settings.crawl4ai_concurrency))

                async def _run_batch(batch: List[str]) -> List[ScrapedPage]:
                    t0 = time.monotonic()
                    async with sem:
                        body = {
                            "urls": batch,
                            "browser_config": {
                                "type": "BrowserConfig",
                                "params": {"headless": True, "text_mode": True},
                            },
                            "crawler_config": {
                                "type": "CrawlerRunConfig",
                                "params": {
                                    "cache_mode": "bypass",
                                    "word_count_threshold": 20,
                                    "process_iframes": False,
                                    "remove_overlay_elements": True,
                                    "page_timeout": 25000,
                                },
                            },
                        }
                        try:
                            resp = await client.post(
                                f"{base_url}/crawl", json=body, headers=headers
                            )
                            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                            if resp.status_code >= 400:
                                err_msg = f"HTTP {resp.status_code}"
                                return [
                                    ScrapedPage(
                                        url=u,
                                        title="",
                                        content="",
                                        word_count=0,
                                        status_code=resp.status_code,
                                        success=False,
                                        engine="crawl4ai_remote",
                                        error=err_msg,
                                        elapsed_ms=elapsed_ms,
                                    )
                                    for u in batch
                                ]
                            return self._parse_crawl4ai_payload(
                                resp.json(), batch, "crawl4ai_remote", elapsed_ms
                            )
                        except Exception as exc:
                            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                            logger.warning(
                                "crawl4ai.batch_failed count=%s error=%s",
                                len(batch),
                                redact(str(exc)),
                            )
                            return [
                                ScrapedPage(
                                    url=u,
                                    title="",
                                    content="",
                                    word_count=0,
                                    status_code=0,
                                    success=False,
                                    engine="crawl4ai_remote",
                                    error=redact(str(exc)),
                                    elapsed_ms=elapsed_ms,
                                )
                                for u in batch
                            ]

                batch_results = await asyncio.gather(*(_run_batch(b) for b in batches))
                pages: List[ScrapedPage] = []
                for chunk in batch_results:
                    pages.extend(chunk)
                return pages
        except Exception as exc:
            logger.warning(
                "crawl4ai.remote_unavailable error=%s; falling back",
                redact(str(exc)),
            )
            return None

    async def _scrape_via_local_sdk(self, urls: List[str]) -> Optional[List[ScrapedPage]]:
        """Scrape *urls* using the optional local ``crawl4ai`` Python SDK."""
        if not self._settings.crawl4ai_enable_local_sdk:
            return None
        try:
            from crawl4ai import (  # type: ignore
                AsyncWebCrawler,
                BrowserConfig,
                CrawlerRunConfig,
                MemoryAdaptiveDispatcher,
            )
        except ImportError:
            return None

        max_chars = self._settings.scraper_max_chars_per_page
        t0 = time.monotonic()
        try:
            browser_cfg = BrowserConfig(headless=True)
            run_cfg = CrawlerRunConfig(word_count_threshold=20, remove_overlay_elements=True)
            dispatcher = MemoryAdaptiveDispatcher(
                memory_threshold_percent=80.0,
                max_session_permit=10,
            )
            async with AsyncWebCrawler(config=browser_cfg) as crawler:
                results = await crawler.arun_many(
                    urls=urls, config=run_cfg, dispatcher=dispatcher
                )
            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
            pages: List[ScrapedPage] = []
            for idx, res in enumerate(results or []):
                req_url = str(getattr(res, "url", "") or (urls[idx] if idx < len(urls) else ""))
                md_obj = getattr(res, "markdown", None)
                raw_md = ""
                if isinstance(md_obj, str):
                    raw_md = md_obj
                elif md_obj is not None:
                    raw_md = str(
                        getattr(md_obj, "fit_markdown", "")
                        or getattr(md_obj, "raw_markdown", "")
                        or ""
                    )
                content = _truncate_cleanly(raw_md, max_chars)
                ok = bool(getattr(res, "success", True)) and len(content) >= 80
                pages.append(
                    ScrapedPage(
                        url=req_url,
                        title="",
                        content=content,
                        word_count=len(content.split()),
                        status_code=int(getattr(res, "status_code", 200 if ok else 0) or 0),
                        success=ok,
                        engine="crawl4ai_local_sdk",
                        error=None if ok else "Insufficient extracted content",
                        elapsed_ms=elapsed_ms,
                    )
                )
            return pages
        except Exception as exc:
            logger.warning("crawl4ai.local_sdk_failed error=%s", redact(str(exc)))
            return None

    async def _scrape_via_httpx(
        self,
        urls: List[str],
        *,
        max_html_bytes: int = 1_000_000,
        max_pdf_bytes: int = 3_000_000,
    ) -> List[ScrapedPage]:
        """Fast concurrent async HTTP + BeautifulSoup(lxml) + pypdf fallback with byte caps."""
        is_prod = str(getattr(self._settings, "app_env", "") or "").strip().lower() == "production"
        max_conc = 8 if is_prod else 20
        global_sem = asyncio.Semaphore(max_conc)
        domain_sems: Dict[str, asyncio.Semaphore] = {}
        max_chars = self._settings.scraper_max_chars_per_page
        limits = httpx.Limits(
            max_connections=max_conc + 4,
            max_keepalive_connections=min(max_conc, 8),
        )
        headers = {"User-Agent": _DEFAULT_USER_AGENT}

        async def _read_bounded_bytes(resp: httpx.Response, cap: int) -> bytes:
            buf = bytearray()
            async for chunk in resp.aiter_bytes(chunk_size=65_536):
                if not chunk:
                    continue
                remaining = cap - len(buf)
                if remaining <= 0:
                    break
                if len(chunk) > remaining:
                    buf.extend(chunk[:remaining])
                    break
                buf.extend(chunk)
            return bytes(buf)

        async def _fetch_one(client: httpx.AsyncClient, url: str) -> ScrapedPage:
            domain = urlparse(url).netloc.lower() or "default"
            dom_sem = domain_sems.setdefault(domain, asyncio.Semaphore(3))
            t0 = time.monotonic()
            async with global_sem:
                async with dom_sem:
                    try:
                        async with client.stream("GET", url, headers=headers, timeout=8.0) as resp:
                            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                            if resp.status_code >= 400:
                                return ScrapedPage(
                                    url=url,
                                    title="",
                                    content="",
                                    word_count=0,
                                    status_code=resp.status_code,
                                    success=False,
                                    engine="httpx_lxml_fallback",
                                    error=f"HTTP {resp.status_code}",
                                    elapsed_ms=elapsed_ms,
                                )

                            ctype = (resp.headers.get("content-type") or "").lower()
                            is_pdf = "application/pdf" in ctype or urlparse(url).path.lower().endswith(".pdf")
                            cap = max_pdf_bytes if is_pdf else max_html_bytes

                            raw_cl = resp.headers.get("content-length")
                            if is_pdf and raw_cl and raw_cl.isdigit() and int(raw_cl) > cap * 2:
                                return ScrapedPage(
                                    url=url,
                                    title="",
                                    content="",
                                    word_count=0,
                                    status_code=resp.status_code,
                                    success=False,
                                    engine="httpx_lxml_fallback",
                                    error="PDF too large for container memory budget",
                                    elapsed_ms=elapsed_ms,
                                )

                            raw_bytes = await _read_bounded_bytes(resp, cap)
                            if is_pdf:
                                content = _extract_pdf_text(raw_bytes, max_chars)
                                title = ""
                            else:
                                enc = resp.encoding or "utf-8"
                                html_text = raw_bytes.decode(enc, errors="replace")
                                title, content = _extract_html_text(html_text, max_chars)

                            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                            ok = len(content) >= 80
                            return ScrapedPage(
                                url=url,
                                title=title,
                                content=content,
                                word_count=len(content.split()),
                                status_code=resp.status_code,
                                success=ok,
                                engine="httpx_lxml_fallback",
                                error=None if ok else "Insufficient extracted content",
                                elapsed_ms=elapsed_ms,
                            )
                    except Exception as exc:
                        elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                        return ScrapedPage(
                            url=url,
                            title="",
                            content="",
                            word_count=0,
                            status_code=0,
                            success=False,
                            engine="httpx_lxml_fallback",
                            error=redact(str(exc)),
                            elapsed_ms=elapsed_ms,
                        )

        async with httpx.AsyncClient(follow_redirects=True, limits=limits) as client:
            pages = await asyncio.gather(*(_fetch_one(client, u) for u in urls))
        return list(pages)

    async def _scrape_via_firecrawl(self, urls: List[str]) -> Optional[List[ScrapedPage]]:
        """Batch-scrape *urls* via Firecrawl Cloud API (/v1/batch/scrape + polling)."""
        api_key = (self._settings.firecrawl_api_key or "").strip()
        if not api_key:
            return None

        base_url = (self._settings.firecrawl_base_url or "https://api.firecrawl.dev").rstrip("/")
        batch_size = max(1, min(self._settings.firecrawl_batch_size, 100))
        batches = [urls[i : i + batch_size] for i in range(0, len(urls), batch_size)]
        sem = asyncio.Semaphore(4)
        max_chars = self._settings.scraper_max_chars_per_page
        poll_interval = max(0.05, float(self._settings.firecrawl_poll_interval_seconds))
        timeout_sec = max(15.0, float(self._settings.firecrawl_timeout_seconds))
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        timeout_cfg = httpx.Timeout(connect=10.0, read=45.0, write=30.0, pool=10.0)

        def _failed_batch(batch: List[str], status_code: int, err: str, elapsed_ms: float) -> List[ScrapedPage]:
            return [
                ScrapedPage(
                    url=u,
                    title="",
                    content="",
                    word_count=0,
                    status_code=status_code,
                    success=False,
                    engine="firecrawl",
                    error=err,
                    elapsed_ms=elapsed_ms,
                )
                for u in batch
            ]

        async def _run_batch(client: httpx.AsyncClient, batch: List[str]) -> List[ScrapedPage]:
            t0 = time.monotonic()
            async with sem:
                payload = {
                    "urls": batch,
                    "formats": ["markdown"],
                    "onlyMainContent": True,
                    "ignoreInvalidURLs": True,
                    "maxConcurrency": max(1, self._settings.firecrawl_max_concurrency),
                }
                try:
                    start_resp = await client.post(
                        f"{base_url}/v1/batch/scrape", json=payload, headers=headers
                    )
                except Exception as exc:
                    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                    logger.warning("firecrawl.batch_submit_failed error=%s", redact(str(exc)))
                    return _failed_batch(batch, 0, redact(str(exc)), elapsed_ms)

                if start_resp.status_code >= 400:
                    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                    logger.warning("firecrawl.batch_rejected status=%s", start_resp.status_code)
                    return _failed_batch(
                        batch,
                        start_resp.status_code,
                        f"HTTP {start_resp.status_code}",
                        elapsed_ms,
                    )

                start_body = start_resp.json()
                job_id = start_body.get("id") if isinstance(start_body, dict) else None
                if not job_id:
                    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                    return _failed_batch(batch, start_resp.status_code, "Missing Firecrawl job id", elapsed_ms)

                deadline = time.monotonic() + timeout_sec
                status_url = f"{base_url}/v1/batch/scrape/{job_id}"
                collected_items: List[Dict[str, Any]] = []
                final_status = "processing"
                next_url: Optional[str] = None

                while time.monotonic() < deadline:
                    try:
                        poll_resp = await client.get(status_url, headers=headers)
                    except Exception as exc:
                        elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                        logger.warning("firecrawl.poll_failed job=%s error=%s", job_id, redact(str(exc)))
                        return _failed_batch(batch, 0, redact(str(exc)), elapsed_ms)

                    if poll_resp.status_code >= 400:
                        elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                        return _failed_batch(
                            batch,
                            poll_resp.status_code,
                            f"Poll HTTP {poll_resp.status_code}",
                            elapsed_ms,
                        )

                    body = poll_resp.json() if isinstance(poll_resp.json(), dict) else {}
                    final_status = str(body.get("status") or "").lower()
                    if final_status == "completed":
                        if isinstance(body.get("data"), list):
                            collected_items.extend(
                                item for item in body["data"] if isinstance(item, dict)
                            )
                        next_url = body.get("next") or None
                        break
                    if final_status in {"failed", "cancelled"}:
                        elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                        return _failed_batch(batch, 502, f"Firecrawl job {final_status}", elapsed_ms)

                    await asyncio.sleep(poll_interval)

                if final_status != "completed":
                    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                    return _failed_batch(batch, 504, "Firecrawl batch timed out", elapsed_ms)

                # Follow pagination cursor if Firecrawl splits large batches across pages
                seen_next: set[str] = set()
                while next_url and isinstance(next_url, str) and next_url not in seen_next:
                    seen_next.add(next_url)
                    try:
                        page_resp = await client.get(next_url, headers=headers)
                        if page_resp.status_code >= 400:
                            break
                        page_body = page_resp.json()
                        if not isinstance(page_body, dict):
                            break
                        if isinstance(page_body.get("data"), list):
                            collected_items.extend(
                                item for item in page_body["data"] if isinstance(item, dict)
                            )
                        next_url = page_body.get("next") or None
                    except Exception:
                        break

                elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                by_url: Dict[str, Dict[str, Any]] = {}
                for item in collected_items:
                    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
                    src_url = str(
                        meta.get("sourceURL")
                        or meta.get("url")
                        or item.get("url")
                        or ""
                    ).strip()
                    if src_url:
                        by_url[src_url] = item

                pages: List[ScrapedPage] = []
                for idx, req_url in enumerate(batch):
                    item = by_url.get(req_url)
                    if item is None and idx < len(collected_items):
                        candidate = collected_items[idx]
                        c_meta = candidate.get("metadata") if isinstance(candidate.get("metadata"), dict) else {}
                        if not (c_meta.get("sourceURL") or c_meta.get("url") or candidate.get("url")):
                            item = candidate
                    if item is None:
                        pages.append(
                            ScrapedPage(
                                url=req_url,
                                title="",
                                content="",
                                word_count=0,
                                status_code=0,
                                success=False,
                                engine="firecrawl",
                                error="Missing item in Firecrawl response",
                                elapsed_ms=elapsed_ms,
                            )
                        )
                        continue

                    meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
                    raw_md = str(item.get("markdown") or item.get("content") or "").strip()
                    content = _truncate_cleanly(raw_md, max_chars)
                    title = str(meta.get("title") or item.get("title") or "").strip()
                    status_code = int(meta.get("statusCode") or (200 if content else 0))
                    ok = len(content) >= 80
                    pages.append(
                        ScrapedPage(
                            url=req_url,
                            title=title,
                            content=content,
                            word_count=len(content.split()),
                            status_code=status_code,
                            success=ok,
                            engine="firecrawl",
                            error=None if ok else "Insufficient extracted content",
                            elapsed_ms=elapsed_ms,
                        )
                    )
                return pages

        try:
            async with httpx.AsyncClient(timeout=timeout_cfg) as client:
                batch_results = await asyncio.gather(*(_run_batch(client, b) for b in batches))
            all_pages: List[ScrapedPage] = []
            for chunk in batch_results:
                all_pages.extend(chunk)
            if not any(p.success for p in all_pages):
                logger.warning("firecrawl.all_batches_failed; falling back to local/httpx")
                return None
            return all_pages
        except Exception as exc:
            logger.warning("firecrawl.unavailable error=%s; falling back", redact(str(exc)))
            return None

    async def scrape_urls(
        self, urls: Sequence[str], *, max_urls: Optional[int] = None
    ) -> ScrapeBatchResult:
        """Scrape up to *max_urls* URLs via Firecrawl, Crawl4AI, or httpx fallback."""
        limit = max_urls if max_urls is not None else self._settings.scraper_max_urls
        target_urls = self._filter_urls(urls, max_urls=limit)
        if not target_urls:
            return ScrapeBatchResult(
                pages=[],
                attempted=0,
                succeeded=0,
                failed=0,
                engine="none",
                elapsed_seconds=0.0,
            )

        t0 = time.monotonic()

        # Check Redis cache first for recently scraped URLs (skipped in unit tests)
        cache = None
        cached_pages_by_url: Dict[str, ScrapedPage] = {}
        urls_to_fetch = list(target_urls)
        if not os.getenv("PYTEST_CURRENT_TEST") and str(self._settings.app_env).lower() != "test":
            try:
                from app.infrastructure.redis_cache import RedisCacheService, get_shared_cache

                shared = get_shared_cache(self._settings)
                if isinstance(shared, RedisCacheService):
                    cache = shared
                    remaining: List[str] = []
                    for u in target_urls:
                        ukey = f"scrape:v1:{hashlib.sha256(u.encode('utf-8')).hexdigest()[:24]}"
                        hit = cache.get_json(ukey)
                        if isinstance(hit, dict) and hit.get("content"):
                            cached_pages_by_url[u] = ScrapedPage(
                                url=str(hit.get("url") or u),
                                title=str(hit.get("title") or u),
                                content=str(hit.get("content") or ""),
                                word_count=int(hit.get("word_count") or len(str(hit.get("content") or "").split())),
                                status_code=int(hit.get("status_code") or 200),
                                success=True,
                                engine="redis_cache",
                                elapsed_ms=0.0,
                            )
                        else:
                            remaining.append(u)
                    urls_to_fetch = remaining
            except Exception:
                cache = None

        engine = "redis_cache"
        fresh_pages: List[ScrapedPage] = []
        if urls_to_fetch:
            engine = "firecrawl"
            fetched = await self._scrape_via_firecrawl(urls_to_fetch)

            if fetched is None:
                engine = "crawl4ai_remote"
                fetched = await self._scrape_via_remote_crawl4ai(urls_to_fetch)

            if fetched is None:
                fetched = await self._scrape_via_local_sdk(urls_to_fetch)
                if fetched is not None:
                    engine = "crawl4ai_local_sdk"

            if fetched is None:
                engine = "httpx_lxml_fallback"
                fetched = await self._scrape_via_httpx(urls_to_fetch)

            fresh_pages = fetched or []

            if cache is not None and fresh_pages:
                for p in fresh_pages:
                    if p.success and p.content:
                        try:
                            ukey = f"scrape:v1:{hashlib.sha256(p.url.encode('utf-8')).hexdigest()[:24]}"
                            cache.set_json(
                                ukey,
                                {
                                    "url": p.url,
                                    "title": p.title,
                                    "content": p.content[:4000],
                                    "word_count": p.word_count,
                                    "status_code": p.status_code,
                                },
                                ttl_seconds=1800,
                            )
                        except Exception:
                            pass

        fresh_by_url = {p.url: p for p in fresh_pages}
        pages: List[ScrapedPage] = []
        for u in target_urls:
            if u in cached_pages_by_url:
                pages.append(cached_pages_by_url[u])
            elif u in fresh_by_url:
                pages.append(fresh_by_url[u])
        if cached_pages_by_url and fresh_pages:
            engine = f"redis_cache+{engine}"

        succeeded = sum(1 for p in pages if p.success)
        failed = len(pages) - succeeded
        elapsed = round(time.monotonic() - t0, 3)

        return ScrapeBatchResult(
            pages=pages,
            attempted=len(pages),
            succeeded=succeeded,
            failed=failed,
            engine=engine,
            elapsed_seconds=elapsed,
        )

    def scrape_urls_sync(
        self, urls: Sequence[str], *, max_urls: Optional[int] = None
    ) -> ScrapeBatchResult:
        """Synchronous wrapper safe whether or not an event loop is already running."""
        try:
            asyncio.get_running_loop()
            in_running_loop = True
        except RuntimeError:
            in_running_loop = False

        if not in_running_loop:
            return asyncio.run(self.scrape_urls(urls, max_urls=max_urls))

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                lambda: asyncio.run(self.scrape_urls(urls, max_urls=max_urls))
            )
            return future.result()

    def check_health(self) -> Dict[str, Any]:
        """Probe the active scraper engine (Firecrawl, Crawl4AI worker, or fallback)."""
        if (self._settings.firecrawl_api_key or "").strip():
            fc_url = (self._settings.firecrawl_base_url or "https://api.firecrawl.dev").rstrip("/")
            return {
                "status": "operational",
                "mode": "firecrawl",
                "latency_ms": 0.0,
                "details": {
                    "mode": "firecrawl",
                    "provider": "Firecrawl Cloud API",
                    "base_url": fc_url,
                    "batch_size": self._settings.firecrawl_batch_size,
                    "max_concurrency": self._settings.firecrawl_max_concurrency,
                    "max_urls": self._settings.scraper_max_urls,
                },
                "error_message": None,
            }

        base_url = self._settings.crawl4ai_base_url.rstrip("/")
        if not base_url:
            if self._settings.crawl4ai_enable_local_sdk:
                return {
                    "status": "operational",
                    "mode": "local_sdk",
                    "latency_ms": 0.0,
                    "details": {
                        "mode": "local_sdk",
                        "max_urls": self._settings.scraper_max_urls,
                    },
                    "error_message": None,
                }
            return {
                "status": "not_configured",
                "mode": "fallback_httpx",
                "latency_ms": None,
                "details": {
                    "mode": "fallback_httpx",
                    "note": "Async httpx+lxml fallback active (Set CRAWL4AI_BASE_URL for full Chromium rendering)",
                    "max_urls": self._settings.scraper_max_urls,
                },
                "error_message": None,
            }

        t0 = time.monotonic()
        try:
            resp = httpx.get(f"{base_url}/health", timeout=3.0)
            latency_ms = round((time.monotonic() - t0) * 1000, 2)
            if resp.status_code < 400:
                return {
                    "status": "operational",
                    "mode": "remote_worker",
                    "latency_ms": latency_ms,
                    "details": {
                        "mode": "remote_worker",
                        "base_url": base_url,
                        "batch_size": self._settings.crawl4ai_batch_size,
                        "concurrency": self._settings.crawl4ai_concurrency,
                        "max_urls": self._settings.scraper_max_urls,
                    },
                    "error_message": None,
                }
            return {
                "status": "unavailable",
                "mode": "remote_worker",
                "latency_ms": latency_ms,
                "details": {"mode": "remote_worker", "base_url": base_url},
                "error_message": f"Crawl4AI /health returned HTTP {resp.status_code}",
            }
        except Exception as exc:
            latency_ms = round((time.monotonic() - t0) * 1000, 2)
            return {
                "status": "unavailable",
                "mode": "remote_worker",
                "latency_ms": latency_ms,
                "details": {"mode": "remote_worker", "base_url": base_url},
                "error_message": redact(str(exc)),
            }


WebScraperService = Crawl4AIScraperService

__all__ = [
    "Crawl4AIScraperService",
    "WebScraperService",
    "ScrapeBatchResult",
    "ScrapedPage",
]
