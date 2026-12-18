"""
Multi-Source Search System
===========================
Searches across multiple sources simultaneously and aggregates results:
  - Tavily           (general web — needs TAVILY_API_KEY)
  - arXiv            (academic papers — free, no key)
  - Wikipedia        (encyclopedia — free, no key)
  - DuckDuckGo       (fallback web — free, no key)
  - HuggingFace      (AI/ML papers — needs HF_TOKEN)
  - NewsAPI          (news — optional, needs NEWS_API_KEY)
  - Google Scholar   (academic — optional, needs SERP_API_KEY)

Sources are selected based on the `suggested_source_types` from the
query intake system and deduplicated by URL.
"""

from abc import ABC, abstractmethod
from pydantic import BaseModel, Field
from typing import Any, Optional
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import os
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
import xml.etree.ElementTree as ET
import requests
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

load_dotenv()

console = Console()


# ─── Data Model ──────────────────────────────────────────────────────────────


class SearchResult(BaseModel):
    """A single result from any search source."""
    title: str = Field(description="Title of the result")
    url: str = Field(description="URL of the result")
    snippet: str = Field(description="Text snippet / summary")
    source_name: str = Field(description="Name of the source (e.g. 'arXiv')")
    source_type: str = Field(description="Category (e.g. 'academic', 'web')")

    # Optional metadata. A value is populated only when the provider actually
    # supplies it; the evaluator must never invent missing fields.
    source_id: Optional[str] = Field(default=None, description="Existing source record ID, if known")
    publisher: Optional[str] = Field(default=None, description="Publisher or website name")
    authors: list[str] = Field(default_factory=list, description="Named authors/creators")
    publication_date: Optional[str] = Field(default=None, description="ISO date or year supplied by the provider")
    doi: Optional[str] = Field(default=None, description="DOI supplied by the provider")
    venue: Optional[str] = Field(default=None, description="Publication venue, when supplied")
    methodology: Optional[str] = Field(default=None, description="Methodology description, when supplied")
    peer_reviewed: Optional[bool] = Field(default=None, description="True only when peer review is explicitly verified")
    references_available: Optional[bool] = Field(default=None, description="Whether supporting references are explicitly reported")
    source_nature: Optional[str] = Field(default=None, description="primary, secondary, review, etc.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional provider metadata")


# ─── Abstract Base ───────────────────────────────────────────────────────────


class BaseSearchSource(ABC):
    """Every search source must implement this interface."""
    name: str = "Unknown"
    source_type: str = "web"

    @abstractmethod
    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        """Run a search and return a list of results."""

    def is_available(self) -> bool:
        """Return False if a required API key is missing."""
        return True


# ─── Source Implementations ──────────────────────────────────────────────────


class TavilySearch(BaseSearchSource):
    """General web search via Tavily API."""
    name = "Tavily"
    source_type = "web"

    def __init__(self):
        from tavily import TavilyClient
        api_key = os.getenv("TAVILY_API_KEY")
        self.client = TavilyClient(api_key=api_key) if api_key else None

    def is_available(self) -> bool:
        return self.client is not None

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            clamped = max(1, min(int(max_results), 20))
            data = self.client.search(query=query, max_results=clamped)
            return [
                SearchResult(
                    title=r.get("title", "Untitled"),
                    url=r.get("url", ""),
                    snippet=r.get("content", "")[:500],
                    source_name=self.name,
                    source_type=self.source_type,
                    publisher=r.get("publisher") or None,
                    authors=[r["author"]] if r.get("author") else [],
                    publication_date=r.get("published_date") or None,
                    doi=r.get("doi") or None,
                )
                for r in data.get("results", [])
            ]
        except Exception as e:
            console.print(f"    [dim red]⚠ Tavily search failed: {e}[/dim red]")
            return []


class ArxivSearch(BaseSearchSource):
    """Academic paper search via the arXiv Atom API (free, no key)."""
    name = "arXiv"
    source_type = "academic"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            resp = requests.get(
                "http://export.arxiv.org/api/query",
                params={
                    "search_query": f"all:{query}",
                    "start": 0,
                    "max_results": max_results,
                    "sortBy": "relevance",
                    "sortOrder": "descending",
                },
                timeout=15,
            )
            resp.raise_for_status()

            ns = {"atom": "http://www.w3.org/2005/Atom"}
            root = ET.fromstring(resp.text)
            results = []

            for entry in root.findall("atom:entry", ns):
                title_el = entry.find("atom:title", ns)
                summary_el = entry.find("atom:summary", ns)
                id_el = entry.find("atom:id", ns)

                title = (title_el.text or "").strip().replace("\n", " ") if title_el is not None else "Untitled"
                snippet = (summary_el.text or "").strip().replace("\n", " ")[:500] if summary_el is not None else ""
                url = (id_el.text or "").strip() if id_el is not None else ""

                authors = [
                    (author_el.findtext("atom:name", default="", namespaces=ns) or "").strip()
                    for author_el in entry.findall("atom:author", ns)
                ]
                authors = [name for name in authors if name]
                published_el = entry.find("atom:published", ns)
                doi_el = entry.find("{http://arxiv.org/schemas/atom}doi")
                journal_ref_el = entry.find("{http://arxiv.org/schemas/atom}journal_ref")

                results.append(SearchResult(
                    title=title,
                    url=url,
                    snippet=snippet,
                    source_name=self.name,
                    source_type=self.source_type,
                    publisher="arXiv",
                    authors=authors,
                    publication_date=(published_el.text or "")[:10] if published_el is not None else None,
                    doi=(doi_el.text or "").strip() if doi_el is not None else None,
                    venue=((journal_ref_el.text or "").strip() if journal_ref_el is not None else "") or "arXiv",
                ))

            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ arXiv search failed: {e}[/dim red]")
            return []


class WikipediaSearch(BaseSearchSource):
    """Encyclopedia search via the MediaWiki API (free, no key)."""
    name = "Wikipedia"
    source_type = "encyclopedia"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                headers={"User-Agent": "ResearchAI/1.0 (https://github.com/ayushgupta-h/AI_Reasearch)"},
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": max_results,
                    "format": "json",
                    "utf8": 1,
                },
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()

            results = []
            for item in data.get("query", {}).get("search", []):
                # Strip HTML tags from the snippet
                raw_snippet = item.get("snippet", "")
                clean_snippet = re.sub(r"<[^>]+>", "", raw_snippet)

                page_title = item.get("title", "Untitled")
                page_url = f"https://en.wikipedia.org/wiki/{page_title.replace(' ', '_')}"

                results.append(SearchResult(
                    title=page_title,
                    url=page_url,
                    snippet=clean_snippet[:500],
                    source_name=self.name,
                    source_type=self.source_type,
                    publisher="Wikipedia",
                ))

            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ Wikipedia search failed: {e}[/dim red]")
            return []


class DuckDuckGoSearch(BaseSearchSource):
    """Fallback web search via DuckDuckGo (free, no key)."""
    name = "DuckDuckGo"
    source_type = "web"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            from duckduckgo_search import DDGS
            results = []
            with DDGS() as ddgs:
                for r in ddgs.text(query, max_results=max_results):
                    results.append(SearchResult(
                        title=r.get("title", "Untitled"),
                        url=r.get("href", ""),
                        snippet=r.get("body", "")[:500],
                        source_name=self.name,
                        source_type=self.source_type,
                    ))
            return results
        except ImportError:
            console.print("    [dim red]⚠ duckduckgo-search not installed, skipping[/dim red]")
            return []
        except Exception as e:
            console.print(f"    [dim red]⚠ DuckDuckGo search failed: {e}[/dim red]")
            return []


class NewsAPISearch(BaseSearchSource):
    """News article search via NewsAPI (needs NEWS_API_KEY)."""
    name = "NewsAPI"
    source_type = "news"

    def __init__(self):
        self.api_key = os.getenv("NEWS_API_KEY")

    def is_available(self) -> bool:
        return self.api_key is not None

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            resp = requests.get(
                "https://newsapi.org/v2/everything",
                params={
                    "q": query,
                    "pageSize": max_results,
                    "sortBy": "relevancy",
                    "language": "en",
                    "apiKey": self.api_key,
                },
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()

            return [
                SearchResult(
                    title=a.get("title") or "Untitled",
                    url=a.get("url") or "",
                    snippet=(a.get("description") or "")[:500],
                    source_name=self.name,
                    source_type=self.source_type,
                    publisher=(a.get("source") or {}).get("name") if isinstance(a.get("source"), dict) else None,
                    authors=[a["author"]] if a.get("author") else [],
                    publication_date=a.get("publishedAt") or None,
                )
                for a in data.get("articles", [])
            ]
        except Exception as e:
            console.print(f"    [dim red]⚠ NewsAPI search failed: {e}[/dim red]")
            return []


class GoogleScholarSearch(BaseSearchSource):
    """Academic search via SerpAPI's Google Scholar engine (needs SERP_API_KEY)."""
    name = "Google Scholar"
    source_type = "academic"

    def __init__(self):
        self.api_key = os.getenv("SERP_API_KEY")

    def is_available(self) -> bool:
        return self.api_key is not None

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            resp = requests.get(
                "https://serpapi.com/search",
                params={
                    "engine": "google_scholar",
                    "q": query,
                    "num": max_results,
                    "api_key": self.api_key,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()

            return [
                SearchResult(
                    title=r.get("title", "Untitled"),
                    url=r.get("link", ""),
                    snippet=r.get("snippet", "")[:500],
                    source_name=self.name,
                    source_type=self.source_type,
                    venue=(r.get("publication_info") or {}).get("summary") if isinstance(r.get("publication_info"), dict) else None,
                    authors=[
                        author.get("name")
                        for author in (r.get("publication_info") or {}).get("authors", [])
                        if isinstance(author, dict) and author.get("name")
                    ] if isinstance(r.get("publication_info"), dict) else [],
                    publication_date=(
                        str(r.get("publication_info", {}).get("year"))
                        if isinstance(r.get("publication_info"), dict) and r.get("publication_info", {}).get("year")
                        else None
                    ),
                )
                for r in data.get("organic_results", [])
            ]
        except Exception as e:
            console.print(f"    [dim red]⚠ Google Scholar search failed: {e}[/dim red]")
            return []


class HuggingFaceSearch(BaseSearchSource):
    """Search AI/ML research papers on HuggingFace Hub (needs HF_TOKEN)."""
    name = "HuggingFace Papers"
    source_type = "academic"

    def __init__(self):
        self.api_token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACEHUB_API_TOKEN")

    def is_available(self) -> bool:
        return self.api_token is not None

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        try:
            headers = {"Authorization": f"Bearer {self.api_token}"}

            # ── Try the HF daily papers / search API ─────────────
            resp = requests.get(
                "https://huggingface.co/api/daily_papers",
                params={"search": query, "limit": max_results},
                headers=headers,
                timeout=10,
            )

            results: list[SearchResult] = []

            if resp.status_code == 200:
                papers = resp.json()
                if isinstance(papers, list):
                    for p in papers[:max_results]:
                        paper = p.get("paper", p) if isinstance(p, dict) else p
                        paper_id = paper.get("id", "")
                        title = paper.get("title", "Untitled")
                        summary = paper.get("summary", "")[:500]
                        url = f"https://huggingface.co/papers/{paper_id}" if paper_id else ""

                        authors = []
                        for author in paper.get("authors", []) or []:
                            if isinstance(author, dict):
                                name = author.get("name") or author.get("fullname")
                            else:
                                name = str(author)
                            if name:
                                authors.append(str(name))

                        results.append(SearchResult(
                            title=title,
                            url=url,
                            snippet=summary,
                            source_name=self.name,
                            source_type=self.source_type,
                            publisher="Hugging Face",
                            authors=authors,
                            publication_date=paper.get("publishedAt") or None,
                        ))

            # ── Fallback: search HF models for research context ──
            if len(results) < max_results:
                remaining = max_results - len(results)
                model_resp = requests.get(
                    "https://huggingface.co/api/models",
                    params={
                        "search": query,
                        "limit": remaining,
                        "sort": "downloads",
                        "direction": "-1",
                    },
                    headers=headers,
                    timeout=10,
                )
                if model_resp.status_code == 200:
                    for m in model_resp.json()[:remaining]:
                        model_id = m.get("modelId", m.get("id", ""))
                        tags = m.get("tags", [])
                        pipeline_tag = m.get("pipeline_tag", "")
                        desc = (
                            f"Model: {model_id} | "
                            f"Pipeline: {pipeline_tag} | "
                            f"Tags: {', '.join(tags[:5])} | "
                            f"Downloads: {m.get('downloads', 'N/A')}"
                        )
                        results.append(SearchResult(
                            title=model_id,
                            url=f"https://huggingface.co/{model_id}",
                            snippet=desc[:500],
                            source_name=self.name,
                            source_type="technical_docs",
                        ))

            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ HuggingFace search failed: {e}[/dim red]")
            return []


_TRACKING_QUERY_PARAMS = {
    "ref", "ref_src", "fbclid", "gclid", "mc_cid", "mc_eid",
    "trk", "si", "source", "share", "igshid", "s", "ved", "usg",
    "yclid", "msclkid", "hsctatracking", "_hsenc", "_hsmi",
}

_ACADEMIC_REPOSITORY_DOMAINS = {
    "doi.org", "dx.doi.org", "arxiv.org", "pubmed.ncbi.nlm.nih.gov",
    "semanticscholar.org", "openalex.org", "huggingface.co",
}

_LOW_VALUE_SNIPPET_MARKERS = (
    "agree & join linkedin",
    "sign in to view more content",
    "join now to see what you are missing",
    "you need to enable javascript to run this app",
    "attention required! | cloudflare",
    "just a moment...",
    "403 forbidden",
    "access denied",
    "please enable cookies",
    "verify you are human",
)


def _extract_domain(url: str) -> str:
    """Return normalized lowercase host without leading www. or m."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        host = urlparse(raw).netloc.lower().split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        elif host.startswith("m."):
            host = host[2:]
        return host
    except Exception:
        return ""


def _is_low_value_snippet(title: str, snippet: str, url: str = "") -> bool:
    """Return True for login walls, Cloudflare blocks, and empty boilerplate."""
    combined = f"{title or ''} {snippet or ''}".lower()
    if any(marker in combined for marker in _LOW_VALUE_SNIPPET_MARKERS):
        return True
    # Filter Quora/LinkedIn redirect noise when no real content exists
    domain = _extract_domain(url)
    if domain in {"quora.com"} and len((snippet or "").strip()) < 60:
        return True
    return False


def _query_significant_terms(queries: list[str]) -> set[str]:
    """Extract significant lowercase terms (>=3 chars) across search queries."""
    stop = {
        "the", "and", "for", "with", "from", "that", "this", "into", "are",
        "was", "were", "has", "have", "about", "over", "under", "between",
        "give", "list", "show", "tell", "find", "all", "last", "days",
        "recent", "latest", "best", "top", "how", "what", "when", "where",
        "which", "who", "why", "can", "will", "could", "should", "using",
        "based", "across", "within", "evidence", "analysis", "research",
        "studies", "study", "data", "report", "pdf", "analyze",
    }
    terms: set[str] = set()
    for q in queries:
        for tok in re.findall(r"[a-z0-9]{3,}", (q or "").lower()):
            if tok not in stop:
                terms.add(tok)
    return terms


def _is_relevant_academic_hit(query_terms: set[str], title: str, snippet: str) -> bool:
    """Ensure loose academic metadata matches overlap with actual query concepts."""
    if not query_terms:
        return True
    text_terms = set(re.findall(r"[a-z0-9]{3,}", f"{title or ''} {snippet or ''}".lower()))
    overlap = len(query_terms & text_terms)
    required = 1 if len(query_terms) <= 2 else 2
    return overlap >= required


def _canonical_url(url: str) -> str:
    """Normalize a URL by unifying http/https, stripping www., tracking params, fragments, and trailing slashes."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        scheme = parsed.scheme.lower()
        if scheme in ("http", "https"):
            scheme = "https"
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        elif netloc.startswith("m."):
            netloc = netloc[2:]
        clean_qs = sorted(
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
        )
        clean_path = parsed.path.rstrip("/") or "/"
        return urlunparse(
            (
                scheme,
                netloc,
                clean_path,
                parsed.params,
                urlencode(clean_qs),
                "",
            )
        )
    except Exception:
        return raw


def _reconstruct_openalex_abstract(inverted_index: Any) -> str:
    """Reconstruct plaintext abstract from OpenAlex abstract_inverted_index."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        if not isinstance(idxs, list):
            continue
        for pos in idxs:
            if isinstance(pos, int):
                positions[pos] = str(word)
    if not positions:
        return ""
    return " ".join(positions[i] for i in sorted(positions.keys()))[:500]


class OpenAlexSearch(BaseSearchSource):
    """Scholarly works search via OpenAlex REST API (free, no key)."""

    name = "OpenAlex"
    source_type = "academic"

    def search(self, query: str, max_results: int = 20) -> list[SearchResult]:
        try:
            per_page = max(1, min(int(max_results), 50))
            resp = requests.get(
                "https://api.openalex.org/works",
                params={
                    "search": query,
                    "per-page": per_page,
                    "mailto": "research-ai@quest.local",
                },
                timeout=12,
            )
            resp.raise_for_status()
            data = resp.json()
            results: list[SearchResult] = []
            for work in data.get("results", []) or []:
                if not isinstance(work, dict):
                    continue
                oa_info = work.get("open_access") or {}
                primary_loc = work.get("primary_location") or {}
                source_meta = primary_loc.get("source") or {}
                url = (
                    (oa_info.get("oa_url") if isinstance(oa_info, dict) else None)
                    or (
                        primary_loc.get("landing_page_url")
                        if isinstance(primary_loc, dict)
                        else None
                    )
                    or work.get("doi")
                    or work.get("id")
                    or ""
                )
                if not url:
                    continue
                authors = []
                for auth in work.get("authorships", []) or []:
                    if isinstance(auth, dict):
                        author_obj = auth.get("author") or {}
                        name = (
                            author_obj.get("display_name")
                            if isinstance(author_obj, dict)
                            else None
                        )
                        if name:
                            authors.append(str(name))
                abstract = _reconstruct_openalex_abstract(
                    work.get("abstract_inverted_index")
                )
                venue = (
                    source_meta.get("display_name")
                    if isinstance(source_meta, dict)
                    else None
                )
                year = work.get("publication_year")
                results.append(
                    SearchResult(
                        title=str(work.get("title") or "Untitled"),
                        url=str(url),
                        snippet=abstract or f"OpenAlex scholarly work ({venue or 'academic'})",
                        source_name=self.name,
                        source_type=self.source_type,
                        publisher=venue,
                        authors=authors[:10],
                        publication_date=str(year) if year else None,
                        doi=str(work.get("doi")) if work.get("doi") else None,
                        venue=venue,
                        peer_reviewed=True if work.get("type") == "article" else None,
                    )
                )
            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ OpenAlex search failed: {e}[/dim red]")
            return []


class SemanticScholarSearch(BaseSearchSource):
    """Academic paper search via Semantic Scholar Graph API."""

    name = "Semantic Scholar"
    source_type = "academic"

    def __init__(self):
        self.api_key = os.getenv("SEMANTIC_SCHOLAR_API_KEY")

    def search(self, query: str, max_results: int = 20) -> list[SearchResult]:
        try:
            limit = max(1, min(int(max_results), 50))
            headers = {"x-api-key": self.api_key} if self.api_key else {}
            resp = requests.get(
                "https://api.semanticscholar.org/graph/v1/paper/search",
                params={
                    "query": query,
                    "limit": limit,
                    "fields": "title,url,abstract,year,authors,venue,externalIds,openAccessPdf",
                },
                headers=headers,
                timeout=12,
            )
            resp.raise_for_status()
            data = resp.json()
            results: list[SearchResult] = []
            for paper in data.get("data", []) or []:
                if not isinstance(paper, dict):
                    continue
                oa_pdf = paper.get("openAccessPdf") or {}
                url = (
                    (oa_pdf.get("url") if isinstance(oa_pdf, dict) else None)
                    or paper.get("url")
                    or ""
                )
                if not url:
                    continue
                ext_ids = paper.get("externalIds") or {}
                doi = ext_ids.get("DOI") if isinstance(ext_ids, dict) else None
                authors = [
                    str(a.get("name"))
                    for a in (paper.get("authors") or [])
                    if isinstance(a, dict) and a.get("name")
                ]
                results.append(
                    SearchResult(
                        title=str(paper.get("title") or "Untitled"),
                        url=str(url),
                        snippet=str(paper.get("abstract") or "")[:500],
                        source_name=self.name,
                        source_type=self.source_type,
                        authors=authors[:10],
                        publication_date=(
                            str(paper.get("year")) if paper.get("year") else None
                        ),
                        doi=str(doi) if doi else None,
                        venue=paper.get("venue") or None,
                    )
                )
            return results
        except Exception as e:
            console.print(
                f"    [dim red]⚠ Semantic Scholar search failed: {e}[/dim red]"
            )
            return []


class PubMedSearch(BaseSearchSource):
    """Biomedical & life-sciences literature search via NCBI E-utilities (free)."""

    name = "PubMed"
    source_type = "academic"

    def search(self, query: str, max_results: int = 20) -> list[SearchResult]:
        try:
            retmax = max(1, min(int(max_results), 50))
            search_resp = requests.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                params={
                    "db": "pubmed",
                    "term": query,
                    "retmax": retmax,
                    "retmode": "json",
                },
                timeout=12,
            )
            search_resp.raise_for_status()
            id_list = (
                search_resp.json().get("esearchresult", {}).get("idlist", []) or []
            )
            if not id_list:
                return []

            summary_resp = requests.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                params={
                    "db": "pubmed",
                    "id": ",".join(str(pid) for pid in id_list),
                    "retmode": "json",
                },
                timeout=12,
            )
            summary_resp.raise_for_status()
            summary_map = summary_resp.json().get("result", {}) or {}

            results: list[SearchResult] = []
            for pid in id_list:
                rec = summary_map.get(str(pid))
                if not isinstance(rec, dict):
                    continue
                authors = [
                    str(a.get("name"))
                    for a in (rec.get("authors") or [])
                    if isinstance(a, dict) and a.get("name")
                ]
                journal = rec.get("fulljournalname") or rec.get("source") or "PubMed"
                doi = None
                for aid in rec.get("articleids", []) or []:
                    if isinstance(aid, dict) and aid.get("idtype") == "doi":
                        doi = aid.get("value")
                        break
                title = str(rec.get("title") or "Untitled").strip()
                pubdate = rec.get("pubdate") or None
                results.append(
                    SearchResult(
                        title=title,
                        url=f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
                        snippet=f"{title} — {journal} ({pubdate or 'n.d.'})"[:500],
                        source_name=self.name,
                        source_type=self.source_type,
                        publisher=str(journal),
                        authors=authors[:10],
                        publication_date=str(pubdate) if pubdate else None,
                        doi=str(doi) if doi else None,
                        venue=str(journal),
                        peer_reviewed=True,
                    )
                )
            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ PubMed search failed: {e}[/dim red]")
            return []


class CrossrefSearch(BaseSearchSource):
    """DOI & scholarly metadata search via Crossref API (free, no key)."""

    name = "Crossref"
    source_type = "academic"

    def search(self, query: str, max_results: int = 20) -> list[SearchResult]:
        try:
            rows = max(1, min(int(max_results), 30))
            resp = requests.get(
                "https://api.crossref.org/works",
                params={"query": query, "rows": rows},
                headers={
                    "User-Agent": "ResearchAIQuest/1.0 (mailto:research-ai@quest.local)"
                },
                timeout=12,
            )
            resp.raise_for_status()
            items = resp.json().get("message", {}).get("items", []) or []
            results: list[SearchResult] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                doi = item.get("DOI") or ""
                url = item.get("URL") or (f"https://doi.org/{doi}" if doi else "")
                if not url:
                    continue
                titles = item.get("title") or []
                title = str(titles[0]) if isinstance(titles, list) and titles else "Untitled"
                authors = []
                for auth in item.get("author", []) or []:
                    if isinstance(auth, dict):
                        full = " ".join(
                            p
                            for p in (auth.get("given"), auth.get("family"))
                            if p
                        ).strip()
                        if full:
                            authors.append(full)
                issued = item.get("issued", {}).get("date-parts", [[]])
                year = (
                    str(issued[0][0])
                    if isinstance(issued, list) and issued and issued[0]
                    else None
                )
                container = item.get("container-title") or []
                venue = str(container[0]) if isinstance(container, list) and container else None
                abstract = re.sub(r"<[^>]+>", "", str(item.get("abstract") or ""))
                results.append(
                    SearchResult(
                        title=title,
                        url=str(url),
                        snippet=(abstract or f"Crossref DOI record in {venue or 'academic literature'}")[:500],
                        source_name=self.name,
                        source_type=self.source_type,
                        publisher=item.get("publisher") or venue,
                        authors=authors[:10],
                        publication_date=year,
                        doi=str(doi) if doi else None,
                        venue=venue,
                    )
                )
            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ Crossref search failed: {e}[/dim red]")
            return []


class FirecrawlSearch(BaseSearchSource):
    """Web search & content discovery via Firecrawl /v1/search API."""

    name = "Firecrawl Search"
    source_type = "web"

    def __init__(self):
        self.api_key = os.getenv("FIRECRAWL_API_KEY")
        self.base_url = (
            os.getenv("FIRECRAWL_BASE_URL") or "https://api.firecrawl.dev"
        ).rstrip("/")

    def is_available(self) -> bool:
        return bool(self.api_key)

    def search(self, query: str, max_results: int = 20) -> list[SearchResult]:
        if not self.api_key:
            return []
        try:
            limit = max(1, min(int(max_results), 30))
            resp = requests.post(
                f"{self.base_url}/v1/search",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={"query": query, "limit": limit},
                timeout=15,
            )
            resp.raise_for_status()
            payload = resp.json()
            items = payload.get("data", []) if isinstance(payload, dict) else []
            results: list[SearchResult] = []
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                if not url:
                    continue
                snippet = str(
                    item.get("description")
                    or item.get("markdown")
                    or item.get("snippet")
                    or ""
                ).strip()[:500]
                results.append(
                    SearchResult(
                        title=str(item.get("title") or "Untitled"),
                        url=url,
                        snippet=snippet,
                        source_name=self.name,
                        source_type=self.source_type,
                    )
                )
            return results
        except Exception as e:
            console.print(f"    [dim red]⚠ Firecrawl search failed: {e}[/dim red]")
            return []


# ─── Source → Covered Types Mapping ──────────────────────────────────────────
#
# Tells the orchestrator which requested source_types each source can satisfy.
# For example, if the intake suggests "academic", the orchestrator will
# activate arXiv, Wikipedia, Google Scholar, and HuggingFace Papers.

SOURCE_COVERAGE: dict[str, list[str]] = {
    "tavily":           ["web", "news", "technical_docs", "government", "industry_reports", "blogs"],
    "firecrawl":        ["web", "news", "technical_docs", "government", "industry_reports", "blogs"],
    "arxiv":            ["academic"],
    "wikipedia":        ["academic", "technical_docs"],
    "duckduckgo":       ["web", "news", "technical_docs", "government", "industry_reports", "blogs"],
    "huggingface":      ["academic", "technical_docs"],
    "newsapi":          ["news"],
    "google_scholar":   ["academic"],
    "openalex":         ["academic"],
    "semantic_scholar": ["academic"],
    "pubmed":           ["academic"],
    "crossref":         ["academic"],
}


# ─── Orchestrator ────────────────────────────────────────────────────────────


class SearchOrchestrator:
    """
    Orchestrates searches across all available sources.

    Usage::

        orch = SearchOrchestrator()
        results = orch.search("AI in healthcare", source_types=["academic", "news"])
        print(orch.format_results(results))
    """

    def __init__(self):
        self.sources: dict[str, BaseSearchSource] = {
            "tavily":           TavilySearch(),
            "firecrawl":        FirecrawlSearch(),
            "arxiv":            ArxivSearch(),
            "wikipedia":        WikipediaSearch(),
            "duckduckgo":       DuckDuckGoSearch(),
            "huggingface":      HuggingFaceSearch(),
            "newsapi":          NewsAPISearch(),
            "google_scholar":   GoogleScholarSearch(),
            "openalex":         OpenAlexSearch(),
            "semantic_scholar": SemanticScholarSearch(),
            "pubmed":           PubMedSearch(),
            "crossref":         CrossrefSearch(),
        }

    # ── Source selection ─────────────────────────────────────────

    def get_available_sources(self) -> dict[str, BaseSearchSource]:
        """Return only sources whose API keys / deps are present."""
        return {
            name: src for name, src in self.sources.items()
            if src.is_available()
        }

    def select_sources(
        self, requested_types: list[str] | None = None
    ) -> dict[str, BaseSearchSource]:
        """
        Pick the sources that cover the requested source_types.
        Falls back to Tavily + DuckDuckGo if nothing matches.
        """
        available = self.get_available_sources()

        if not requested_types:
            return available

        # Normalise requested types
        requested = [t.lower().strip() for t in requested_types]

        selected: dict[str, BaseSearchSource] = {}
        for name, src in available.items():
            covers = SOURCE_COVERAGE.get(name, [])
            if any(rt in covers for rt in requested):
                selected[name] = src

        # Guarantee at least one web source
        if not selected:
            for fallback in ("tavily", "duckduckgo"):
                if fallback in available:
                    selected[fallback] = available[fallback]
                    break

        return selected

    # ── Core search ──────────────────────────────────────────────

    def search(
        self,
        query: str,
        source_types: list[str] | None = None,
        max_results_per_source: int = 3,
        max_results_per_domain: int = 3,
    ) -> list[SearchResult]:
        """
        Search across selected sources and return domain-diverse, de-duplicated results.
        """
        sources = self.select_sources(source_types)
        all_results: list[SearchResult] = []
        seen_urls: set[str] = set()
        seen_title_keys: set[tuple[str, str]] = set()
        domain_counts: dict[str, int] = {}
        query_terms = _query_significant_terms([query])

        for name, src in sources.items():
            console.print(f"    [dim]🔎 Searching {src.name}...[/dim]")
            try:
                hits = src.search(query, max_results=max_results_per_source)
            except Exception as exc:
                console.print(f"    [dim red]⚠ {src.name} error: {exc}[/dim red]")
                hits = []

            added = 0
            for r in hits:
                if _is_low_value_snippet(r.title, r.snippet, r.url):
                    continue
                if r.source_name in ("Crossref", "OpenAlex") and not _is_relevant_academic_hit(
                    query_terms, r.title, r.snippet
                ):
                    continue
                canon = _canonical_url(r.url) if r.url else ""
                if canon and canon in seen_urls:
                    continue
                domain = _extract_domain(r.url)
                title_sig = re.sub(r"\W+", "", (r.title or "").lower())[:60]
                if len(title_sig) > 15 and (domain, title_sig) in seen_title_keys:
                    continue
                if domain and max_results_per_domain > 0:
                    cap = (
                        max(max_results_per_domain * 3, 10)
                        if domain in _ACADEMIC_REPOSITORY_DOMAINS
                        else max_results_per_domain
                    )
                    if domain_counts.get(domain, 0) >= cap:
                        continue
                if canon:
                    seen_urls.add(canon)
                if len(title_sig) > 15:
                    seen_title_keys.add((domain, title_sig))
                if domain:
                    domain_counts[domain] = domain_counts.get(domain, 0) + 1
                all_results.append(r)
                added += 1

            console.print(
                f"    [dim green]   ✓ {added} unique result(s) from {src.name}[/dim green]"
            )

        return all_results

    async def _async_search_source(
        self,
        executor: ThreadPoolExecutor,
        loop: asyncio.AbstractEventLoop,
        src_name: str,
        src: "BaseSearchSource",
        query: str,
        max_results_per_source: int,
    ) -> list[SearchResult]:
        """Run one blocking source.search() call inside a thread-pool executor (with Redis cache)."""
        cache = None
        cache_key = ""
        if not os.getenv("PYTEST_CURRENT_TEST"):
            try:
                from app.infrastructure.redis_cache import RedisCacheService, get_shared_cache

                shared = get_shared_cache()
                if isinstance(shared, RedisCacheService):
                    cache = shared
                    q_sig = hashlib.sha256(query.strip().lower().encode("utf-8")).hexdigest()[:24]
                    cache_key = f"search:v1:{src_name}:{int(max_results_per_source)}:{q_sig}"
                    cached_items = cache.get_json(cache_key)
                    if isinstance(cached_items, list) and cached_items:
                        console.print(f"    [dim]⚡ [{src_name}] Cache hit: {query[:60]}...[/dim]")
                        return [SearchResult(**item) for item in cached_items if isinstance(item, dict)]
            except Exception:
                cache = None

        console.print(f"    [dim]🔎 [{src_name}] Searching: {query[:60]}...[/dim]")
        try:
            hits = await loop.run_in_executor(
                executor,
                lambda: src.search(query, max_results=max_results_per_source),
            )
            if cache is not None and cache_key and hits:
                try:
                    cache.set_json(
                        cache_key,
                        [r.model_dump(mode="json") for r in hits],
                        ttl_seconds=900,
                    )
                except Exception:
                    pass
            return hits
        except Exception as exc:
            console.print(f"    [dim red]⚠ {src.name} async error for '{query[:40]}': {exc}[/dim red]")
            return []

    async def async_search_all(
        self,
        queries: list[str],
        source_types: list[str] | None = None,
        max_results_per_source: int = 20,
        max_workers: int = 16,
        max_total_results: int = 250,
        max_results_per_domain: int = 3,
    ) -> list[SearchResult]:
        """
        Execute all (source × sub-query) pairs concurrently using asyncio.gather().

        Deduplicates strictly by canonical URL and (domain, title), filters
        login-wall boilerplate and off-topic academic hits, interleaves batches
        round-robin, and caps per-domain representation so deep runs span many
        distinct websites instead of inflating a few domains.
        """
        # Ensure queries is a valid non-empty list of strings
        clean_queries = [q for q in (queries or []) if q and isinstance(q, str) and q.strip()]
        if not clean_queries:
            return []

        sources = self.select_sources(source_types)
        loop = asyncio.get_event_loop()

        console.print(
            f"  [cyan]⚡ Async parallel search: {len(clean_queries)} sub-queries × "
            f"{len(sources)} sources = {len(clean_queries) * len(sources)} concurrent tasks[/cyan]"
        )

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            tasks = [
                self._async_search_source(
                    executor, loop, src_name, src, query, max_results_per_source
                )
                for query in clean_queries
                for src_name, src in sources.items()
            ]
            results_nested: list[list[SearchResult]] = await asyncio.gather(*tasks)

        # Interleave batches round-robin so no single source/sub-query dominates
        interleaved: list[SearchResult] = []
        max_batch_len = max((len(b) for b in results_nested), default=0)
        for idx in range(max_batch_len):
            for batch in results_nested:
                if idx < len(batch):
                    interleaved.append(batch[idx])

        has_web_hits = any(
            r.source_type != "academic" and r.url
            for r in interleaved
            if not _is_low_value_snippet(r.title, r.snippet, r.url)
        )
        query_terms = _query_significant_terms(clean_queries)

        seen_urls: set[str] = set()
        seen_title_keys: set[tuple[str, str]] = set()
        domain_counts: dict[str, int] = {}
        engine_counts: dict[str, int] = {}
        all_results: list[SearchResult] = []

        # Prevent a single academic metadata engine from flooding mixed runs
        academic_engine_cap = (
            max(10, int(max_total_results * 0.25))
            if has_web_hits and max_total_results > 0
            else max_total_results
        )

        for r in interleaved:
            if _is_low_value_snippet(r.title, r.snippet, r.url):
                continue
            if r.source_name in ("Crossref", "OpenAlex") and not _is_relevant_academic_hit(
                query_terms, r.title, r.snippet
            ):
                continue
            if (
                has_web_hits
                and r.source_name in ("Crossref", "OpenAlex", "PubMed")
                and academic_engine_cap > 0
                and engine_counts.get(r.source_name, 0) >= academic_engine_cap
            ):
                continue

            if r.url:
                canon = _canonical_url(r.url)
                if not canon or canon in seen_urls:
                    continue
                domain = _extract_domain(r.url)
                title_sig = re.sub(r"\W+", "", (r.title or "").lower())[:60]
                if len(title_sig) > 15 and (domain, title_sig) in seen_title_keys:
                    continue
                if domain and max_results_per_domain > 0:
                    cap = (
                        max(max_results_per_domain * 3, 10)
                        if domain in _ACADEMIC_REPOSITORY_DOMAINS
                        else max_results_per_domain
                    )
                    if domain_counts.get(domain, 0) >= cap:
                        continue
                seen_urls.add(canon)
                if len(title_sig) > 15:
                    seen_title_keys.add((domain, title_sig))
                if domain:
                    domain_counts[domain] = domain_counts.get(domain, 0) + 1
                engine_counts[r.source_name] = engine_counts.get(r.source_name, 0) + 1
                all_results.append(r)
            elif r.snippet:
                all_results.append(r)

            if max_total_results > 0 and len(all_results) >= max_total_results:
                break

        console.print(
            f"  [green]✓ Async search complete: {len(all_results)} unique results "
            f"across {len(domain_counts)} distinct domains[/green]"
        )
        return all_results

    # ── Display helpers ──────────────────────────────────────────

    def display_source_status(self):
        """Print a table showing which sources are available."""
        table = Table(title="🌐 Search Sources", show_lines=True)
        table.add_column("Source", style="bold white")
        table.add_column("Type", style="cyan")
        table.add_column("Status")
        table.add_column("Covers", style="dim")

        for name, src in self.sources.items():
            ok = src.is_available()
            status = (
                "[green]✅ Ready[/green]" if ok
                else "[dim red]❌ Missing API key[/dim red]"
            )
            covers = ", ".join(SOURCE_COVERAGE.get(name, []))
            table.add_row(src.name, src.source_type, status, covers)

        console.print(table)

    def display_search_summary(self, results: list[SearchResult]):
        """Print a summary panel grouping results by source."""
        grouped = self.get_results_by_source(results)

        lines = []
        for source_name, items in grouped.items():
            lines.append(f"  [bold]{source_name}[/bold]: {len(items)} result(s)")

        lines.append(f"\n  [bold green]Total unique results: {len(results)}[/bold green]")

        console.print(Panel(
            "\n".join(lines),
            title="📊 Multi-Source Search Summary",
            style="blue",
        ))

    # ── Formatting utilities ─────────────────────────────────────

    @staticmethod
    def format_results(results: list[SearchResult]) -> str:
        """Format results into a readable string for the LLM."""
        if not results:
            return "No search results found."

        parts: list[str] = []
        for i, r in enumerate(results, 1):
            details = []
            if r.publisher:
                details.append(f"Publisher/website: {r.publisher}")
            if r.authors:
                details.append(f"Authors: {', '.join(r.authors)}")
            if r.publication_date:
                details.append(f"Publication date: {r.publication_date}")
            if r.venue:
                details.append(f"Venue: {r.venue}")
            if r.doi:
                details.append(f"DOI: {r.doi}")
            if r.methodology:
                details.append(f"Methodology: {r.methodology}")
            if r.peer_reviewed is not None:
                details.append(
                    "Peer reviewed: " + ("yes (verified in metadata)" if r.peer_reviewed else "no")
                )
            if r.references_available is not None:
                details.append(
                    "Supporting references: "
                    + ("reported available" if r.references_available else "reported unavailable")
                )
            metadata = "\n".join(details)
            parts.append(
                f"[{i}] ({r.source_name} — {r.source_type})\n"
                f"Title: {r.title}\n"
                f"URL: {r.url}\n"
                f"Snippet: {r.snippet}"
                + (f"\n{metadata}" if metadata else "")
            )
        return "\n\n-----\n\n".join(parts)

    @staticmethod
    def get_all_urls(results: list[SearchResult]) -> list[str]:
        """Extract all unique URLs from results (canonicalized, preserving order)."""
        urls: list[str] = []
        seen: set[str] = set()
        for r in results:
            if not r.url:
                continue
            canon = _canonical_url(r.url)
            if canon and canon not in seen:
                seen.add(canon)
                urls.append(r.url)
        return urls

    @staticmethod
    def get_results_by_source(
        results: list[SearchResult],
    ) -> dict[str, list[SearchResult]]:
        """Group results by source name."""
        grouped: dict[str, list[SearchResult]] = {}
        for r in results:
            grouped.setdefault(r.source_name, []).append(r)
        return grouped
