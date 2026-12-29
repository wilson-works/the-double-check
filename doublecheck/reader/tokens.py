from __future__ import annotations

import re
from collections import Counter
from typing import Final

_START: Final = r"(?<!\d)(?<!\d[.,])"
_US_FULL: Final = re.compile(_START + r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![.,]\d)(?!\d*[Ee][+-]?\d)(?!\s?%)")
_EU_THOUS: Final = re.compile(_START + r"\d{1,3}(?:\.\d{3})+,\d{2}(?![.,]\d)(?!\s?%)")
_EU_PLAIN: Final = re.compile(_START + r"\d+,\d{2}(?![.,]\d)(?!\d)(?!\s?%)")
_SPACED: Final = re.compile(_START + r"\d{1,3}(?:[\u00a0\u202f']\d{3})+[.,]\d{2}(?![.,]?\d)(?!\s?%)")
_SPACED_EU: Final = re.compile(_START + r"\d{1,3}(?: \d{3})+,\d{2}(?![.,]?\d)(?!\s?%)")
_US_THOUS: Final = re.compile(_START + r"\d{1,3}(?:,\d{3})+\.\d{2}")


def style(text: str) -> str:
    eu = len(_EU_THOUS.findall(text))
    us = len(_US_THOUS.findall(text))
    if eu != us:
        return "eu" if eu > us else "us"
    plain_us = len(re.findall(r"(?<![\d.])\d+\.\d{2}(?!\d|\.\d)", text))
    plain_eu = len(re.findall(r"(?<![\d.,])\d+,\d{2}(?=$|[\s;|\"')\t])", text, re.M))
    return "eu" if plain_eu > plain_us and plain_us == 0 else "us"


def _cents(token: str) -> int:
    digits = re.sub(r"\D", "", token)
    return int(digits)


def find(text: str, decimal: str = "us") -> list[tuple[int, int, int]]:
    spans: list[tuple[int, int, int]] = []
    pats = [_SPACED, _EU_THOUS, _US_FULL] + ([_SPACED_EU, _EU_PLAIN] if decimal == "eu" else [])
    for pat in pats:
        for m in pat.finditer(text):
            a, b = m.span()
            if any(a < y and x < b for x, y, _ in spans):
                continue
            spans.append((a, b, _cents(m.group())))
    return sorted(spans)


def count(text: str, decimal: str = "us") -> Counter[int]:
    return Counter(c for _, _, c in find(text, decimal))


__all__ = ["count", "find", "style"]
