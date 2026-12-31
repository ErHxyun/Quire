from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

import yaml

from app.core.config import get_setting
from app.core.llm_client import LlmConfigurationError, extract_json_object, generate_text
from app.schemas.knowledge import PaperCard
from app.schemas.review import (
    IssueSeverity,
    ReviewDimension,
    ReviewEffort,
    ReviewIssue,
)
from app.schemas.writing import ParagraphItem, TerminologyLock
from app.services.review.scanners import check_protected_tokens

logger = logging.getLogger(__name__)

DIMENSION_MODEL_ENV: dict[ReviewDimension, tuple[str, str]] = {
    ReviewDimension.TERMINOLOGY: ("R1_TERMINOLOGY_MODEL", "openai:gpt-6.3-astra"),
    ReviewDimension.LOGIC: ("R2_LOGIC_MODEL", "anthropic:claude-opus-5-6"),
    ReviewDimension.COHESION: ("R3_COHESION_MODEL", "anthropic:claude-opus-5-6"),
    ReviewDimension.DE_AI: ("R4_DE_AI_MODEL", "openai:gpt-6.3-astra"),
}


def get_configured_review_models() -> dict[str, str]:
    models: dict[str, str] = {}
    for dim, (env_key, fallback) in DIMENSION_MODEL_ENV.items():
        models[dim.value] = get_setting(env_key) or fallback
    models["arbitrator"] = get_setting("ARBITRATOR_MODEL") or "anthropic:claude-opus-5-6"
    return models


def _build_dimension_prompt(
    dimension: ReviewDimension,
    effort: ReviewEffort,
    paragraphs: list[ParagraphItem],
    terminology_lock: TerminologyLock,
    cards: list[PaperCard],
    experiment_notes_md: str,
) -> tuple[str, str]:
    para_blocks = "\n\n".join(
        f"### [{p.id}] (section={p.section_id})\n{p.latex_text.strip()}"
        for p in paragraphs
        if p.latex_text.strip()
    )
    term_yaml = yaml.safe_dump(terminology_lock.model_dump(), sort_keys=False, allow_unicode=True)

    strictness = (
        "Conduct an exhaustive top-tier venue (Nature/ACM/IEEE/NeurIPS) adversarial audit."
        if effort == ReviewEffort.MAX
        else "Focus on high-impact concrete issues with minimal surgical fixes."
    )

    json_contract = (
        "DIAGNOSE-THEN-ACT RULE: Do NOT rewrite whole paragraphs. Return STRICT JSON ONLY:\n"
        '{\n  "issues": [\n    {\n'
        '      "paragraph_id": "exact paragraph id from headers",\n'
        '      "severity": "critical | major | minor",\n'
        '      "original_quote": "exact verbatim substring copied from that paragraph",\n'
        '      "issue": "clear, specific explanation of the defect",\n'
        '      "suggested_fix": "minimal drop-in LaTeX replacement for original_quote (or empty string if author judgment needed)"\n'
        "    }\n  ]\n}"
    )

    if dimension == ReviewDimension.TERMINOLOGY:
        system = (
            "You are Reviewer R1 (Terminology & Cross-Context Alignment Auditor). "
            "Detect cross-section naming drift, inconsistent module/metric names, unexpanded acronyms, "
            "and Abstract/Intro vs. Experiments/Conclusion claim mismatches. Output STRICT JSON only."
        )
        prompt = (
            f"{strictness}\n\n"
            f"## Locked Terminology & Symbol Registry\n```yaml\n{term_yaml}\n```\n\n"
            f"## Drafted Manuscript Paragraphs\n{para_blocks}\n\n"
            f"{json_contract}"
        )
        return system, prompt

    if dimension == ReviewDimension.LOGIC:
        system = (
            "You are Reviewer R2 (Logical Soundness & Claim-Evidence Auditor). "
            "Perform rigorous argument-chain tracing: flag unsupported causal leaps, circular reasoning, "
            "overclaiming beyond provided experiment notes, contradictions between sections, and "
            "misrepresentation of cited papers. Output STRICT JSON only."
        )
        card_digest = json.dumps(
            [
                {
                    "citekey": c.citekey,
                    "title": c.title,
                    "innovations": c.core_innovations[:2],
                    "findings": c.key_findings[:2],
                    "limitations": c.limitations[:2],
                }
                for c in cards[:25]
            ],
            ensure_ascii=False,
        )
        prompt = (
            f"{strictness}\n\n"
            f"## Verified Experiment Notes\n{experiment_notes_md[:3000] or '(None provided)'}\n\n"
            f"## Grounded Literature Cards\n{card_digest}\n\n"
            f"## Drafted Manuscript Paragraphs\n{para_blocks}\n\n"
            f"{json_contract}"
        )
        return system, prompt

    if dimension == ReviewDimension.COHESION:
        system = (
            "You are Reviewer R3 (Discourse Cohesion & Natural Transitions Editor). "
            "Audit sentence-to-sentence Given-New information flow and cross-paragraph bridges. "
            "Flag abrupt topic jumps, choppy bullet-like prose, and repetitive mechanical openers "
            "(Furthermore/Moreover/Additionally). Suggest natural semantic transitions while NEVER "
            "altering citations, LaTeX math, refs, or numbers. Output STRICT JSON only."
        )
        prompt = (
            f"{strictness}\n\n## Drafted Manuscript Paragraphs\n{para_blocks}\n\n{json_contract}"
        )
        return system, prompt

    # ReviewDimension.DE_AI
    system = (
        "You are Reviewer R4 (Academic De-AI-ification & Scholarly Style Editor). "
        "Apply Wikipedia 'Signs of AI Writing' criteria to eliminate hollow AI vocabulary "
        "(delve, tapestry, pivotal, paramount, underscore, testament, landscape, intricate, realm, "
        "foster, nuanced, seamless) AND structural AI tells (rule-of-three padding, em-dash bursts, "
        "vague abstract agents, re-explaining obvious basics). "
        "FIDELITY OVER FLAVOUR RULE: NEVER upgrade 'suggests' to 'proves', NEVER turn correlation "
        "into causation, and NEVER alter citations, LaTeX refs, formulas, locked terms, or numbers. "
        "Output STRICT JSON only."
    )
    prompt = (
        f"{strictness}\n\n"
        f"## Locked Terms (DO NOT ALTER THESE)\n```yaml\n{term_yaml}\n```\n\n"
        f"## Drafted Manuscript Paragraphs\n{para_blocks}\n\n"
        f"{json_contract}"
    )
    return system, prompt


def _parse_reviewer_issues(
    raw_text: str,
    dimension: ReviewDimension,
    reviewer_label: str,
    para_map: dict[str, ParagraphItem],
) -> list[ReviewIssue]:
    data = extract_json_object(raw_text)
    raw_issues: list[Any] = data.get("issues") or []
    parsed: list[ReviewIssue] = []

    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("paragraph_id") or "").strip()
        para = para_map.get(pid)
        if para is None:
            continue
        orig = str(item.get("original_quote") or "").strip()
        desc = str(item.get("issue") or "").strip()
        fix = str(item.get("suggested_fix") or "").strip()
        if not orig or not desc:
            continue
        sev_raw = str(item.get("severity") or "minor").lower().strip()
        severity = (
            IssueSeverity(sev_raw)
            if sev_raw in ("critical", "major", "minor")
            else IssueSeverity.MINOR
        )
        token_warnings = check_protected_tokens(orig, fix, dimension)
        parsed.append(
            ReviewIssue(
                id=f"{dimension.value[:3]}_{uuid.uuid4().hex[:8]}",
                dimension=dimension,
                severity=severity,
                section_id=para.section_id,
                paragraph_id=para.id,
                reviewer=reviewer_label,
                original_quote=orig,
                issue=desc,
                suggested_fix=fix,
                protected_token_warnings=token_warnings,
            )
        )
    return parsed


async def run_cross_model_reviewers(
    dimensions: list[ReviewDimension],
    effort: ReviewEffort,
    paragraphs: list[ParagraphItem],
    terminology_lock: TerminologyLock,
    cards: list[PaperCard],
    experiment_notes_md: str,
) -> tuple[list[ReviewIssue], dict[str, str]]:
    """Run all selected specialist reviewers concurrently across configured GPT & Claude models."""
    if effort == ReviewEffort.LITE or not paragraphs:
        return [], {d.value: "deterministic-only (lite)" for d in dimensions}

    para_map = {p.id: p for p in paragraphs}
    configured = get_configured_review_models()

    async def _run_one(dim: ReviewDimension) -> tuple[str, list[ReviewIssue], str]:
        model_spec = configured[dim.value]
        system_prompt, user_prompt = _build_dimension_prompt(
            dimension=dim,
            effort=effort,
            paragraphs=paragraphs,
            terminology_lock=terminology_lock,
            cards=cards,
            experiment_notes_md=experiment_notes_md,
        )
        try:
            raw, label = await generate_text(
                prompt=user_prompt,
                system_prompt=system_prompt,
                model_spec=model_spec,
                temperature=0.15,
                max_tokens=3200,
                timeout=110.0,
            )
            issues = _parse_reviewer_issues(raw, dim, label, para_map)
            return dim.value, issues, label
        except LlmConfigurationError as exc:
            logger.info("Reviewer %s skipped (API key not set): %s", dim.value, exc)
            return dim.value, [], f"skipped ({exc})"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Reviewer %s failed: %s", dim.value, exc)
            return dim.value, [], f"error ({type(exc).__name__}: {str(exc)[:80]})"

    results = await asyncio.gather(*(_run_one(d) for d in dimensions))
    all_issues: list[ReviewIssue] = []
    models_used: dict[str, str] = {}
    for dim_key, dim_issues, model_status in results:
        all_issues.extend(dim_issues)
        models_used[dim_key] = model_status
    return all_issues, models_used
