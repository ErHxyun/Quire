from __future__ import annotations

import asyncio
import logging
import re
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_setting
from app.schemas.literature import (
    LiteratureSource,
    RawCandidatePaper,
    SourceSearchReport,
)

logger = logging.getLogger(__name__)

USER_AGENT = "ResearchWorkflowStudio/0.2 (+https://github.com/local/research-workflow)"
DEFAULT_TIMEOUT = 18.0


def _clean_text(text: str | None) -> str:
    if not text:
        return ""
    # Strip basic JATS/HTML tags returned by CrossRef/PubMed
    cleaned = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    if not inverted_index:
        return ""
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        for pos in positions:
            pairs.append((pos, word))
    pairs.sort(key=lambda item: item[0])
    return _clean_text(" ".join(word for _, word in pairs))


def _normalize_doi(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip().lower() or None


def _extract_arxiv_id(raw: str | None) -> str | None:
    if not raw:
        return None
    match = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+/\d{7}(?:v\d+)?)", raw, re.IGNORECASE)
    if not match:
        return None
    return re.sub(r"v\d+$", "", match.group(1), flags=re.IGNORECASE)


async def _search_arxiv(
    client: httpx.AsyncClient, query: str, limit: int
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    t0 = time.perf_counter()
    url = "https://export.arxiv.org/api/query"
    params = {
        "search_query": f"all:{query}",
        "start": 0,
        "max_results": limit,
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    resp = await client.get(url, params=params)
    resp.raise_for_status()

    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(resp.text)
    papers: list[RawCandidatePaper] = []
    for entry in root.findall("atom:entry", ns):
        title = _clean_text(entry.findtext("atom:title", default="", namespaces=ns))
        if not title:
            continue
        id_url = _clean_text(entry.findtext("atom:id", default="", namespaces=ns))
        arxiv_id = _extract_arxiv_id(id_url)
        published = entry.findtext("atom:published", default="", namespaces=ns)
        year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
        authors = [
            _clean_text(a.findtext("atom:name", default="", namespaces=ns))
            for a in entry.findall("atom:author", ns)
        ]
        authors = [a for a in authors if a]
        abstract = _clean_text(entry.findtext("atom:summary", default="", namespaces=ns))
        doi = _normalize_doi(entry.findtext("arxiv:doi", default="", namespaces=ns))
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else None
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=authors,
                year=year,
                venue="arXiv",
                doi=doi,
                arxiv_id=arxiv_id,
                url=id_url or (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else None),
                pdf_url=pdf_url,
                abstract=abstract,
                source=LiteratureSource.ARXIV,
                authoritative=True,
            )
        )

    ms = int((time.perf_counter() - t0) * 1000)
    return papers, SourceSearchReport(
        source=LiteratureSource.ARXIV.value, status="ok", count=len(papers), latency_ms=ms
    )


async def _search_openalex(
    client: httpx.AsyncClient,
    query: str,
    limit: int,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    t0 = time.perf_counter()
    params: dict[str, Any] = {
        "search": query,
        "per-page": limit,
    }
    filters: list[str] = []
    if year_from:
        filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to:
        filters.append(f"to_publication_date:{year_to}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    email = get_setting("UNPAYWALL_EMAIL")
    if email:
        params["mailto"] = email

    resp = await client.get("https://api.openalex.org/works", params=params)
    resp.raise_for_status()
    data = resp.json()

    papers: list[RawCandidatePaper] = []
    for item in data.get("results", []):
        title = _clean_text(item.get("display_name") or item.get("title"))
        if not title:
            continue
        authors = [
            _clean_text(a.get("author", {}).get("display_name"))
            for a in item.get("authorships", [])
        ]
        authors = [a for a in authors if a]
        primary_loc = item.get("primary_location") or {}
        source_obj = primary_loc.get("source") or {}
        venue = _clean_text(source_obj.get("display_name"))
        doi = _normalize_doi(item.get("doi"))
        oa = item.get("open_access") or {}
        pdf_url = primary_loc.get("pdf_url") or oa.get("oa_url")
        if pdf_url and "arxiv.org/abs/" in pdf_url:
            aid = _extract_arxiv_id(pdf_url)
            pdf_url = f"https://arxiv.org/pdf/{aid}.pdf" if aid else pdf_url
        ids = item.get("ids") or {}
        pmid_raw = ids.get("pmid")
        pmid = re.sub(r"\D+", "", pmid_raw) if pmid_raw else None
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=authors,
                year=item.get("publication_year"),
                venue=venue,
                doi=doi,
                pmid=pmid or None,
                url=primary_loc.get("landing_page_url") or item.get("doi") or item.get("id"),
                pdf_url=pdf_url,
                abstract=_reconstruct_openalex_abstract(item.get("abstract_inverted_index")),
                citation_count=item.get("cited_by_count"),
                source=LiteratureSource.OPENALEX,
                authoritative=True,
            )
        )

    ms = int((time.perf_counter() - t0) * 1000)
    return papers, SourceSearchReport(
        source=LiteratureSource.OPENALEX.value, status="ok", count=len(papers), latency_ms=ms
    )


_S2_RATE_LOCK = asyncio.Lock()
_S2_LAST_REQUEST_AT = 0.0
_S2_MIN_INTERVAL_SEC = 1.1  # Enforce <= 1 RPS cumulative across all S2 endpoints


async def semantic_scholar_get(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any],
    api_key: str = "",
    max_retries: int = 2,
) -> httpx.Response:
    """Rate-limited Semantic Scholar GET (<= 1 RPS cumulative + exponential backoff on 429)."""
    global _S2_LAST_REQUEST_AT
    headers: dict[str, str] = {}
    if api_key:
        headers["x-api-key"] = api_key

    resp: httpx.Response | None = None
    for attempt in range(max_retries + 1):
        async with _S2_RATE_LOCK:
            now = time.monotonic()
            wait_sec = _S2_MIN_INTERVAL_SEC - (now - _S2_LAST_REQUEST_AT)
            if wait_sec > 0:
                await asyncio.sleep(wait_sec)
            resp = await client.get(url, params=params, headers=headers)
            _S2_LAST_REQUEST_AT = time.monotonic()
        if resp.status_code != 429 or attempt == max_retries:
            return resp
        retry_after = resp.headers.get("Retry-After")
        backoff = (
            float(retry_after)
            if retry_after and retry_after.isdigit()
            else (1.5 * (2**attempt))
        )
        await asyncio.sleep(min(backoff, 6.0))
    assert resp is not None
    return resp


async def _search_semantic_scholar(
    client: httpx.AsyncClient,
    query: str,
    limit: int,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    t0 = time.perf_counter()
    url = "https://api.semanticscholar.org/graph/v1/paper/search"
    params: dict[str, Any] = {
        "query": query,
        "limit": limit,
        "fields": "title,authors,year,venue,abstract,citationCount,externalIds,openAccessPdf,url",
    }
    if year_from or year_to:
        params["year"] = f"{year_from or ''}-{year_to or ''}"

    api_key = get_setting("SEMANTIC_SCHOLAR_API_KEY")
    resp = await semantic_scholar_get(client, url, params=params, api_key=api_key)
    ms = int((time.perf_counter() - t0) * 1000)
    if resp.status_code == 429:
        return [], SourceSearchReport(
            source=LiteratureSource.SEMANTIC_SCHOLAR.value,
            status="skipped",
            count=0,
            latency_ms=ms,
            note="Rate-limited (HTTP 429). Add SEMANTIC_SCHOLAR_API_KEY in Settings for dedicated quota.",
        )
    resp.raise_for_status()
    data = resp.json()

    papers: list[RawCandidatePaper] = []
    for item in data.get("data", []):
        title = _clean_text(item.get("title"))
        if not title:
            continue
        ext = item.get("externalIds") or {}
        oa_pdf = item.get("openAccessPdf") or {}
        arxiv_id = _extract_arxiv_id(ext.get("ArXiv"))
        pdf_url = oa_pdf.get("url") or (
            f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else None
        )
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=[
                    _clean_text(a.get("name")) for a in item.get("authors", []) if a.get("name")
                ],
                year=item.get("year"),
                venue=_clean_text(item.get("venue")),
                doi=_normalize_doi(ext.get("DOI")),
                arxiv_id=arxiv_id,
                pmid=str(ext["PubMed"]) if ext.get("PubMed") else None,
                url=item.get("url"),
                pdf_url=pdf_url,
                abstract=_clean_text(item.get("abstract")),
                citation_count=item.get("citationCount"),
                source=LiteratureSource.SEMANTIC_SCHOLAR,
                authoritative=True,
            )
        )

    return papers, SourceSearchReport(
        source=LiteratureSource.SEMANTIC_SCHOLAR.value,
        status="ok",
        count=len(papers),
        latency_ms=ms,
    )


async def _search_pubmed(
    client: httpx.AsyncClient,
    query: str,
    limit: int,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    t0 = time.perf_counter()
    api_key = get_setting("NCBI_API_KEY")
    term = query
    if year_from or year_to:
        lo = year_from or 1950
        hi = year_to or 2035
        term = f"({query}) AND ({lo}:{hi}[dp])"

    esearch_params: dict[str, Any] = {
        "db": "pubmed",
        "term": term,
        "retmax": limit,
        "retmode": "json",
        "sort": "relevance",
    }
    if api_key:
        esearch_params["api_key"] = api_key

    s_resp = await client.get(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        params=esearch_params,
    )
    s_resp.raise_for_status()
    id_list: list[str] = s_resp.json().get("esearchresult", {}).get("idlist", [])
    if not id_list:
        ms = int((time.perf_counter() - t0) * 1000)
        return [], SourceSearchReport(
            source=LiteratureSource.PUBMED.value, status="ok", count=0, latency_ms=ms
        )

    efetch_params: dict[str, Any] = {
        "db": "pubmed",
        "id": ",".join(id_list),
        "retmode": "xml",
    }
    if api_key:
        efetch_params["api_key"] = api_key

    f_resp = await client.get(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
        params=efetch_params,
    )
    f_resp.raise_for_status()
    root = ET.fromstring(f_resp.text)

    papers: list[RawCandidatePaper] = []
    for article in root.findall(".//PubmedArticle"):
        pmid = _clean_text(article.findtext(".//MedlineCitation/PMID"))
        title_el = article.find(".//ArticleTitle")
        title = _clean_text("".join(title_el.itertext())) if title_el is not None else ""
        if not title:
            continue
        abstract_parts = [
            _clean_text("".join(ab.itertext()))
            for ab in article.findall(".//Abstract/AbstractText")
        ]
        abstract = " ".join(p for p in abstract_parts if p)

        authors: list[str] = []
        for auth in article.findall(".//AuthorList/Author"):
            fore = _clean_text(auth.findtext("ForeName"))
            last = _clean_text(auth.findtext("LastName"))
            collective = _clean_text(auth.findtext("CollectiveName"))
            if last:
                authors.append(f"{fore} {last}".strip())
            elif collective:
                authors.append(collective)

        year_str = (
            article.findtext(".//Journal/JournalIssue/PubDate/Year")
            or article.findtext(".//Journal/JournalIssue/PubDate/MedlineDate")
            or ""
        )
        year_match = re.search(r"(19|20)\d{2}", year_str)
        year = int(year_match.group(0)) if year_match else None
        venue = _clean_text(article.findtext(".//Journal/Title"))

        doi: str | None = None
        pmcid: str | None = None
        for aid in article.findall(".//PubmedData/ArticleIdList/ArticleId"):
            id_type = (aid.attrib.get("IdType") or "").lower()
            if id_type == "doi":
                doi = _normalize_doi(aid.text)
            elif id_type == "pmc" and aid.text:
                pmcid = aid.text.strip()

        pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/" if pmcid else None
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=authors,
                year=year,
                venue=venue or "PubMed",
                doi=doi,
                pmid=pmid or None,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None,
                pdf_url=pdf_url,
                abstract=abstract,
                source=LiteratureSource.PUBMED,
                authoritative=True,
            )
        )

    ms = int((time.perf_counter() - t0) * 1000)
    return papers, SourceSearchReport(
        source=LiteratureSource.PUBMED.value, status="ok", count=len(papers), latency_ms=ms
    )


async def _search_crossref_member(
    client: httpx.AsyncClient,
    member_id: int,
    source: LiteratureSource,
    query: str,
    limit: int,
    year_from: int | None = None,
    year_to: int | None = None,
    note: str = "",
    status: str = "ok",
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    t0 = time.perf_counter()
    url = f"https://api.crossref.org/members/{member_id}/works"
    params: dict[str, Any] = {
        "query.bibliographic": query,
        "rows": limit,
        "select": "DOI,title,author,issued,container-title,abstract,is-referenced-by-count,URL,link",
    }
    filters: list[str] = []
    if year_from:
        filters.append(f"from-pub-date:{year_from}")
    if year_to:
        filters.append(f"until-pub-date:{year_to}")
    if filters:
        params["filter"] = ",".join(filters)
    email = get_setting("UNPAYWALL_EMAIL")
    if email:
        params["mailto"] = email

    resp = await client.get(url, params=params)
    resp.raise_for_status()
    items = resp.json().get("message", {}).get("items", [])

    papers: list[RawCandidatePaper] = []
    for item in items:
        titles = item.get("title") or []
        title = _clean_text(titles[0]) if titles else ""
        if not title:
            continue
        authors: list[str] = []
        for a in item.get("author", []):
            full = f"{a.get('given', '')} {a.get('family', '')}".strip() or a.get("name", "")
            if full:
                authors.append(_clean_text(full))
        date_parts = (item.get("issued") or {}).get("date-parts", [[]])
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        containers = item.get("container-title") or []
        venue = (
            _clean_text(containers[0]) if containers else ("ACM" if member_id == 320 else "IEEE")
        )
        pdf_url: str | None = None
        for link in item.get("link", []):
            if "pdf" in (link.get("content-type") or "").lower():
                pdf_url = link.get("URL")
                break
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=authors,
                year=int(year) if isinstance(year, int) else None,
                venue=venue,
                doi=_normalize_doi(item.get("DOI")),
                url=item.get("URL"),
                pdf_url=pdf_url,
                abstract=_clean_text(item.get("abstract")),
                citation_count=item.get("is-referenced-by-count"),
                source=source,
                authoritative=True,
            )
        )

    ms = int((time.perf_counter() - t0) * 1000)
    return papers, SourceSearchReport(
        source=source.value,
        status=status,  # type: ignore[arg-type]
        count=len(papers),
        latency_ms=ms,
        note=note,
    )


async def _search_ieee(
    client: httpx.AsyncClient,
    query: str,
    limit: int,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    api_key = get_setting("IEEE_XPLORE_API_KEY")
    if not api_key:
        # Clean sanctioned fallback via CrossRef IEEE publisher registry (member 263)
        return await _search_crossref_member(
            client=client,
            member_id=263,
            source=LiteratureSource.IEEE,
            query=query,
            limit=limit,
            year_from=year_from,
            year_to=year_to,
            status="fallback",
            note="Via CrossRef IEEE registry (member:263). Add IEEE_XPLORE_API_KEY for direct Xplore API.",
        )

    t0 = time.perf_counter()
    params: dict[str, Any] = {
        "apikey": api_key,
        "querytext": query,
        "max_records": limit,
        "sort_field": "article_number",
    }
    if year_from:
        params["start_year"] = year_from
    if year_to:
        params["end_year"] = year_to

    resp = await client.get("https://ieeexploreapi.ieee.org/api/v1/search/articles", params=params)
    resp.raise_for_status()
    articles = resp.json().get("articles", [])

    papers: list[RawCandidatePaper] = []
    for item in articles:
        title = _clean_text(item.get("title"))
        if not title:
            continue
        author_list = (item.get("authors") or {}).get("authors", [])
        authors = [_clean_text(a.get("full_name")) for a in author_list if a.get("full_name")]
        pub_year = item.get("publication_year")
        year = int(pub_year) if pub_year and str(pub_year).isdigit() else None
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=authors,
                year=year,
                venue=_clean_text(item.get("publication_title")) or "IEEE",
                doi=_normalize_doi(item.get("doi")),
                url=item.get("html_url"),
                pdf_url=item.get("pdf_url"),
                abstract=_clean_text(item.get("abstract")),
                citation_count=item.get("citing_paper_count"),
                source=LiteratureSource.IEEE,
                authoritative=True,
            )
        )

    ms = int((time.perf_counter() - t0) * 1000)
    return papers, SourceSearchReport(
        source=LiteratureSource.IEEE.value,
        status="ok",
        count=len(papers),
        latency_ms=ms,
        note="Direct IEEE Xplore API",
    )


async def _search_dblp(
    client: httpx.AsyncClient, query: str, limit: int
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    t0 = time.perf_counter()
    resp = await client.get(
        "https://dblp.org/search/publ/api",
        params={"q": query, "h": limit, "format": "json"},
    )
    ms = int((time.perf_counter() - t0) * 1000)
    if resp.status_code in (429, 500, 502, 503) or not resp.text.strip():
        return [], SourceSearchReport(
            source=LiteratureSource.DBLP.value,
            status="skipped",
            count=0,
            latency_ms=ms,
            note=f"DBLP temporarily unavailable/rate-limited (HTTP {resp.status_code}).",
        )
    resp.raise_for_status()
    content_type = (resp.headers.get("content-type") or "").lower()
    if "json" not in content_type and not resp.text.lstrip().startswith("{"):
        return [], SourceSearchReport(
            source=LiteratureSource.DBLP.value,
            status="skipped",
            count=0,
            latency_ms=ms,
            note="DBLP returned non-JSON response (temporarily throttled).",
        )
    hits = resp.json().get("result", {}).get("hits", {}).get("hit", [])

    papers: list[RawCandidatePaper] = []
    for hit in hits:
        info = hit.get("info") or {}
        title = _clean_text(info.get("title")).rstrip(".")
        if not title:
            continue
        raw_authors = (info.get("authors") or {}).get("author", [])
        if isinstance(raw_authors, dict):
            raw_authors = [raw_authors]
        authors: list[str] = []
        for a in raw_authors:
            name = a.get("text") if isinstance(a, dict) else str(a)
            if name:
                authors.append(_clean_text(name))
        year_raw = info.get("year")
        year = int(year_raw) if year_raw and str(year_raw).isdigit() else None
        ee = info.get("ee")
        if isinstance(ee, list):
            ee = ee[0] if ee else None
        doi = _normalize_doi(info.get("doi"))
        if not doi and isinstance(ee, str) and "doi.org/" in ee:
            doi = _normalize_doi(ee)
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=authors,
                year=year,
                venue=_clean_text(info.get("venue")) or "DBLP",
                doi=doi,
                url=ee or info.get("url"),
                source=LiteratureSource.DBLP,
                authoritative=True,
            )
        )

    return papers, SourceSearchReport(
        source=LiteratureSource.DBLP.value, status="ok", count=len(papers), latency_ms=ms
    )


async def _search_google_scholar(
    client: httpx.AsyncClient,
    query: str,
    limit: int,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
    api_key = get_setting("KEIROLABS_API_KEY")
    if not api_key:
        return [], SourceSearchReport(
            source=LiteratureSource.GOOGLE_SCHOLAR.value,
            status="skipped",
            count=0,
            latency_ms=0,
            note="Add KEIROLABS_API_KEY in Settings for KeiroLabs Google/Scholar search (or import .bib).",
        )

    t0 = time.perf_counter()
    q_parts = [query.strip()]
    if "site:" not in query.lower():
        q_parts.append("(paper OR preprint OR pdf)")
    if year_from:
        q_parts.append(f"after:{year_from - 1}-12-31")
    if year_to:
        q_parts.append(f"before:{year_to + 1}-01-01")
    effective_query = " ".join(q_parts)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    max_results = min(max(limit, 1), 20)
    endpoint_label = "Via KeiroLabs Google Search"
    resp = await client.post(
        "https://api.keirolabs.cloud/api/v2/search/google",
        headers=headers,
        json={"query": effective_query, "maxResults": max_results, "lang": "en"},
    )
    if resp.status_code in (403, 404):
        endpoint_label = "Via KeiroLabs Lite Search"
        resp = await client.post(
            "https://api.keirolabs.cloud/api/v2/search/lite",
            headers=headers,
            json={"query": effective_query, "maxResults": min(max_results, 10)},
        )
    resp.raise_for_status()
    payload = resp.json()
    results = payload.get("results") or payload.get("organic") or payload.get("data") or []

    papers: list[RawCandidatePaper] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"))
        if not title:
            continue
        link = (item.get("url") or item.get("link") or "").strip() or None
        snippet = _clean_text(
            item.get("snippet") or item.get("description") or str(item.get("content") or "")[:600]
        )
        date_text = str(item.get("date") or item.get("publishedDate") or "")
        year_match = re.search(r"\b(19|20)\d{2}\b", f"{date_text} {snippet} {title}")
        year = int(year_match.group(0)) if year_match else None

        doi_match = re.search(
            r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+",
            f"{link or ''} {snippet}",
        )
        doi = _normalize_doi(doi_match.group(0).rstrip(".,;)")) if doi_match else None

        arxiv_id = _extract_arxiv_id(link) if link and "arxiv.org" in link.lower() else None
        pdf_url: str | None = None
        if arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        elif link and (link.lower().endswith(".pdf") or "/pdf/" in link.lower()):
            pdf_url = link

        host = urlparse(link).netloc.replace("www.", "") if link else ""
        papers.append(
            RawCandidatePaper(
                title=title,
                authors=[],
                year=year,
                venue=host or "Web / Scholar",
                doi=doi,
                arxiv_id=arxiv_id,
                url=link,
                pdf_url=pdf_url,
                abstract=snippet,
                citation_count=None,
                source=LiteratureSource.GOOGLE_SCHOLAR,
                # Web/Scholar snippets pass through 2-stage metadata verifier (CrossRef/OpenAlex)
                authoritative=False,
            )
        )

    ms = int((time.perf_counter() - t0) * 1000)
    return papers, SourceSearchReport(
        source=LiteratureSource.GOOGLE_SCHOLAR.value,
        status="ok",
        count=len(papers),
        latency_ms=ms,
        note=endpoint_label,
    )


async def run_multi_source_search(
    query: str,
    sources: list[LiteratureSource],
    max_per_source: int = 6,
    year_from: int | None = None,
    year_to: int | None = None,
) -> tuple[list[RawCandidatePaper], list[SourceSearchReport]]:
    """Run all selected bibliographic connectors concurrently with fault isolation."""

    async with httpx.AsyncClient(
        timeout=DEFAULT_TIMEOUT,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as client:

        async def _dispatch(
            src: LiteratureSource,
        ) -> tuple[list[RawCandidatePaper], SourceSearchReport]:
            try:
                if src == LiteratureSource.ARXIV:
                    return await _search_arxiv(client, query, max_per_source)
                if src == LiteratureSource.OPENALEX:
                    return await _search_openalex(client, query, max_per_source, year_from, year_to)
                if src == LiteratureSource.SEMANTIC_SCHOLAR:
                    return await _search_semantic_scholar(
                        client, query, max_per_source, year_from, year_to
                    )
                if src == LiteratureSource.PUBMED:
                    return await _search_pubmed(client, query, max_per_source, year_from, year_to)
                if src == LiteratureSource.ACM_DL:
                    return await _search_crossref_member(
                        client=client,
                        member_id=320,
                        source=LiteratureSource.ACM_DL,
                        query=query,
                        limit=max_per_source,
                        year_from=year_from,
                        year_to=year_to,
                        note="Via CrossRef ACM Digital Library registry (member:320)",
                    )
                if src == LiteratureSource.IEEE:
                    return await _search_ieee(client, query, max_per_source, year_from, year_to)
                if src == LiteratureSource.DBLP:
                    return await _search_dblp(client, query, max_per_source)
                if src == LiteratureSource.GOOGLE_SCHOLAR:
                    return await _search_google_scholar(
                        client, query, max_per_source, year_from, year_to
                    )
                return [], SourceSearchReport(
                    source=src.value, status="skipped", note="Unsupported connector"
                )
            except Exception as exc:  # noqa: BLE001 — isolate per-source network failure
                logger.warning("Connector %s failed: %s", src.value, exc)
                return [], SourceSearchReport(
                    source=src.value,
                    status="error",
                    count=0,
                    note=f"{type(exc).__name__}: {str(exc)[:140]}",
                )

        results = await asyncio.gather(*(_dispatch(s) for s in sources))

    all_candidates: list[RawCandidatePaper] = []
    reports: list[SourceSearchReport] = []
    for papers, report in results:
        all_candidates.extend(papers)
        reports.append(report)
    return all_candidates, reports
