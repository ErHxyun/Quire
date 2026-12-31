from __future__ import annotations

import json
import logging
import math
import re
from datetime import UTC, datetime

import httpx

from app.core.config import get_setting
from app.schemas.literature import PaperRecord

logger = logging.getLogger(__name__)

STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "using",
        "based",
        "towards",
        "via",
        "are",
        "can",
        "our",
        "their",
        "paper",
        "study",
        "research",
    }
)


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{3,}", text.lower())
    return {t for t in tokens if t not in STOPWORDS}


def _heuristic_score_paper(paper: PaperRecord, topic_tokens: set[str]) -> tuple[int, str, str]:
    title_tokens = _tokenize(paper.title)
    abs_tokens = _tokenize(paper.abstract)
    title_hits = topic_tokens & title_tokens
    abs_hits = (topic_tokens & abs_tokens) - title_hits

    denom = max(len(topic_tokens), 1)
    overlap_ratio = (2.0 * len(title_hits) + 1.0 * len(abs_hits)) / (1.5 * denom)
    raw = min(overlap_ratio, 1.0) * 3.0

    # Recency signal
    current_year = datetime.now(UTC).year
    if paper.year and paper.year >= current_year - 3:
        raw += 0.6
    elif paper.year and paper.year >= current_year - 6:
        raw += 0.3

    # Citation impact signal (log scaled)
    if paper.citation_count and paper.citation_count > 0:
        raw += min(math.log10(paper.citation_count + 1) * 0.4, 1.1)

    # Metadata & PDF accessibility bonus
    if paper.verified:
        raw += 0.25
    if paper.pdf_url or paper.pdf_local_path:
        raw += 0.15

    score = max(1, min(5, round(raw)))
    priority = "P0" if score >= 4 else ("P1" if score == 3 else "P2")

    reasons: list[str] = []
    total_hits = len(title_hits) + len(abs_hits)
    reasons.append(f"{total_hits}/{len(topic_tokens)} topic keyword matches")
    if paper.citation_count is not None:
        reasons.append(f"{paper.citation_count} citations")
    if paper.year:
        reasons.append(str(paper.year))
    if paper.pdf_url or paper.pdf_local_path:
        reasons.append("OA PDF available")
    return score, priority, " · ".join(reasons)


async def _llm_triage_openai(
    papers: list[PaperRecord], topic: str, api_key: str, base_url: str, model: str
) -> dict[str, tuple[int, str, str]]:
    endpoint = (
        base_url.rstrip("/") if base_url else "https://api.openai.com/v1"
    ) + "/chat/completions"
    compact = [
        {
            "citekey": p.citekey,
            "title": p.title,
            "year": p.year,
            "venue": p.venue,
            "abstract": p.abstract[:450],
        }
        for p in papers[:40]
    ]
    prompt = (
        f"Research topic: {topic}\n\n"
        "Score each paper's relevance to the research topic from 1 (irrelevant) to 5 (core foundational/must-cite). "
        "Assign priority P0 (score 4-5), P1 (score 3), or P2 (score 1-2), and a concise 1-sentence reason.\n"
        'Return STRICT JSON array: [{"citekey": "...", "score": 4, "priority": "P0", "reason": "..."}].\n\n'
        f"Papers:\n{json.dumps(compact, ensure_ascii=False)}"
    )
    payload: dict[str, object] = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a rigorous academic literature triage assistant. Output JSON only.",
            },
            {"role": "user", "content": prompt},
        ],
    }
    if not model.lower().startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")):
        payload["temperature"] = 0.1
    async with httpx.AsyncClient(timeout=35.0) as client:
        resp = await client.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
    return _parse_llm_triage_json(content)


async def _llm_triage_gemini(
    papers: list[PaperRecord], topic: str, api_key: str, base_url: str, model: str
) -> dict[str, tuple[int, str, str]]:
    root = base_url.rstrip("/") if base_url else "https://generativelanguage.googleapis.com/v1beta"
    endpoint = f"{root}/models/{model}:generateContent"
    compact = [
        {
            "citekey": p.citekey,
            "title": p.title,
            "year": p.year,
            "venue": p.venue,
            "abstract": p.abstract[:450],
        }
        for p in papers[:40]
    ]
    prompt = (
        f"Research topic: {topic}\n\n"
        "Score each paper's relevance from 1 to 5, assign priority P0 (4-5), P1 (3), or P2 (1-2), and a concise 1-sentence reason.\n"
        'Output ONLY a JSON array: [{"citekey": "...", "score": 4, "priority": "P0", "reason": "..."}].\n\n'
        f"Papers:\n{json.dumps(compact, ensure_ascii=False)}"
    )
    async with httpx.AsyncClient(timeout=35.0) as client:
        resp = await client.post(
            endpoint,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
        )
        resp.raise_for_status()
        parts = resp.json()["candidates"][0]["content"]["parts"]
        content = "".join(p.get("text", "") for p in parts)
    return _parse_llm_triage_json(content)


def _parse_llm_triage_json(raw: str) -> dict[str, tuple[int, str, str]]:
    cleaned = raw.strip()
    match = re.search(r"\[[\s\S]*\]", cleaned)
    if not match:
        return {}
    items = json.loads(match.group(0))
    parsed: dict[str, tuple[int, str, str]] = {}
    for item in items:
        key = str(item.get("citekey", "")).strip()
        if not key:
            continue
        score = max(1, min(5, int(item.get("score", 3))))
        prio = item.get("priority")
        if prio not in ("P0", "P1", "P2"):
            prio = "P0" if score >= 4 else ("P1" if score == 3 else "P2")
        reason = str(item.get("reason", "")).strip()[:240]
        parsed[key] = (score, prio, reason)
    return parsed


async def run_triage_scoring(
    papers: list[PaperRecord],
    topic: str,
    use_llm: bool = True,
) -> tuple[list[PaperRecord], str]:
    """Score papers via configured LLM (when API key exists) with instant deterministic fallback."""
    topic_tokens = _tokenize(topic)
    llm_scores: dict[str, tuple[int, str, str]] = {}
    engine = "deterministic-heuristic"

    if use_llm and papers:
        gemini_key = get_setting("GEMINI_API_KEY")
        openai_key = get_setting("OPENAI_API_KEY")
        try:
            if gemini_key:
                model = get_setting("WRITER_MODEL") or "gemini-4-neon"
                if model.lower() == "gemini-neon":
                    model = "gemini-4-neon"
                llm_scores = await _llm_triage_gemini(
                    papers, topic, gemini_key, get_setting("GEMINI_BASE_URL"), model
                )
                if llm_scores:
                    engine = f"llm:gemini:{model}"
            elif openai_key:
                model = get_setting("REVIEWER_GPT_MODEL") or "gpt-6.3-astra"
                llm_scores = await _llm_triage_openai(
                    papers, topic, openai_key, get_setting("OPENAI_BASE_URL"), model
                )
                if llm_scores:
                    engine = f"llm:openai:{model}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM triage fallback to heuristic: %s", exc)
            engine = "deterministic-heuristic (LLM fallback)"

    updated: list[PaperRecord] = []
    for paper in papers:
        copy = paper.model_copy(deep=True)
        if copy.citekey in llm_scores:
            score, prio, reason = llm_scores[copy.citekey]
        else:
            score, prio, reason = _heuristic_score_paper(copy, topic_tokens)
        copy.triage_score = score
        copy.priority = prio  # type: ignore[assignment]
        copy.triage_reason = reason
        updated.append(copy)

    updated.sort(
        key=lambda p: (
            -(p.triage_score or 0),
            -(p.citation_count or 0),
            -(p.year or 0),
        )
    )
    return updated, engine
