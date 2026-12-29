from __future__ import annotations

import re
from typing import Final

TOKEN: Final = "[REF]"
_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9]+(?:[-_/#:][A-Za-z0-9]+)*")
_MON: Final = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_DATE: Final = re.compile(
    r"^(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[-/ ]?" + _MON + r"[-/ ]?\d{2,4}|" + _MON + r"[-/ ]?\d{1,2}[-/, ]*\d{2,4}"
    r"|(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:\d{6}(?:\.\d{3})?)?(?:\[[^\]]*\])?"
    r"|\d{1,2}:\d{2}(?::\d{2})?)$", re.IGNORECASE)
CHECK_FIELD: Final = re.compile(r"^\s*(check|cheque|checknum|check\s*(?:no|num|number|#)|num)\s*$", re.IGNORECASE)
DATE_FIELD: Final = re.compile(r"\b(date|posted|dt|time|day|datum|fecha)\b|^dt", re.IGNORECASE)
_LOOK: Final = r"OoIlSB"
_SPAN: Final = re.compile(r"\d(?:[0-9A-Za-z]*\d)?")


def _survives(cell: str, col_type: str | None) -> int:
    from doublecheck.mask.rules import mask_text, rescan

    return rescan(mask_text(cell, col_type)[0])


def neutral_cell(cell: str, heading: str = "") -> tuple[str, int]:
    from doublecheck.mask.rules import header_type

    if not cell.strip() or CHECK_FIELD.match(heading) or DATE_FIELD.search(heading or ""):
        return cell, 0
    col_type = header_type(heading) if heading else None
    if not _survives(cell, col_type):
        return cell, 0
    n = 0

    def swap(m: re.Match[str]) -> str:
        nonlocal n
        tok = m.group()
        if _DATE.match(tok) or not any(c.isdigit() for c in tok):
            return tok
        if not _survives(tok, col_type):
            return tok
        n += 1
        return _SPAN.sub(TOKEN, tok, count=1) if _SPAN.search(tok) else tok

    new = _TOKEN_RE.sub(swap, cell)
    if not n or _survives(new, col_type):
        return cell, 0
    return new, n


def is_date(tok: str) -> bool:
    return bool(_DATE.match(tok))


__all__ = ["CHECK_FIELD", "DATE_FIELD", "TOKEN", "is_date", "neutral_cell"]
