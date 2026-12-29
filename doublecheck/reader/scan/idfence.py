from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from doublecheck.mask import rules
from doublecheck.mask.printed import public_spans

if TYPE_CHECKING:
    from doublecheck.reader.scan.lines import Row

MIN_DIGITS: Final = 7
LOOK: Final = "OoQDIli|!ZzSsGbBgq"
_DATE: Final = re.compile(r"\d{1,2}/\d{1,2}(?:/\d{2,4})?")
_ONE: Final = rf"(?:\d|[{re.escape(LOOK)}](?=[\d{re.escape(LOOK)}]*\d)|(?<=\d)[{re.escape(LOOK)}]+)"
_RUN: Final = re.compile(rf"{_ONE}+(?:(?:[\-.]| {{1,3}}){_ONE}+)*")
HIDDEN: Final = "[ID-HIDDEN]"
_LABEL_REACH: Final = 40


def _tax_id(line: str, at: int, run: str) -> bool:
    if rules._SSN.fullmatch(run) or rules._EIN.fullmatch(run):
        return True
    labels = rules._LABEL.finditer(line, 0, at)
    near = [m.lastgroup for m in labels if 0 <= at - m.end() <= _LABEL_REACH]
    if any(k in rules.NO_DIGITS for k in near):
        return True
    return sum(c.isdigit() for c in run) == 9 and not any(k in ("ACCT", "LOAN", "CARD", "ROUTING") for k in near)


def _count(run: str) -> tuple[int, int]:
    return sum(c.isdigit() for c in run), sum(c in LOOK for c in run)


def hide(line: str, row: Row | None = None) -> str:
    keep: list[str] = []
    agreed: set[str] = set()
    if row is not None:
        held = {h[0] for h in row.held}
        for i, f in enumerate(row.figs):
            if f.value is not None and i not in held:
                keep.append(f.text)
            elif f.value is None and i not in row.id_unsure and row.other is not None:
                agreed.add(re.sub(r"\D", "", f.text))
    spans: list[tuple[int, int]] = []
    for m in _DATE.finditer(line):
        spans.append(m.span())
    spans += [(a, b) for a, b in public_spans(line) if rules._alone(line, a, b)]
    pos = 0
    for t in keep:
        at = line.find(t, pos)
        if at >= 0:
            spans.append((at, at + len(t)))
            pos = at + len(t)
    out, last = [], 0
    for m in _RUN.finditer(line):
        a, b = m.span()
        if any(a < y and x < b for x, y in spans):
            parts = _outside(line, a, b, spans)
        else:
            parts = [(a, b)]
        for x, y in parts:
            run = line[x:y].strip(" -.")
            if not run:
                continue
            d, look = _count(run)
            if d + look < MIN_DIGITS or d < 4:
                continue
            x2 = line.index(run, x)
            digits = re.sub(r"\D", "", run)
            shown = look == 0 and digits in agreed and not _tax_id(line, x2, run)
            mask = f"[ID-{digits[-4:]}]" if shown else HIDDEN
            out.append(line[last:x2])
            out.append(mask)
            last = x2 + len(run)
    out.append(line[last:])
    return "".join(out)


def _outside(line: str, a: int, b: int, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    cuts = sorted((max(a, x), min(b, y)) for x, y in spans if a < y and x < b)
    parts, cur = [], a
    for x, y in cuts:
        if x > cur:
            parts.append((cur, x))
        cur = max(cur, y)
    if cur < b:
        parts.append((cur, b))
    return [(x, y) for x, y in parts if _RUN.fullmatch(line[x:y].strip(" -.")) and line[x:y].strip(" -.")]


__all__ = ["HIDDEN", "MIN_DIGITS", "hide"]
