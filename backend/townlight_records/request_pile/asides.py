"""Cut the part of a request that only tells why somebody asks."""
from __future__ import annotations

import re

_WHY = r"(?:if|who|whom|what|how|why|when|whether|which|where)"
_ASIDE_RE = re.compile(
    r"\b(?:"
    r"(?:i\s+)?(?:just\s+)?(?:want|wants|need|would\s+like|am\s+trying|trying)\s+to\s+"
    r"(?:check|verify|confirm|make\s+sure|(?:see|know|find\s+out|learn|understand)\s+" + _WHY + r")\b"
    r"|(?:i\s+am|i'm)\s+(?:looking\s+for\s+how|looking\s+at|studying|researching|preparing|auditing|"
    r"checking|covering|working\s+on|buying|writing\s+(?:for|a))\b"
    r"|so\s+(?:that\s+)?(?:i|we)\s+can\b|because\b|this\s+is\s+for\b"
    r"|(?:i|we)\s+(?:live|witnessed|think|lost|believe|spoke\b.{0,200}?\band\s+want)\b"
    r"|delivery\s*:|(?:send|e-?mail)\s+(?:them|it|these|me\s+copies)\s+(?:by|to|via)\b"
    r"|taken\s+(?:during|at|for)\b"
    r"|quiero\s+(?:saber|ver\s+(?:si|quien|que|como))\b|porque\b|para\s+saber\b"
    r")(?:(?<=and want)|[^.?!;\n]*)", re.IGNORECASE)


# These can stand in the middle of a request, so only a few words go, never a second ask.
_SHORT_RE = re.compile(
    r"\bby\s+e-?mail\b"
    r"|\b(?:for\s+my|if\s+the)\b[^.?!;,\n]{0,80}?(?=\s+(?:and|y)\s|[.?!;,\n]|\Z)", re.IGNORECASE)
# A long line that goes on in small letters is a sentence, not a subject line.
_SUBJECT_RE = re.compile(r"\A[^\n.?!:]{1,60}(?=\r?\n\s{0,20}\S)")
_WRAPPED_RE = re.compile(r"\A[^\n]{45,}\n[a-z]")


def without_asides(text: str) -> str:
    """The same text with asides and a short first line blanked. The length does not change."""
    subject = _SUBJECT_RE.match(text)
    if subject and not _WRAPPED_RE.match(text) and len(text) - subject.end() > 2 * subject.end():
        text = " " * subject.end() + text[subject.end():]
    for pattern in (_ASIDE_RE, _SHORT_RE):
        text = pattern.sub(lambda hit: re.sub(r"\S", " ", hit.group(0)), text)
    return text
