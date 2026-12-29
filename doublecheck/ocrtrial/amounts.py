from __future__ import annotations

import re
from typing import Final

TRAPS: Final = (
    "1_7",
    "3_8",
    "5_6",
    "0_8",
    "comma_as_point",
    "stray_minus",
    "next_column",
    "dropped_digit",
    "added_digit",
    "other",
)
_PAIRS: Final = {frozenset("17"): "1_7", frozenset("38"): "3_8", frozenset("56"): "5_6", frozenset("08"): "0_8"}
_STRICT: Final = re.compile(r"^(?P<neg>-)?\$?(?P<int>\d{1,3}(?:,\d{3})*|\d+)(?:\.(?P<dec>\d{2}))?$")
TOKEN: Final = re.compile(r"(?P<date>\d{1,2}/\d{1,2}(?:/\d{2,4})?)|(?P<id>\d+(?:-\d+)+)|"
                          r"(?P<amt>\(?-?\$?\d[\d,.]*\d\)?|\(?-?\$?\d\)?)")


def fmt(cents: int, style: str = "minus", dollar: bool = False, decimals: bool = True) -> str:
    body = f"{abs(cents) / 100:,.2f}" if decimals else f"{abs(cents) // 100:,d}"
    if dollar:
        body = "$" + body
    if cents < 0:
        return f"({body})" if style == "paren" else f"-{body}"
    return body


def strict(text: str) -> int | None:
    t = text.strip().replace(" ", "")
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    m = _STRICT.match(t)
    if m is None:
        return None
    if m.group("neg"):
        if neg:
            return None
        neg = True
    whole = int(m.group("int").replace(",", ""))
    cents = whole * 100 + int(m.group("dec") or 0)
    return -cents if neg else cents


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _one_deleted(longer: str, shorter: str) -> bool:
    return len(longer) == len(shorter) + 1 and any(longer[:i] + longer[i + 1 :] == shorter for i in range(len(longer)))


def classify(raw: str, printed: str, value: int, row_values: set[int]) -> str:
    got = strict(raw)
    if got == value:
        return "exact"
    if got is not None and got in row_values:
        return "next_column"
    dr, dp = digits(raw), digits(printed)
    if dr == dp:
        if got is not None and got == -value:
            return "stray_minus"
        if raw.replace(".", ",").strip("$()- ") == printed.replace(".", ",").strip("$()- ") and "." in raw:
            return "comma_as_point"
        return "other"
    if len(dr) == len(dp):
        diff = [i for i in range(len(dr)) if dr[i] != dp[i]]
        if len(diff) == 1:
            return _PAIRS.get(frozenset(dr[diff[0]] + dp[diff[0]]), "other")
        return "other"
    if _one_deleted(dp, dr):
        return "dropped_digit"
    if _one_deleted(dr, dp):
        return "added_digit"
    return "other"


def tokens(text: str) -> list[tuple[str, bool]]:
    out = []
    for m in TOKEN.finditer(text):
        if m.group("date"):
            continue
        t = m.group(0)
        out.append((t, t.isdigit() and len(t) <= 4))
    return out


__all__ = ["TOKEN", "TRAPS", "classify", "digits", "fmt", "strict", "tokens"]
