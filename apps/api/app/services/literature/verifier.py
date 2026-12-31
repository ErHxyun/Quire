from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from datetime import UTC, datetime

import httpx

from app.core.config import get_setting
from app.schemas.literature import (
    LiteratureSource,
    PaperRecord,
    PaperStatus,
    RawCandidatePaper,
)
from app.services.literature.connectors import USER_AGENT

logger = logging.getLogger(__name__)

TITLE_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "on",
        "in",
        "for",
        "to",
        "and",
        "or",
        "with",
        "via",
        "using",
        "towards",
        "toward",
        "from",
        "by",
        "at",
        "as",
        "into",
        "over",
        "under",
        "beyond",
    }
)


def normalize_title(title: str) -> str:
    ascii_str = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_str.lower()).strip()


def levenshtein_similarity(a: str, b: str) -> float:
    """Exact normalized Levenshtein similarity in [0.0, 1.0]."""
    na = normalize_title(a)
    nb = normalize_title(b)
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0

    # Ensure nb is shorter for O(min(len(a), len(b))) memory
    if len(na) < len(nb):
        na, nb = nb, na

    previous = list(range(len(nb) + 1))
    for i, ch_a in enumerate(na, start=1):
        current = [i]
        for j, ch_b in enumerate(nb, start=1):
            cost = 0 if ch_a == ch_b else 1
            current.append(min(current[j - 1] + 1, previous[j] + 1, previous[j - 1] + cost))
        previous = current

    distance = previous[-1]
    return round(1.0 - (distance / max(len(na), len(nb))), 4)


def _ascii_token(raw: str) -> str:
    folded = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", folded.lower())


def generate_citekey(
    authors: list[str],
    year: int | None,
    title: str,
    existing_keys: set[str],
) -> str:
    surname = "anon"
    if authors:
        first = authors[0].strip()
        if "," in first:
            surname = _ascii_token(first.split(",", 1)[0]) or "anon"
        else:
            parts = first.split()
            surname = _ascii_token(parts[-1]) if parts else "anon"

    year_part = str(year) if year else "nd"
    words = [w for w in normalize_title(title).split() if w and w not in TITLE_STOPWORDS]
    keyword = words[0][:14] if words else "paper"

    base = f"{surname[:16]}{year_part}{keyword}"
    if base not in existing_keys:
        return base

    for idx in range(26):
        candidate = f"{base}{chr(ord('a') + idx)}"
        if candidate not in existing_keys:
            return candidate
    suffix = 2
    while f"{base}{suffix}" in existing_keys:
        suffix += 1
    return f"{base}{suffix}"


def _escape_bibtex(value: str) -> str:
    return value.replace("\\", "").replace("{", "(").replace("}", ")").strip()


def format_bibtex(paper: PaperRecord) -> str:
    venue_lower = (paper.venue or "").lower()
    if paper.arxiv_id and (not paper.venue or venue_lower == "arxiv"):
        entry_type = "misc"
    elif any(
        k in venue_lower
        for k in (
            "proceedings",
            "conference",
            "symposium",
            "workshop",
            "chi",
            "cvpr",
            "neurips",
            "icml",
            "iclr",
            "kdd",
            "sigmod",
            "icse",
            "ccs",
        )
    ):
        entry_type = "inproceedings"
    else:
        entry_type = "article"

    lines = [f"@{entry_type}{{{paper.citekey},"]
    lines.append(f"  title = {{{{{_escape_bibtex(paper.title)}}}}},")
    if paper.authors:
        author_str = " and ".join(_escape_bibtex(a) for a in paper.authors)
        lines.append(f"  author = {{{author_str}}},")
    if paper.year:
        lines.append(f"  year = {{{paper.year}}},")
    if paper.venue:
        field_name = "booktitle" if entry_type == "inproceedings" else "journal"
        lines.append(f"  {field_name} = {{{_escape_bibtex(paper.venue)}}},")
    if paper.doi:
        lines.append(f"  doi = {{{paper.doi}}},")
    if paper.arxiv_id:
        lines.append(f"  eprint = {{{paper.arxiv_id}}},")
        lines.append("  archivePrefix = {arXiv},")
    if paper.url:
        lines.append(f"  url = {{{paper.url}}},")
    lines.append("}")
    return "\n".join(lines)


def parse_bibtex_entries(content: str) -> list[RawCandidatePaper]:
    """Brace-depth-aware BibTeX parser for importing .bib files from Scholar/Zotero/ACM/IEEE."""
    entries: list[RawCandidatePaper] = []
    idx = 0
    n = len(content)

    while idx < n:
        at_pos = content.find("@", idx)
        if at_pos == -1:
            break
        brace_open = content.find("{", at_pos)
        if brace_open == -1:
            break
        entry_type = content[at_pos + 1 : brace_open].strip().lower()
        if entry_type in ("comment", "preamble", "string"):
            idx = brace_open + 1
            continue

        # Find matching closing brace
        depth = 0
        pos = brace_open
        while pos < n:
            if content[pos] == "{":
                depth += 1
            elif content[pos] == "}":
                depth -= 1
                if depth == 0:
                    break
            pos += 1
        if depth != 0:
            break

        body = content[brace_open + 1 : pos]
        idx = pos + 1

        comma_pos = body.find(",")
        if comma_pos == -1:
            continue
        fields_str = body[comma_pos + 1 :]
        fields = _parse_bibtex_fields(fields_str)

        title = fields.get("title", "").strip()
        if not title:
            continue
        authors_raw = fields.get("author", "")
        authors = [
            a.strip() for a in re.split(r"\s+and\s+", authors_raw, flags=re.IGNORECASE) if a.strip()
        ]
        year_raw = fields.get("year", "")
        year_match = re.search(r"(19|20)\d{2}", year_raw)
        year = int(year_match.group(0)) if year_match else None
        venue = fields.get("booktitle") or fields.get("journal") or ""
        doi = fields.get("doi")
        if doi:
            doi = re.sub(
                r"^https?://(dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE
            ).lower()
        eprint = fields.get("eprint") or None
        url = fields.get("url") or (f"https://doi.org/{doi}" if doi else None)
        pdf_url = f"https://arxiv.org/pdf/{eprint}.pdf" if eprint else None

        entries.append(
            RawCandidatePaper(
                title=re.sub(r"\s+", " ", title),
                authors=authors,
                year=year,
                venue=re.sub(r"\s+", " ", venue),
                doi=doi or None,
                arxiv_id=eprint,
                url=url,
                pdf_url=pdf_url,
                abstract=re.sub(r"\s+", " ", fields.get("abstract", "")),
                source=LiteratureSource.MANUAL_IMPORT,
                authoritative=bool(doi or eprint),
            )
        )
    return entries


def _parse_bibtex_fields(fields_str: str) -> dict[str, str]:
    result: dict[str, str] = {}
    i = 0
    n = len(fields_str)
    while i < n:
        while i < n and fields_str[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        eq = fields_str.find("=", i)
        if eq == -1:
            break
        key = fields_str[i:eq].strip().lower()
        i = eq + 1
        while i < n and fields_str[i] in " \t\r\n":
            i += 1
        if i >= n:
            break

        if fields_str[i] == "{":
            depth = 0
            start = i + 1
            while i < n:
                if fields_str[i] == "{":
                    depth += 1
                elif fields_str[i] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                i += 1
            val = fields_str[start:i]
            i += 1
        elif fields_str[i] == '"':
            start = i + 1
            i += 1
            while i < n and fields_str[i] != '"':
                if fields_str[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                i += 1
            val = fields_str[start:i]
            i += 1
        else:
            start = i
            while i < n and fields_str[i] not in ",\r\n}":
                i += 1
            val = fields_str[start:i].strip()

        # Strip decorative outer braces used in BibTeX title casing
        result[key] = val.replace("{", "").replace("}", "").strip()
    return result


async def _crossref_verify_candidate(
    client: httpx.AsyncClient,
    cand: RawCandidatePaper,
    min_similarity: float,
) -> tuple[bool, float, str]:
    """Stage-2 CrossRef title verification for non-authoritative records (e.g. Scholar/BibTeX)."""
    params = {
        "query.title": cand.title,
        "rows": 1,
        "select": "DOI,title,issued,container-title,is-referenced-by-count",
    }
    email = get_setting("UNPAYWALL_EMAIL")
    if email:
        params["mailto"] = email
    try:
        resp = await client.get("https://api.crossref.org/works", params=params)
        resp.raise_for_status()
        items = resp.json().get("message", {}).get("items", [])
        if not items:
            return False, 0.0, "No CrossRef metadata match found"
        top = items[0]
        matched_titles = top.get("title") or []
        matched_title = matched_titles[0] if matched_titles else ""
        sim = levenshtein_similarity(cand.title, matched_title)
        if sim >= min_similarity:
            if not cand.doi and top.get("DOI"):
                cand.doi = str(top["DOI"]).lower()
            if not cand.venue and top.get("container-title"):
                cand.venue = str(top["container-title"][0])
            if cand.citation_count is None and isinstance(top.get("is-referenced-by-count"), int):
                cand.citation_count = top["is-referenced-by-count"]
            return True, sim, f"CrossRef verified (title similarity {sim:.2f})"
        return False, sim, f"CrossRef similarity {sim:.2f} below threshold {min_similarity:.2f}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("CrossRef verification error for '%s': %s", cand.title[:60], exc)
        return False, 0.0, f"CrossRef lookup unavailable ({type(exc).__name__})"


def _matches_existing(existing: PaperRecord, cand: RawCandidatePaper) -> bool:
    if existing.doi and cand.doi and existing.doi.lower() == cand.doi.lower():
        return True
    if existing.arxiv_id and cand.arxiv_id and existing.arxiv_id.lower() == cand.arxiv_id.lower():
        return True
    if existing.pmid and cand.pmid and existing.pmid == cand.pmid:
        return True
    return levenshtein_similarity(existing.title, cand.title) >= 0.88


def _merge_into_record(target: PaperRecord, cand: RawCandidatePaper) -> None:
    if cand.source.value not in target.sources:
        target.sources.append(cand.source.value)
    if not target.doi and cand.doi:
        target.doi = cand.doi
    if not target.arxiv_id and cand.arxiv_id:
        target.arxiv_id = cand.arxiv_id
    if not target.pmid and cand.pmid:
        target.pmid = cand.pmid
    if not target.pdf_url and cand.pdf_url:
        target.pdf_url = cand.pdf_url
    if not target.url and cand.url:
        target.url = cand.url
    if len(cand.abstract) > len(target.abstract):
        target.abstract = cand.abstract
    if len(cand.authors) > len(target.authors):
        target.authors = cand.authors
    if (not target.venue or target.venue in ("arXiv", "DBLP")) and cand.venue:
        target.venue = cand.venue
    if not target.year and cand.year:
        target.year = cand.year
    if cand.citation_count is not None and (
        target.citation_count is None or cand.citation_count > target.citation_count
    ):
        target.citation_count = cand.citation_count
    if cand.authoritative and not target.verified:
        target.verified = True
        target.verification_score = 1.0
        target.verification_note = f"Verified via authoritative registry ({cand.source.value})"
    target.bibtex = format_bibtex(target)


async def deduplicate_and_verify(
    existing_papers: list[PaperRecord],
    candidates: list[RawCandidatePaper],
    year_from: int | None = None,
    year_to: int | None = None,
    verify_citations: bool = True,
    min_title_similarity: float = 0.7,
) -> tuple[list[PaperRecord], int, int, int]:
    """
    PaperOrchestra-inspired Stage 2 gate:
    1. Temporal cutoff filter (year_from / year_to)
    2. Deduplicate across sources & existing manifest
    3. Cross-verify non-authoritative entries via CrossRef Levenshtein >= min_title_similarity
    4. Assign canonical citekeys & BibTeX
    """
    papers = [p.model_copy(deep=True) for p in existing_papers]
    existing_keys = {p.citekey for p in papers}
    added_count = 0
    merged_count = 0
    filtered_count = 0

    # Filter by temporal cutoff first
    in_window: list[RawCandidatePaper] = []
    for cand in candidates:
        if year_from and cand.year and cand.year < year_from:
            filtered_count += 1
            continue
        if year_to and cand.year and cand.year > year_to:
            filtered_count += 1
            continue
        in_window.append(cand)

    # Identify non-authoritative items needing CrossRef verification
    to_verify_indices: list[int] = []
    if verify_citations:
        for i, cand in enumerate(in_window):
            if not cand.authoritative and not (cand.doi or cand.arxiv_id or cand.pmid):
                to_verify_indices.append(i)

    verify_results: dict[int, tuple[bool, float, str]] = {}
    if to_verify_indices:
        async with httpx.AsyncClient(
            timeout=12.0,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        ) as client:
            tasks = [
                _crossref_verify_candidate(client, in_window[idx], min_title_similarity)
                for idx in to_verify_indices
            ]
            outcomes = await asyncio.gather(*tasks)
            for idx, outcome in zip(to_verify_indices, outcomes, strict=True):
                verify_results[idx] = outcome

    now = datetime.now(UTC)
    for i, cand in enumerate(in_window):
        # Check against existing records first
        matched = next((p for p in papers if _matches_existing(p, cand)), None)
        if matched is not None:
            _merge_into_record(matched, cand)
            merged_count += 1
            continue

        if cand.authoritative or cand.doi or cand.arxiv_id or cand.pmid:
            verified = True
            v_score = 1.0
            v_note = f"Registry metadata verified ({cand.source.value})"
        elif i in verify_results:
            verified, v_score, v_note = verify_results[i]
            if verify_citations and not verified:
                filtered_count += 1
                continue
        else:
            verified = False
            v_score = 0.0
            v_note = "Unverified (verification disabled)"

        citekey = generate_citekey(cand.authors, cand.year, cand.title, existing_keys)
        existing_keys.add(citekey)
        record = PaperRecord(
            citekey=citekey,
            title=cand.title,
            authors=cand.authors,
            year=cand.year,
            venue=cand.venue,
            doi=cand.doi,
            arxiv_id=cand.arxiv_id,
            pmid=cand.pmid,
            url=cand.url,
            pdf_url=cand.pdf_url,
            abstract=cand.abstract,
            citation_count=cand.citation_count,
            sources=[cand.source.value],
            verified=verified,
            verification_score=v_score,
            verification_note=v_note,
            status=PaperStatus.CANDIDATE,
            added_at=now,
        )
        record.bibtex = format_bibtex(record)
        papers.append(record)
        added_count += 1

    return papers, added_count, merged_count, filtered_count
