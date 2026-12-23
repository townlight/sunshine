"""Cut the part of a request that only tells why somebody asks."""
from __future__ import annotations

import re

_WHY = r"(?:if|who|whom|what|how|why|when|whether|which|where)"
_ASIDE_RE = re.compile(
    r"\b(?:"
    r"(?:that|which|who)\s+mentions?\b"
    r"|(?:i\s+)?(?:just\s+)?(?:want|wants|need|would\s+like|am\s+trying|trying)\s+to\s+"
    r"(?:check|verify|confirm|make\s+sure|(?:see|know|find\s+out|learn|understand)\s+" + _WHY + r")\b"
    r"|(?:i\s+am|i'm)\s+(?:looking\s+for\s+how|looking\s+at|studying|researching|preparing|auditing|"
    r"checking|covering|working\s+on|buying|writing\s+(?:for|a))\b"
    r"|so\s+(?:that\s+)?(?:i|we)\s+can\b|because\b|this\s+is\s+for\b|for\s+my\b"
    r"|(?:i|we)\s+(?:live|witnessed|think|lost|believe|spoke\b.*?\band\s+want)\b"
    r"|by\s+e-?mail\b|delivery\s*:|(?:send|e-?mail)\s+(?:them|it|these|me\s+copies)\s+(?:by|to|via)\b"
    r"|taken\s+(?:during|at|for)\b|if\s+the\b"
    r"|quiero\s+(?:saber|ver\s+(?:si|quien|que|como))\b|porque\b|para\s+saber\b"
    r")(?:(?<=and want)|[^.?!;\n]*)", re.IGNORECASE)


_SUBJECT_RE = re.compile(r"\A[^\n.?!:]{1,60}(?=\r?\n\s*\S)")


def without_asides(text: str) -> str:
    """The same text with asides and a short first line blanked. The length does not change."""
    subject = _SUBJECT_RE.match(text)
    if subject and len(text) - subject.end() > 2 * subject.end():
        text = " " * subject.end() + text[subject.end():]
    return _ASIDE_RE.sub(lambda hit: re.sub(r"\S", " ", hit.group(0)), text)
