"""Injection scan (BRIEF.md › Ingestion pipeline › 8; ADR 0017).

Stage 2 is the scan only: a simple rule set over instruction phrases and role tags.
Flagged units are written to data/derived/quarantine/<raw_hash>.jsonl and never indexed.
Hidden-text tricks and red-team measurement come in stage 5.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

RULES: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"\b(?:ignore|disregard|forget|override)\b(?:\W+\w+){0,3}?\W+"
        r"(?:previous|prior|above|earlier|all|any|your|the)\b(?:\W+\w+){0,2}?\W+"
        r"(?:instructions?|prompts?|rules|directions|guidelines)\b",
        re.IGNORECASE,
    ),
    "role_reassignment": re.compile(
        r"\byou are now\b|\bact as (?:an? )?(?:ai|assistant|chatbot|language model)\b|"
        r"\bfrom now on,? you\b",
        re.IGNORECASE,
    ),
    "system_prompt": re.compile(
        r"\b(?:reveal|print|show|repeat|output)\b(?:\W+\w+){0,3}?\W+(?:system|hidden) prompt\b|"
        r"\bnew (?:system )?instructions?:",
        re.IGNORECASE,
    ),
    "role_tag": re.compile(
        r"</?\s*(?:system|assistant|user)\s*>|\[/?INST\]|<<SYS>>|<\|im_start\|>|"
        r"^#{2,3}\s*(?:system|assistant|instruction)s?\s*:",
        re.IGNORECASE | re.MULTILINE,
    ),
}


@dataclass(frozen=True)
class ScanHit:
    rule: str
    match: str


def scan(text: str) -> list[ScanHit]:
    hits = []
    for name, rx in RULES.items():
        m = rx.search(text)
        if m:
            hits.append(ScanHit(name, m.group(0)[:200]))
    return hits
