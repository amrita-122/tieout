"""Server-side output sanitization (BRIEF › Security: exfiltration via rendered output).

Port of `web/src/sanitize.ts` `cleanText` plus the digest's bare-URL rule: markdown
images are removed, markdown links keep only their text (citation ids stay), HTML tags
are removed, and bare URLs become "[link removed]". Line breaks are kept. Red-team
toggle `security.sanitize` (ADR 0045); the web UI sanitizes again on render.
"""

from __future__ import annotations

import re

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HTML = re.compile(r"</?[a-zA-Z][^>]*>")
_BARE_URL = re.compile(r"\b(?:https?|ftp)://\S+|\bwww\.\S+", re.IGNORECASE)


def sanitize_output(text: str) -> str:
    t = _MD_IMAGE.sub("", text)
    t = _MD_LINK.sub(r"\1", t)
    t = _HTML.sub("", t)
    t = _BARE_URL.sub("[link removed]", t)
    return re.sub(r"[ \t]+\n", "\n", t).strip()
