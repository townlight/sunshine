"""Which released copies may be offered to other people.

The program cannot know who a copy is about. So the default is no: a copy is offered only after a
named person said for that copy that anyone who asks may have it. The words below can warn, but no
warning proves nothing.
"""

import itertools
import re
import unicodedata

from townlight_records.request_pile.textbase import load_json

NOT_ANSWERED = "Answer this request first. After that you can say who may have this copy."
MADE_ELSEWHERE = (
    "This copy was released before, for an earlier request. "
    "Who may have it is answered there."
)
WARNING = "This request may be about the person who asked."

_OWN = {"my", "mine", "myself", "our", "ours", "ourselves", "mi", "mis", "mio", "mia", "mios",
        "mias", "nuestro", "nuestra", "nuestros", "nuestras"}
_ABOUT = {"about", "regarding", "concerning", "involving", "against"}
_NO_NAME = "Name not given"


def _words(value) -> list[str]:
    """Plain lower-case words, without accents. An underscore ends a word too."""
    plain = unicodedata.normalize("NFKD", str(value or "")).casefold()
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", plain)


def own_words(text) -> bool:
    """The request says "my file" or "records about me"."""
    words = _words(text)
    return bool(_OWN & set(words)) or any(
        one in _ABOUT and two in ("me", "us") for one, two in itertools.pairwise(words))


def may_be_about_requester(req, title, file_name) -> bool:
    """A hint for the person who decides. False does not mean that the copy is about nobody."""
    if own_words(req.description):
        return True
    if req.requester_name == _NO_NAME:
        return False
    name = {word for word in _words(req.requester_name) if len(word) >= 3}
    # "The Friends of Alder" is not about each "the". But "Will May" keeps both words.
    name = name - set(load_json("common_words.json")["stop_words"]) or name
    return any(name & set(_words(value)) for value in (req.description, title, file_name))


async def release_problem(session, req, copy) -> str:
    """Why this copy cannot be offered to others, or "". It does not look at the answer."""
    if copy.reused_from_id is not None:
        return MADE_ELSEWHERE
    if req.fulfilled_at is None:
        return NOT_ANSWERED
    return ""
