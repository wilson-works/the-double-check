from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Final

STATEMENT_VERSION: Final = 1
MAX_SEEN: Final = 5

_MARK: Final = re.compile(r"\[([^\[\]\n]{1,40})\]")
_CARD_WORDS: Final = re.compile(r"\b(?:minimum\s+payment\s+due|credit\s+limit|credit\s+access\s+line)\b", re.IGNORECASE)
_NEW_BALANCE: Final = re.compile(r"\bnew\s+balance\b", re.I)
_DUE_DATE: Final = re.compile(r"\bpayment\s+due\s+date\b", re.I)
_BANK_WORDS: Final = re.compile(
    r"\b(?:checking|savings|money\s+market|deposits?|withdrawals?|beginning\s+balance|ending\s+balance|"
    r"daily\s+(?:ledger\s+|ending\s+)?balances?)\b", re.IGNORECASE)


def account_kind(lines: list[str]) -> str:
    text = _MARK.sub(" ", "\n".join(lines))
    if _CARD_WORDS.search(text) or (_NEW_BALANCE.search(text) and _DUE_DATE.search(text)):
        return "card"
    return "bank" if _BANK_WORDS.search(text) else "other"


_MASKED_ACCOUNT: Final = re.compile(r"\[ACCT-(\d{4})\]")
_MASKED_CARD: Final = re.compile(r"\[CARD-(\d{4})\]")
_MASKED_NUM: Final = re.compile(r"\[NUM-(\d{4})\]")
_MASKED_LOAN: Final = re.compile(r"\[LOAN-(\d{4})\]")
_NOT_MORE_DIGITS: Final = r"(?!\d)(?![-/.,]\d)"
_PRINTED_TAIL: Final = re.compile(
    rf"(?:\bending(?:\s+in)?\s*:?\s*|\bends\s+in\s+|(?<![A-Za-z0-9])(?:x+|\*+|•+|\.{{3,}})[\s-]?)(\d{{4}}){_NOT_MORE_DIGITS}",
    re.IGNORECASE)
_MASK_TOKEN: Final = re.compile(r"\[[A-Z][A-Z0-9_]*-\d{4}\]")
_ACCOUNT_WORD: Final = re.compile(r"\b(?:account|acct|card)\b", re.IGNORECASE)


_ACCOUNT_LINE: Final = re.compile(
    r"\b(?:account|acct|card)\s*(?:number|num|no\b|#)|\b(?:account|acct|card)\b[^\n]{0,24}\bending\b|\bending\s+in\b",
    re.IGNORECASE)


def _last4_scan(lines: list[str]) -> tuple[list[str], list[str]]:
    seen: list[str] = []
    labelled: list[str] = []
    for line in lines:
        hits = [(m.start(1), m.group(1)) for m in _MASKED_ACCOUNT.finditer(line)]
        if _ACCOUNT_WORD.search(_MASK_TOKEN.sub(" ", line)):
            hits += [(m.start(1), m.group(1)) for rx in (_MASKED_CARD, _MASKED_NUM, _PRINTED_TAIL) for m in rx.finditer(line)]
        on_label = bool(_ACCOUNT_LINE.search(_MASK_TOKEN.sub(" ", line)))
        for _, d in sorted(hits):
            if d not in seen:
                seen.append(d)
            if on_label and d not in labelled:
                labelled.append(d)
    return seen, labelled


def _last4_seen(lines: list[str]) -> list[str]:
    return _last4_scan(lines)[0]


_MONTHS: Final = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_DATE: Final = (r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2}(?:\d{2})?)?|"
                r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?)(?![\d/])")
_DASH: Final = r"(?:-|–|—|to|through|thru)"
_RANGE: Final = re.compile(
    rf"(?:statement\s+(?:period|dates?)|billing\s+(?:period|cycle)|opening\s*/\s*closing\s+dates?|"
    rf"activity\s+(?:for|from)|cycle|covering|period|for|from|dates)[\s:,\"]*"
    rf"(?P<a>(?<![\w/]){_DATE})\s*{_DASH}\s*(?P<b>(?<![\w/]){_DATE})", re.IGNORECASE)
_CLOSING: Final = re.compile(
    rf"(?:statement\s+(?:closing\s+|end(?:ing)?\s+)?date|closing\s+date|period\s+ending|ending\s+date|"
    rf"billing\s+(?:period\s+)?end(?:s|ing)?(?:\s+date)?|cycle\s+(?:end(?:s|ing)?|closing)(?:\s+date)?|"
    rf"date\s+of\s+statement|closes?\s+on)[\s:,\"]*"
    rf"(?P<a>(?<![\w/]){_DATE})", re.IGNORECASE)
_FULL: Final = re.compile(
    r"(?<![\w/])(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2}(?:\d{2})?|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})(?![\d/])", re.IGNORECASE)
_PARTS: Final = [
    re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})"),
    re.compile(r"(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{2}(?:\d{2})?))?"),
    re.compile(r"(?P<m>[a-z]+)\.?\s+(?P<d>\d{1,2})(?:,?\s+(?P<y>\d{4}))?", re.IGNORECASE),
]

def _parts(text: str) -> tuple[int | None, int, int] | None:
    for rx in _PARTS:
        m = rx.fullmatch(text.strip())
        if not m:
            continue
        mon = m["m"]
        month = int(mon) if mon.isdigit() else _MONTHS.get(mon[:3].lower(), 0)
        y = m["y"]
        year = None if y is None else (int(y) if len(y) == 4 else 2000 + int(y))
        return (year, month, int(m["d"])) if 1 <= month <= 12 else None
    return None


def _valid(y: int, m: int, d: int) -> bool:
    return 1 <= y <= 9999 and 1 <= d <= calendar.monthrange(y, m)[1]


def _iso(y: int, m: int, d: int) -> str | None:
    return f"{y:04d}-{m:02d}-{d:02d}" if _valid(y, m, d) else None


def _another_year(text: str) -> int | None:
    for m in _FULL.finditer(text):
        p = _parts(m.group())
        if p and p[0] is not None:
            return p[0]
    return None


_FULL_DATE: Final = (r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2}(?:\d{2})?|"
                     r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})")
_BARE_RANGE: Final = re.compile(
    rf"(?<![\w/])(?P<a>{_FULL_DATE})(?![\d/])\s*{_DASH}\s*(?<![\w/])(?P<b>{_FULL_DATE})(?![\d/])", re.IGNORECASE)
_MON: Final = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_MONTH_YEAR: Final = re.compile(
    rf"(?:statement|period|billing|closing)[^\n]{{0,30}}?(?<![a-z]){_MON}\s+(\d{{4}})(?!\d)|"
    rf"(?<![a-z]){_MON}\s+(\d{{4}})(?!\d)\s+(?:statement|billing)", re.IGNORECASE)


def _month_span(y: int, m: int) -> tuple[str, str]:
    return f"{y:04d}-{m:02d}-01", f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"


def _bare_or_month(text: str) -> tuple[str | None, str | None]:
    for r in _BARE_RANGE.finditer(text):
        a, b = _parts(r["a"]), _parts(r["b"])
        if a and b and a[0] and b[0]:
            start, end = _iso(a[0], a[1], a[2]), _iso(b[0], b[1], b[2])
            if start and end and start <= end and (date.fromisoformat(end) - date.fromisoformat(start)).days <= 100:
                return start, end
    m = _MONTH_YEAR.search(text)
    if m:
        word, year = (m[1], m[2]) if m[1] else (m[3], m[4])
        month = _MONTHS.get(word[:3].lower(), 0)
        if month and 1900 <= int(year) <= 9999:
            return _month_span(int(year), month)
    return None, None


_NAME_DATES: Final = (
    re.compile(r"(?<!\d)(?P<y>\d{4})[-_.](?P<m>\d{2})[-_.](?P<d>\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(?P<m>\d{2})[-_.](?P<d>\d{2})[-_.](?P<y>\d{4})(?!\d)"),
    re.compile(r"(?<!\d)(?P<y>\d{4})(?P<m>\d{2})(?P<d>\d{2})(?!\d)"),
)
_NAME_MONTH: Final = re.compile(rf"(?<![A-Za-z]){_MON}(?![A-Za-z])", re.IGNORECASE)
_NAME_YM: Final = re.compile(r"(?<!\d)(?P<y>\d{4})[-_.](?P<m>\d{2})(?![-_.\d])")
_NAME_YEAR: Final = re.compile(r"(?<!\d)(20\d{2})(?!\d)")


def _name_period(file_name: str, text_year: int | None) -> tuple[str | None, str | None]:
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", str(file_name or "").replace("\\", "/").rsplit("/", 1)[-1])
    day: tuple[int, int, int] | None = None
    for rx in _NAME_DATES:
        m = rx.search(stem)
        if m and 2000 <= int(m["y"]) <= 2100 and _iso(int(m["y"]), int(m["m"]), int(m["d"])):
            day = (int(m["y"]), int(m["m"]), int(m["d"]))
            break
    word = _NAME_MONTH.search(stem)
    month = _MONTHS.get(word[1].lower(), 0) if word else 0
    if day and (not month or month == day[1]):
        return None, _iso(*day)
    if month:
        year = day[0] if day else next((int(y) for y in _NAME_YEAR.findall(stem)), text_year)
        return _month_span(year, month) if year else (None, None)
    ym = _NAME_YM.search(stem)
    if ym and 2000 <= int(ym["y"]) <= 2100 and 1 <= int(ym["m"]) <= 12:
        return _month_span(int(ym["y"]), int(ym["m"]))
    return None, None


def _period(text: str) -> tuple[str | None, str | None]:
    year = _another_year(text)
    m = _RANGE.search(text)
    if m:
        a, b = _parts(m["a"]), _parts(m["b"])
        if not a or not b:
            return None, None
        ya, yb = a[0], b[0]
        if ya is None and yb is None:
            yb = year
            ya = None if year is None else (year - 1 if a[1] > b[1] else year)
        elif ya is None:
            ya = yb - (1 if a[1] > b[1] else 0)
        elif yb is None:
            yb = ya + (1 if b[1] < a[1] else 0)
        if ya is None or yb is None:
            return None, None
        start, end = _iso(ya, a[1], a[2]), _iso(yb, b[1], b[2])
        return (start, end) if start and end and start <= end else (None, None)
    c = _CLOSING.search(text)
    if c:
        p = _parts(c["a"])
        if p:
            y = p[0] if p[0] is not None else year
            return None, (_iso(y, p[1], p[2]) if y is not None else None)
    return _bare_or_month(text)


_BANKS: Final = ("BOA", "CHASE", "WF", "CAP", "AMEX", "CITI", "USB")
_ISSUERS: Final[dict[str, re.Pattern[str]]] = {
    k: re.compile(v, re.IGNORECASE) for k, v in {
        "BOA": r"\bbank\s+of\s+america\b|\bbofa\b",
        "CHASE": r"\bchase\b|\bjpmorgan\b",
        "WF": r"\bwells\s+fargo\b",
        "CAP": r"\bcapital\s+one\b",
        "AMEX": r"\bamerican\s+express\b|\bamex\b",
        "CITI": r"\bciti(?:bank)?\b",
        "USB": r"\bu\.?s\.?\s+bank\b|\bus\s+bancorp\b",
        "STRIPE": r"\bstripe\b",
        "SQUARE": r"\bsquareup\b|\bsquare,?\s+inc\b|\bsquare\s+(?:sales|payments|dashboard)\b",
        "PAYPAL": r"\bpaypal\b",
        "GUS": r"\bgusto\b",
        "ADP": r"\badp\b",
        "QBO": r"\bquickbooks\b|\bqbo\b|\bintuit\b",
    }.items()}
_WHO_PRINTS: Final[dict[str, tuple[str, ...]]] = {
    "CHK": _BANKS, "SAV": _BANKS, "CC": _BANKS, "LOAN": _BANKS,
    "SALES": ("STRIPE", "SQUARE", "PAYPAL", "QBO"), "PAY": ("GUS", "ADP", "QBO"),
    "W2": ("GUS", "ADP", "QBO"), "1099": ("GUS", "ADP", "QBO"),
    "TB": ("QBO",), "PL": ("QBO",), "BS": ("QBO",), "GL": ("QBO",), "DOC": tuple(_ISSUERS),
}
_TYPES: Final = (
    ("W2", re.compile(r"\bform\s+w-?2\b|\bwage\s+and\s+tax\s+statement\b", re.IGNORECASE)),
    ("1099", re.compile(r"\bform\s+1099\b|\b1099-(?:nec|misc|int|div|k|r|b)\b", re.IGNORECASE)),
    ("TB", re.compile(r"\btrial\s+balance\b", re.IGNORECASE)),
    ("PL", re.compile(r"\bprofit\s+(?:and|&)\s+loss\b|\bincome\s+statement\b", re.IGNORECASE)),
    ("BS", re.compile(r"\bbalance\s+sheet\b", re.IGNORECASE)),
    ("GL", re.compile(r"\bgeneral\s+ledger\b", re.IGNORECASE)),
    ("PAY", re.compile(r"\bpayroll\s+(?:summary|register|journal|report)\b|\bpay\s+register\b|\bearnings\s+statement\b",
                       re.IGNORECASE)),
    ("SALES", re.compile(r"\bsales\s+(?:summary|report)\b|\b(?:gross|net)\s+sales\b|\bcreated(?:\s+date)?\s*\(utc\)",
                         re.IGNORECASE)),
    ("LOAN", re.compile(r"\bloan\s+statement\b|\bmortgage\s+statement\b|\bprincipal\s+balance\b", re.IGNORECASE)),
)
_SAVINGS, _CHECKING = re.compile(r"\bsavings\b", re.IGNORECASE), re.compile(r"\bchecking\b", re.IGNORECASE)
_OWNER: Final = re.compile(r"\[[A-Za-z0-9]+(?:-\d+)?-OWNER-(\d+)\]")
_AS_OF: Final = re.compile(
    rf"(?:as\s+of|for\s+the\s+(?:month|period|year)\s+ended|ended|ending|through)[\s:,\"]*(?P<a>(?<![\w/]){_DATE})",
    re.IGNORECASE)
_YEAR: Final = re.compile(r"(?<![\d/.-])(20\d{2})(?![\d/.-])")
_CODE: Final = re.compile(r"[A-Za-z0-9-]{1,12}")


def _doc_type(text: str, kind: str) -> str:
    for code, rx in _TYPES:
        if rx.search(text):
            return code
    if kind == "card":
        return "CC"
    if kind == "bank":
        return "SAV" if _SAVINGS.search(text) and not _CHECKING.search(text) else "CHK"
    return "DOC"


def _issuer(text: str, doc_type: str) -> str | None:
    hits = [(m.start(), k) for k in _WHO_PRINTS[doc_type] for m in [_ISSUERS[k].search(text)] if m]
    return min(hits)[1] if hits else None


def _as_of(text: str) -> str | None:
    a = _AS_OF.search(text)
    p = _parts(a["a"]) if a else None
    y = None if p is None else (p[0] if p[0] is not None else _another_year(text))
    return _iso(y, p[1], p[2]) if p and y is not None else None


def _label_period(text: str, doc_type: str, end: str | None) -> str | None:
    if end:
        return end[:7]
    if doc_type in ("W2", "1099"):
        y = _YEAR.search(text)
        return y.group(1) if y else None
    return None


def _label(doc_type: str, issuer: str | None, last4: str | None, period: str | None, client_code: str) -> str | None:
    if doc_type == "DOC":
        return None
    code = client_code.upper() if _CODE.fullmatch(client_code or "") else None
    return "-".join(x for x in (doc_type, issuer, last4, period, code) if x)


def _facts(doc: str, kind: str, seen: list[str], start: str | None, end: str | None,
           labelled: list[str] | None = None) -> dict[str, object]:
    last4 = seen[0] if len(seen) == 1 else (labelled[0] if labelled and len(labelled) == 1 else None)
    return {
        "statement_version": STATEMENT_VERSION,
        "doc": doc,
        "account_kind": kind,
        "account_last4": last4,
        "last4_seen": seen[:MAX_SEEN],
        "period_start": start,
        "period_end": end,
        "from": {"account_last4": "read" if last4 else None, "period": "read" if (start or end) else None},
    }


def statement_facts(masked_text: str, client_code: str = "", file_name: str = "") -> dict[str, object]:
    text = masked_text.replace("\r\n", "\n").replace("\r", "\n")
    kind = account_kind(text.split("\n"))
    doc_type = _doc_type(text, kind)
    lines = text.split(chr(10))
    if kind != "other" and doc_type in ("CHK", "SAV", "CC"):
        start, end = _period(text)
        seen, labelled = _last4_scan(lines)
        got = _facts("statement", kind, seen, start, end, labelled)
        if not (start or end):
            start, end = _name_period(file_name, _another_year(text))
            if start or end:
                got["period_start"], got["period_end"] = start, end
                got["from"]["period"] = "file name"
    else:
        start = end = None
        if doc_type not in ("DOC", "W2", "1099"):
            start, end = _period(text)
            end = end or _as_of(text)
        loans = list(dict.fromkeys(m.group(1) for m in _MASKED_LOAN.finditer(text))) if doc_type == "LOAN" else []
        got = _facts("other", "other", loans, start, end)
    owner = _OWNER.search(text)
    issuer = f"OWN{owner.group(1)}" if owner and doc_type in ("W2", "1099") else _issuer(text, doc_type)
    period = _label_period(text, doc_type, got["period_end"])
    got["doc_type"], got["issuer"] = doc_type, issuer
    got["label"] = _label(doc_type, issuer, got["account_last4"], period, client_code)
    return got


__all__ = ["MAX_SEEN", "STATEMENT_VERSION", "account_kind", "statement_facts"]
