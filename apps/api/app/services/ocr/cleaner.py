from __future__ import annotations

import re
from datetime import UTC, datetime

from app.schemas.ocr import OcrQualityReport

# Patterns identifying standalone page numbers or watermark lines
_PAGE_NUM_RE = re.compile(r"^\s*(?:page\s+\d+(?:\s+of\s+\d+)?|\d{1,3})\s*$", re.IGNORECASE)
_ARXIV_STAMP_RE = re.compile(r"^\s*arXiv:\d{4}\.\d{4,5}v?\d*\s+\[[^\]]+\].*$", re.IGNORECASE)
_REF_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s*|\*\*\s*)?(?:\d+\.?\s+)?(?:references|bibliography|works\s+cited)\s*(?:\*\*)?\s*$",
    re.IGNORECASE,
)


def clean_academic_markdown(raw_md: str) -> str:
    """Clean OCR markdown while preserving LaTeX equations, tables, and heading hierarchy."""
    text = raw_md.replace("\r\n", "\n").replace("\r", "\n")

    # Join soft hyphenation across line wraps inside prose (avoid breaking list/table/math lines)
    text = re.sub(r"([a-zA-Z]{2,})-\n([a-z]{2,})", r"\1\2", text)

    cleaned_lines: list[str] = []
    in_code_block = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            cleaned_lines.append(line)
            continue
        if not in_code_block and (_PAGE_NUM_RE.match(stripped) or _ARXIV_STAMP_RE.match(stripped)):
            continue
        cleaned_lines.append(line.rstrip())

    # Collapse 3+ consecutive blank lines into 2
    result = "\n".join(cleaned_lines)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result + "\n"


def split_body_and_references(cleaned_md: str) -> tuple[str, str, bool]:
    """
    Separate the trailing References section into its own file so Stage 3 RAG/NotebookLM
    is not polluted by hundreds of reference titles.
    """
    lines = cleaned_md.split("\n")
    total = len(lines)
    # Only search in the last 55% of the document to avoid false matches in intro prose
    search_start = max(0, int(total * 0.45))

    split_idx: int | None = None
    for idx in range(total - 1, search_start - 1, -1):
        if _REF_HEADING_RE.match(lines[idx].strip()):
            split_idx = idx
            break

    if split_idx is None:
        return cleaned_md, "", False

    body = "\n".join(lines[:split_idx]).strip() + "\n"
    refs = "\n".join(lines[split_idx:]).strip() + "\n"
    return body, refs, True


def rewrite_image_links(md: str, known_images: list[str]) -> str:
    """Normalize extracted image links to clean relative `images/<filename>` references."""
    if not known_images:
        return md
    image_set = set(known_images)

    def _replace(match: re.Match[str]) -> str:
        alt = match.group(1)
        raw_path = match.group(2).strip().replace("\\", "/")
        fname = raw_path.rsplit("/", 1)[-1]
        if fname in image_set:
            return f"![{alt}](images/{fname})"
        return match.group(0)

    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _replace, md)


def evaluate_ocr_quality(
    markdown: str,
    page_count: int,
    image_count: int,
    references_stripped: bool,
    engine_requested: str,
    engine_used: str,
    fallback_note: str = "",
) -> OcrQualityReport:
    words = re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", markdown)
    word_count = len(words)
    words_per_page = round(word_count / max(page_count, 1), 1)

    # Count block and inline math expressions
    block_math = len(re.findall(r"\$\$[\s\S]+?\$\$", markdown))
    no_block = re.sub(r"\$\$[\s\S]+?\$\$", "", markdown)
    inline_math = len(re.findall(r"(?<!\\)\$[^$\n]+?(?<!\\)\$", no_block))
    formula_count = block_math + inline_math

    # Detect lines with unbalanced unescaped single `$` outside code fences
    unbalanced = 0
    in_code = False
    for line in no_block.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        singles = len(re.findall(r"(?<!\\)\$", line))
        if singles % 2 == 1:
            unbalanced += 1

    # Estimate GFM tables via separator rows `| --- | --- |`
    table_count = len(
        re.findall(r"^\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?$", markdown, re.MULTILINE)
    )

    warnings: list[str] = []
    if word_count < 120:
        warnings.append(
            "Very low extracted word count — PDF may be scanned; use MinerU API or Mistral OCR."
        )
    elif page_count > 0 and words_per_page < 80:
        warnings.append(
            f"Low text density ({words_per_page} words/page) — verify figures/scans in split view."
        )
    if unbalanced > 3:
        warnings.append(f"{unbalanced} lines have unbalanced '$' math delimiters.")
    if fallback_note:
        warnings.append(fallback_note)

    if word_count < 120 or (page_count > 0 and words_per_page < 50):
        grade = "C"
    elif unbalanced > 3 or (page_count > 0 and words_per_page < 120):
        grade = "B"
    else:
        grade = "A"

    return OcrQualityReport(
        engine_requested=engine_requested,
        engine_used=engine_used,
        fallback_note=fallback_note,
        page_count=page_count,
        word_count=word_count,
        words_per_page=words_per_page,
        formula_count=formula_count,
        unbalanced_math_lines=unbalanced,
        table_count=table_count,
        image_count=image_count,
        references_stripped=references_stripped,
        grade=grade,  # type: ignore[arg-type]
        warnings=warnings,
        parsed_at=datetime.now(UTC),
    )
