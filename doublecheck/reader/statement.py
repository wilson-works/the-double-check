from __future__ import annotations

import re
from typing import Final

from doublecheck.reader.model import Part, Read, Row

_OPEN: Final = re.compile(r"\b(opening|beginning|previous|starting)\s+balance\b|\bbalance\s+(forward|brought)", re.I)
_CLOSE: Final = re.compile(r"\b(closing|ending|new|final)\s+balance\b", re.I)
_TOTAL: Final = re.compile(r"^\s*(grand\s+)?totals?\s*$", re.I)
_TOTAL_FOR: Final = re.compile(r"^\s*total\s+for\s+\S", re.I)
_AMOUNT: Final = re.compile(r"\b(amount|amt|betrag|montant|importe)\b", re.I)
_BALANCE: Final = re.compile(r"\b(balance|bal|saldo)\b", re.I)
_DEBIT: Final = re.compile(r"\b(debits?|withdrawals?|payments?|charges?)\b", re.I)
_CREDIT: Final = re.compile(r"\b(credits?|deposits?)\b", re.I)


def _label(row: Row, skip: set[int]) -> str:
    return " ".join(c for i, c in enumerate(row.cells, start=1) if i not in skip and any(ch.isalpha() for ch in c))


class _Run:
    def __init__(self, part_no: int, way: str) -> None:
        self.part = part_no
        self.way = way
        self.opening: int | None = None
        self.closing: int | None = None
        self.pairs: list[tuple[int, int | None]] = []
        self.signed = False
        self.unsure = False

    @property
    def lines(self) -> list[int]:
        return [a for a, _ in self.pairs]

    def line(self, amount: int, balance: int | None) -> None:
        self.pairs.append((amount, balance))

    def _forward(self, signless: bool = False) -> int:
        breaks, prev, carried = 0, self.opening, 0
        for a, b in self.pairs:
            carried += abs(a) if signless else a
            if b is None:
                continue
            if prev is not None:
                if signless and abs(b - prev) != carried:
                    breaks += 1
                elif not signless and prev + carried != b:
                    breaks += 1
            prev, carried = b, 0
        return breaks

    def _signless_ok(self) -> bool:
        prev = self.opening
        for a, b in self.pairs:
            if b is None:
                return False
            if prev is not None and abs(b - prev) != abs(a):
                return False
            prev = b
        return prev is not None

    def _newest_first(self) -> int:
        breaks = 0
        held = [i for i, (_, b) in enumerate(self.pairs) if b is not None]
        for i, j in zip(held, held[1:]):
            a, b = self.pairs[i]
            between = sum(x for x, _ in self.pairs[i + 1:j])
            if b - a - between != self.pairs[j][1]:
                breaks += 1
        return breaks

    def _sizes_fit(self) -> bool | None:
        points: list[int | None] = [self.opening]
        groups: list[list[int]] = [[]]
        for a, b in self.pairs:
            groups[-1].append(a)
            if b is not None:
                points.append(b)
                groups.append([])
        if self.closing is not None:
            points.append(self.closing)
        else:
            groups.pop()
        undecided = False
        for (start, end), lines in zip(zip(points, points[1:]), groups):
            if start is None or end is None:
                continue
            diff = end - start
            if sum(lines) < abs(diff) or (sum(lines) - diff) % 2:
                return False
            if len(lines) > 12:
                undecided = True
                continue
            if not any(sum(a if (mask >> i) & 1 else -a for i, a in enumerate(lines)) == diff
                       for mask in range(1 << len(lines))):
                return False
        return None

    def result(self) -> dict[str, object] | None:
        held = sum(1 for _, b in self.pairs if b is not None)
        labelled = self.opening is not None and self.closing is not None
        if not labelled and not (held >= 2 or (held >= 1 and self.opening is not None)):
            return None
        found = "labels" if labelled else "running"
        got: dict[str, object] = {"part": self.part, "found": found, "lines": len(self.pairs)}
        breaks = self._forward()
        order = None
        if breaks and self.opening is None:
            back = self._newest_first()
            if back < breaks:
                breaks, order = back, "newest_first"
        adds_up = (not labelled or self.opening + sum(self.lines) == self.closing)
        got["running_breaks"] = breaks
        if order:
            got["order"] = order
        if adds_up and breaks == 0 and self.pairs:
            got["ties"] = True
        elif not self.pairs:
            got.update({"ties": None, "reason": "no_lines"})
        elif not self.signed and all(a >= 0 for a in self.lines):
            fit = self._sizes_fit()
            if fit is False:
                got["ties"] = False
            else:
                got.update({"ties": None, "reason": "signs_unknown", "signs": "unknown"})
        else:
            got["ties"] = False
        if got.get("ties") is False and self.unsure:
            got.update({"ties": None, "reason": "lines_flagged"})
        return got


def _grid(part: Part, part_no: int, out: list[dict[str, object]], flagged: set[tuple[str, int]] | None = None,
          flag_cols: dict[tuple[str, int], set[int]] | None = None) -> None:
    flagged = flagged or set()
    unsure = False
    cols: dict[str, int | None] = {"amount": None, "balance": None, "debit": None, "credit": None}
    run = _Run(part_no, "grid")
    sums: dict[int, int] = {}
    for row in part.rows:
        alpha = [i for i, c in enumerate(row.cells, start=1) if any(ch.isalpha() for ch in c)]
        if not row.amounts and len(alpha) >= 2 and (part.label, row.at) not in flagged:
            heads = {i: row.cells[i - 1] for i in alpha}
            found = {
                "balance": next((i for i, h in heads.items() if _BALANCE.search(h)), None),
                "amount": next((i for i, h in heads.items() if _AMOUNT.search(h) and not _BALANCE.search(h)), None),
                "debit": next((i for i, h in heads.items() if _DEBIT.search(h)), None),
                "credit": next((i for i, h in heads.items() if _CREDIT.search(h)), None),
            }
            _flush(run, out)
            run = _Run(part_no, "grid")
            cols = found
            sums = {}
            unsure = False
            continue
        used = {v for v in cols.values() if v}
        at = (flag_cols or {}).get((part.label, row.at))
        if (part.label, row.at) in flagged and (at is None or not used or 0 in at or at & used):
            unsure = run.unsure = True
        if not row.amounts:
            if len(alpha) == 1 and any(v is not None for v in cols.values()):
                _flush(run, out)
                run = _Run(part_no, "grid")
                sums = {}
            continue
        label = _label(row, set())
        bal = row.amounts.get(cols["balance"])[0] if cols["balance"] in row.amounts else None
        if _OPEN.search(label):
            _flush(run, out)
            run = _Run(part_no, "grid")
            run.opening = bal if bal is not None else next(iter(row.amounts.values()))[0]
            continue
        if _CLOSE.search(label):
            run.closing = bal if bal is not None else next(iter(row.amounts.values()))[0]
            got = run.result()
            if got:
                out.append(got)
            run = _Run(part_no, "grid")
            continue
        texts = [c.strip() for i, c in enumerate(row.cells, start=1) if i in alpha]
        if any(_TOTAL.match(t) for t in texts) or (cols["balance"] is not None
                                                     and any(_TOTAL_FOR.match(t) for t in texts)):
            checked = [c for c in (cols["amount"], cols["debit"], cols["credit"]) if c in row.amounts]
            if checked:
                ties = all(row.amounts[c][0] == sums.get(c, 0) for c in checked)
                got = {"part": part_no, "found": "total_row", "lines": None, "running_breaks": None, "ties": ties}
                if not ties and unsure:
                    got.update({"ties": None, "reason": "lines_flagged"})
                out.append(got)
            continue
        amount: int | None = None
        if cols["amount"] in row.amounts:
            amount = row.amounts[cols["amount"]][0]
        elif cols["debit"] in row.amounts or cols["credit"] in row.amounts:
            amount = 0
            run.signed = True
            if cols["debit"] in row.amounts:
                amount -= row.amounts[cols["debit"]][0]
            if cols["credit"] in row.amounts:
                amount += row.amounts[cols["credit"]][0]
        for c in (cols["amount"], cols["debit"], cols["credit"]):
            if c in row.amounts:
                sums[c] = sums.get(c, 0) + row.amounts[c][0]
        if amount is not None:
            run.line(amount, bal)
    _flush(run, out)


def _flush(run: _Run, out: list[dict[str, object]]) -> None:
    got = run.result()
    if got and got["found"] == "running":
        out.append(got)


def _lines(parts: list[tuple[int, Part]], out: list[dict[str, object]],
           flagged: set[tuple[str, int]] | None = None) -> None:
    flagged = flagged or set()
    """Typed pages read as one run, so a statement that goes over a page break is one statement."""
    run: _Run | None = None
    for part_no, part in parts:
        for row in part.rows:
            if run is not None and (part.label, row.at) in flagged:
                run.unsure = True
            if not row.amounts:
                continue
            found = [row.amounts[c][0] for c in sorted(row.amounts)]
            text = row.cells[0]
            if _OPEN.search(text):
                run = _Run(part_no, "lines")
                run.opening = found[-1]
            elif _CLOSE.search(text):
                if run is not None:
                    run.closing = found[-1]
                    got = run.result()
                    if got:
                        out.append(got)
                run = None
            elif run is not None:
                run.line(found[0], found[1] if len(found) == 2 else None)


def statements(read: Read) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    flagged = {(lbl, r) for _, lbl, r, _ in read.flags}
    flag_cols: dict[tuple[str, int], set[int]] = {}
    for _, lbl, r, c in read.flags:
        flag_cols.setdefault((lbl, r), set()).add(c)
    lines: list[tuple[int, Part]] = []
    for k, part in enumerate(read.parts, start=1):
        if part.kind == "lines":
            lines.append((k, part))
        elif part.kind in ("grid", "sheet", "table"):
            _grid(part, k, out, flagged, flag_cols)
    if lines:
        _lines(lines, out, flagged)
    return out


__all__ = ["statements"]
