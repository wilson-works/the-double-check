from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Final

_LATIN_EXTRA: Final = {"ß": "s", "ẞ": "S", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "æ": "a",
                       "Æ": "A", "œ": "o", "Œ": "O", "þ": "t", "Þ": "T", "ð": "d", "Ð": "D", "ı": "i", "ħ": "h",
                       "Ħ": "H", "ŧ": "t", "Ŧ": "T", "ŋ": "n", "Ŋ": "N", "ĸ": "k", "ſ": "s"}
_OTHER: Final = "~"


@lru_cache(maxsize=8192)
def _lat_char(c: str) -> str:
    if c.isascii():
        return c
    if c in "‘’‛ʼ´":
        return "'"
    if c in "‐‑‒–—―−":
        return "-"
    if c in _LATIN_EXTRA:
        return _LATIN_EXTRA[c]
    cat = unicodedata.category(c)
    if cat in ("Mn", "Mc", "Me", "Cf"):
        return "'"
    base = [ch for ch in unicodedata.normalize("NFKD", c) if not unicodedata.combining(ch)]
    if len(base) == 1 and base[0].isascii():
        b = base[0]
        return b.upper() if c.isupper() else b.lower() if c.islower() else b
    if cat.startswith("L"):
        if unicodedata.name(c, "").startswith("LATIN"):
            return "X" if c.isupper() else "x"
        return _OTHER
    return c


def latin_view(text: str) -> str:
    if text.isascii():
        return text
    return "".join(_lat_char(c) for c in text)


_SLASH_GAP: Final = re.compile(r"(?<=[A-Za-z]{2})/(?=[A-Za-z])|(?<![A-Za-z]{2})(?<=[A-Za-z])/(?=[A-Za-z]{2})")
_JOINER: Final = re.compile(r"(?<=[A-Za-z])( ?)([/_;])( ?)(?=[A-Za-z])")


def _joiners(v: str) -> str:
    def one(m: re.Match[str]) -> str:
        left = re.search(r"[A-Za-z]+$", v[:m.start()])
        right = re.match(r"[A-Za-z]+", v[m.end():])
        if left and right and len(left.group()) == 1 and len(right.group()) == 1:
            return m.group()
        return m.group(1) + " " + m.group(3)

    return _JOINER.sub(one, v)


_HYPHEN_INITIAL: Final = re.compile(r"(?<![A-Za-z'])([A-Z][A-Za-z]{1,})-(?=[A-Za-z](?![A-Za-z'\-]))")


def name_view(view: str) -> str:
    v = _HYPHEN_INITIAL.sub(lambda m: m.group(1) + " ", _joiners(_SLASH_GAP.sub(" ", view)))
    if re.search(r"[a-z]", v) and not re.search(r"[A-Z]", v):
        up = v.upper()
        if len(up) == len(v):
            v = up
    return v


_SCRIPT_RUN: Final = re.compile(r"~[~'\-]*(?:[ \t]+~[~'\-]*)*")
