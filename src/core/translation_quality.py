"""Structural checks for translated RPG text."""
from __future__ import annotations

from collections import Counter
import json
import os
import re

from src.core.text_segmenter import SegmentType, segment_text


_PLACEHOLDER_RE = re.compile(
    r"\$\{[^{}]+\}|\{[A-Za-z_][A-Za-z_0-9]*\}|%(?:\d+\$)?[sdif]|(?<!\w)%[1-9](?!\d)"
)
_PERCENT_PARAM_RE = re.compile(r"^%([1-9])$")


def _strip_turkish_percent_false_positives(
    original: str,
    source_counter: Counter[str],
    translated_counter: Counter[str],
) -> Counter[str]:
    """Ignore `%N` in *translated_counter* when *original* wrote percentage `N%`."""
    adjusted = Counter(translated_counter)
    for key in list(adjusted.keys()):
        match = _PERCENT_PARAM_RE.match(key)
        if not match or source_counter.get(key, 0) > 0:
            continue
        if f"{match.group(1)}%" in original:
            del adjusted[key]
    return adjusted


def read_quality_issues(
    path: str, *, project_id: str | None = None, target_lang: str | None = None
) -> list[dict[str, str]]:
    """Load current and legacy review records, skipping malformed entries."""
    try:
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
        if project_id and report.get("project_id", project_id) != project_id:
            return []
        if target_lang and report.get("target_lang", target_lang) != target_lang:
            return []
        issues = report.get("issues", [])
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(issues, list):
        return []
    return [
        item for item in issues
        if isinstance(item, dict)
        and all(isinstance(item.get(key), str) for key in ("file", "key", "original", "candidate", "reason"))
        and all(isinstance(value, str) for value in item.values())
    ]


def quality_issue_key(issue: dict[str, str]) -> tuple[str, str]:
    return os.path.normcase(os.path.normpath(issue["file"])), issue["key"]


def translation_issues(original: str, translated: str) -> list[str]:
    """Return reasons a translation needs review before writing game data."""
    if not translated or not translated.strip():
        return ["empty translation"]
    issues: list[str] = []
    source_codes = Counter(
        segment.content
        for segment in segment_text(original, merge_adjacent_codes=False)
        if segment.type == SegmentType.CODE
    )
    translated_codes = Counter(
        segment.content
        for segment in segment_text(translated, merge_adjacent_codes=False)
        if segment.type == SegmentType.CODE
    )
    adjusted_translated_codes = _strip_turkish_percent_false_positives(
        original, source_codes, translated_codes
    )
    if source_codes != adjusted_translated_codes:
        issues.append("game codes or tags changed")

    source_placeholders = Counter(_PLACEHOLDER_RE.findall(original))
    translated_placeholders = _strip_turkish_percent_false_positives(
        original,
        source_placeholders,
        Counter(_PLACEHOLDER_RE.findall(translated)),
    )
    if source_placeholders != translated_placeholders:
        issues.append("format placeholders changed")
    if original.count("\n") != translated.count("\n"):
        issues.append("line break count changed")
    return issues
