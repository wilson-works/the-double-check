from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

_SIGNED: Final = re.compile(
    r"^(?:(?P<s0>CR|DR)\s*)?(?P<s1>[-+−])?\s*(?P<c1>[$€£])?\s*(?P<s2>[-−])?\s*(?P<p1>\()?\s*(?P<c2>[$€£])?\s*"
    r"(?P<num>\d(?:[\d.,' ]| (?=\d{3}))*)\s*(?P<p2>\))?\s*(?P<s3>-|CR|DR)?$",
    re.IGNORECASE,
)
_US: Final = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d{1,3}(?:[ ' ]\d{3})+|\d+)\.(\d{2})$")
_EU: Final = re.compile(r"^(?:\d{1,3}(?:\.\d{3})+|\d{1,3}(?:[ ' ]\d{3})+|\d+),(\d{2})$")
_INT: Final = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)$")

_IN_TEXT: Final = re.compile(r"(?<![\d.])(?<!\d,)(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?!\d|[.,]\d|\s?%)")
_SUFFIX: Final = re.compile(r"^\s?(?:CR|DR)\b", re.IGNORECASE)
_PREFIX: Final = re.compile(r"(?:^|(?<=[\s,;|(]))(?:CR|DR)\s?$", re.IGNORECASE)
_FIELD_START: Final = re.compile(r"(?:^|\s{2,}|\t|[,;|(])\s*$")
_OLD_SIGN_AFTER: Final = re.compile(r"^\s?(?:DB|Debit|Credit|D|C)\b(?!\s*[/&.'])", re.IGNORECASE)
_OLD_SIGN_BEFORE: Final = re.compile(r"(?:^|\s)(?:DB|Debit|Credit)\s?[$]?\s?$", re.IGNORECASE)
_LEFT: Final = [re.compile(p) for p in (r"\$\s?-\s?$", r"-\s?\$\s?$", r"\(\s?\$\s?$", r"\$\s?\(\s?$", r"\(\s?$",
                                        r"-$", r"\$\s?$")]
_SCI: Final = re.compile(r"^[-+]?\d(?:\.\d+)?E[-+]?\d+$", re.IGNORECASE)
_CANON: Final = re.compile(r"^-?\d+\.\d{2}$")


def parse(text: str, *, whole: bool = False) -> int | None:
    t = text.strip().replace(" ", " ")
    if not t or len(t) > 40:
        return None
    t = re.sub(r"^(?:USD|EUR|GBP|CAD|AUD|CHF)\s*(?=[-+−($€£\d])|(?<=[\d)\-])\s*(?:USD|EUR|GBP|CAD|AUD|CHF)$", "", t)
    m = _SIGNED.match(t)
    if not m:
        return None
    num = m["num"]
    us, eu = _US.match(num), _EU.match(num)
    if us:
        cents = int(re.sub(r"\D", "", num))
    elif eu:
        cents = int(re.sub(r"\D", "", num))
    elif whole and _INT.match(num):
        cents = int(re.sub(r"\D", "", num)) * 100
    else:
        return None
    if bool(m["p1"]) != bool(m["p2"]):
        return None
    if m["c1"] and m["c2"]:
        return None
    lead, tail = (m["s0"] or "").upper(), (m["s3"] or "").upper()
    marks = [x for x in (lead, tail) if x in ("CR", "DR")]
    minus = [m["s1"] in ("-", "−") if m["s1"] else False, bool(m["s2"]), bool(m["p1"]), tail == "-"]
    if marks and (len(marks) > 1 or any(minus) or m["s1"] == "+"):
        return None
    signs = minus + ["DR" in marks]
    if m["s1"] == "+" and any(signs[1:]):
        return None
    if sum(signs) > 1:
        return None
    return -cents if any(signs) else cents


def canonical(cents: int) -> str:
    whole, frac = divmod(abs(cents), 100)
    return ("-" if cents < 0 else "") + f"{whole}.{frac:02d}"


def is_canonical(text: str) -> bool:
    return bool(_CANON.match(text))


def canonical_cents(text: str) -> int:
    neg = text.startswith("-")
    whole, frac = text.lstrip("-").split(".")
    cents = int(whole) * 100 + int(frac)
    return -cents if neg else cents


_IN_TEXT_EU: Final = re.compile(r"(?<![\d,])(?<!\d\.)(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}(?!\d|[.,]\d|\s?%)")


def in_text(line: str, unclear: list[int] | None = None, dec: str = "us") -> list[tuple[int, int, str, int]]:
    out: list[tuple[int, int, str, int]] = []
    for m in (_IN_TEXT_EU if dec == "eu" else _IN_TEXT).finditer(line):
        a, b = m.start(), m.end()
        left = line[:a]
        for pat in _LEFT:
            lm = pat.search(left)
            if lm:
                before = left[: lm.start()]
                if "-" in lm.group() and before and not before[-1].isspace() and before[-1] not in "($,;|":
                    continue
                a = lm.start()
                break
        lead = _PREFIX.search(line[:a])
        if lead and re.search(r"\d[.,]\d{2}\)?[-−]?$|\)$", line[:lead.start()].rstrip()):
            lead = None
        if lead and not _FIELD_START.search(line[:lead.start()]):
            if unclear is not None:
                unclear.append(m.start())
            continue
        if lead:
            a = lead.start()
        span = line[a:b]
        rest = line[b:]
        if _OLD_SIGN_AFTER.match(rest) or _OLD_SIGN_BEFORE.search(line[:a]) or (
                line[:a].rstrip().endswith("<") and rest.lstrip().startswith(">")):
            if unclear is not None:
                unclear.append(m.start())
            continue
        if re.match(r"\s?-\s?(?:CR|DR)\b|\s?(?:CR|DR)\s?-(?![\d])", rest, re.I):
            if unclear is not None:
                unclear.append(m.start())
            continue
        if span.lstrip().startswith("(") or "(" in span:
            if rest.startswith(")"):
                b += 1
        elif rest.startswith("-") and (len(rest) == 1 or not rest[1].isalnum()) and not re.search(r"[-$]", span[:1]):
            b += 1
        suffix = _SUFFIX.match(line[b:])
        if suffix:
            b += suffix.end()
        span = line[a:b]
        cents = parse(span)
        if cents is None:
            if unclear is not None:
                unclear.append(m.start())
            continue
        out.append((a, b, span, cents))
    return out


def sci(text: str) -> bool:
    return bool(_SCI.match(text.strip()))


def number_cents(value: float | int) -> tuple[int, bool]:
    d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    q = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(q * 100), q != d


def shown_cents(value: float | int, decimals: int) -> int:
    d = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    q = d.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return int(q * 100)


_SLASH_DATE: Final = re.compile(r"^(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})$")


def slash_date(text: str) -> tuple[int, int, str, str] | None:
    m = _SLASH_DATE.match(text.strip())
    if not m:
        return None
    return int(m[1]), int(m[3]), m[2], m[4]


__all__ = ["canonical", "canonical_cents", "in_text", "is_canonical", "number_cents", "parse", "sci", "shown_cents",
           "slash_date"]
