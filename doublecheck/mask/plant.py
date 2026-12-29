from __future__ import annotations

import csv
import io
import random
import re
from pathlib import Path
from typing import Final

from doublecheck.mask.pdfgen import scan_pdf, text_pdf
from doublecheck.mask.rules import NO_DIGITS, _kind_of, normalize

TYPES: Final = ("SSN", "ITIN", "EIN", "ROUTING", "CARD", "BANK", "LOAN")
PATHS: Final = ("pdf", "csv", "scan")
PER_FILE: Final = {"pdf": 25, "csv": 25, "scan": 30}
_LINES_PER_PAGE: Final = 40
_EIN_UNASSIGNED: Final = ("00", "07", "08", "09", "17", "18", "19", "28", "29", "49", "69", "70", "78", "79", "89", "96", "97")
_ABA_PREFIXES: Final = tuple(f"{n:02d}" for n in [*range(1, 13), *range(21, 33)])
_ITIN_LOW: Final = tuple(range(50, 66))
_ITIN_HIGH: Final = (*range(70, 89), *range(90, 93), *range(94, 100))
_STRIP: Final = re.compile(r"[\s\-‐-―−]")
LOOKALIKE_TYPES: Final = ("SSN", "EIN", "BANK")
_LETTER_FOR: Final = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}

_LABELLED: Final = {
    "SSN": ("Employee SSN {v}", "Social Security No. {v}"),
    "ITIN": ("Dependent ITIN {v}", "ITIN on file {v}"),
    "EIN": ("Payer EIN {v}", "Vendor TIN {v}"),
    "ROUTING": ("Routing Number {v}", "ABA {v} wire"),
    "CARD": ("Card number {v}", "Visa {v} purchase"),
    "BANK": ("Account Number: {v}", "Acct {v} transfer"),
    "LOAN": ("Loan No. {v} payment", "Mortgage # {v}"),
}
_PLAIN: Final = {
    "SSN": ("Worker {v} paid", "Ref {v} on file"),
    "ITIN": ("Dependent {v} listed", "Ref {v} noted"),
    "EIN": ("Payer {v} reported", "Vendor {v} filed"),
    "ROUTING": ("Wire via {v} sent", "Bank {v} cleared"),
    "CARD": ("POS purchase {v} approved", "Purchase {v} posted"),
    "BANK": ("Transfer to {v} completed", "Deposit to {v} posted"),
    "LOAN": ("Payment applied to {v} principal", "Note {v} paid"),
}
_COID: Final = "ACH DEBIT PAYROLL SVC CO ID:{v} PPD"
_FILLERS: Final = (
    "{m}/{d} DEPOSIT {a}",
    "{m}/{d} SERVICE FEE {a}",
    "Statement period {m}/01/2026 through {m}/28/2026",
    "Thank you for banking with us.",
    "Beginning balance {a}",
    "Ending balance {a}",
    "Questions? Visit a branch near you.",
)
_PAYEES: Final = ("Office Depot", "City Water", "Northside Rent", "Acme Supply", "Payroll Svc", "Fuel Stop")
_GL_ACCOUNTS: Final = ("Checking", "Rent", "Utilities", "Supplies", "Fuel")
_SHAPES: Final = ("for_review", "payroll", "gl")
_HEADERS: Final = {
    "for_review": ["Date", "Description", "Spent", "Received"],
    "payroll": ["Employee", "SSN", "Bank Routing Number", "Bank Account Number", "Gross Pay", "Net Pay", "Memo"],
    "gl": ["Date", "Transaction Type", "Num", "Name", "Memo/Description", "Account", "Split", "Amount"],
}


class _Plant:
    def __init__(self, kind: str, path: str, piece: str, digits: str, written: str, coid: bool) -> None:
        self.kind, self.path, self.piece = kind, path, piece
        self.digits, self.written, self.coid = digits, written, coid
        self.file = ""


def _num(rng: random.Random, n: int) -> str:
    return "".join(rng.choice("0123456789") for _ in range(n))


def aba_digit(body: str) -> str:
    d = [int(c) for c in body]
    return str(-(3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + d[2] + d[5]) % 10)


def luhn_digit(body: str) -> str:
    total = 0
    for i, c in enumerate(reversed(body)):
        n = int(c) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return str(-total % 10)


def _digits(rng: random.Random, kind: str) -> str:
    if kind == "SSN":
        area = rng.choice([a for a in range(1, 900) if a != 666])
        return f"{area:03d}00{rng.randint(1, 9999):04d}"
    if kind == "ITIN":
        middle = rng.choice(_ITIN_LOW if rng.random() < 1 / 3 else _ITIN_HIGH)
        return f"9{rng.randint(0, 99):02d}{middle:02d}{rng.randint(0, 9999):04d}"
    if kind == "EIN":
        return rng.choice(_EIN_UNASSIGNED) + _num(rng, 7)
    if kind == "ROUTING":
        body = rng.choice(_ABA_PREFIXES) + _num(rng, 6)
        return body + aba_digit(body)
    if kind == "CARD":
        body = rng.choice(("4" + _num(rng, 14), "5" + str(rng.randint(1, 5)) + _num(rng, 13), "3" + rng.choice("47") + _num(rng, 12)))
        return body + luhn_digit(body)
    n = rng.randint(8, 17) if kind == "BANK" else rng.randint(10, 14)
    return str(rng.randint(1, 9)) + _num(rng, n - 1)


def _clean(rng: random.Random, kind: str, d: str) -> str:
    if kind in ("SSN", "ITIN"):
        return f"{d[:3]}-{d[3:5]}-{d[5:]}"
    if kind == "EIN":
        return f"{d[:2]}-{d[2:]}"
    if kind == "CARD":
        groups = [d[:4], d[4:10], d[10:]] if len(d) == 15 else [d[i : i + 4] for i in range(0, 16, 4)]
        return rng.choice((" ", "-", "")).join(groups)
    return d


def _messy(rng: random.Random, d: str) -> str:
    if rng.random() < 0.25:
        return d
    cuts = sorted(rng.sample(range(1, len(d)), rng.randint(1, 3)))
    groups = [d[a:b] for a, b in zip([0, *cuts], [*cuts, len(d)])]
    return "".join(g + " " * rng.randint(1, 3) for g in groups[:-1]) + groups[-1]


def _lookalike(rng: random.Random, written: str) -> str:
    at = [i for i, c in enumerate(written) if c in _LETTER_FOR]
    out = list(written)
    for i in rng.sample(at, min(len(at), rng.randint(1, 3))):
        out[i] = _LETTER_FOR[out[i]]
    return "".join(out)


def _make(rng: random.Random, kind: str, path: str, piece: str) -> _Plant:
    d = _digits(rng, kind)
    if piece == "lookalike":
        return _Plant(kind, path, piece, d, _lookalike(rng, _clean(rng, kind, d)), coid=False)
    if kind == "EIN" and piece == "clean" and path != "scan" and rng.random() < 1 / 3:
        d = "1" + d
        return _Plant(kind, path, piece, d, d, coid=True)
    written = _clean(rng, kind, d) if piece == "clean" else _messy(rng, d)
    return _Plant(kind, path, piece, d, written, coid=False)


def _amount(rng: random.Random) -> str:
    return f"{rng.randint(1, 9999)}.{rng.randint(0, 99):02d}"


def _filler(rng: random.Random) -> str:
    m, d = f"{rng.randint(1, 12):02d}", f"{rng.randint(1, 28):02d}"
    return rng.choice(_FILLERS).format(m=m, d=d, a=_amount(rng))


def _line(rng: random.Random, p: _Plant) -> str:
    if p.coid:
        return _COID.format(v=p.written)
    table = _LABELLED if rng.random() < 0.5 else _PLAIN
    return rng.choice(table[p.kind]).format(v=p.written)


def _pdf_body(rng: random.Random, plants: list[_Plant]) -> list[str]:
    lines = ["Monthly statement, generated test file"]
    for p in plants:
        lines += [_line(rng, p), _filler(rng)]
    return ["\n".join(lines[i : i + _LINES_PER_PAGE]) for i in range(0, len(lines), _LINES_PER_PAGE)]


def _csv_rows(rng: random.Random, shape: str, plants: list[_Plant]) -> list[list[str]]:
    rows = [list(_HEADERS[shape])]
    for n, p in enumerate(plants, start=1):
        date = f"{rng.randint(1, 12):02d}/{rng.randint(1, 28):02d}/2026"
        if shape == "for_review":
            spent = _amount(rng) if rng.random() < 0.5 else ""
            rows.append([date, _line(rng, p), spent, "" if spent else _amount(rng)])
        elif shape == "payroll":
            row = [f"Employee {chr(65 + n // 26 % 26)}{chr(65 + n % 26)}", "", "", "", _amount(rng), _amount(rng), ""]
            col = {"SSN": 1, "ITIN": 1, "ROUTING": 2, "BANK": 3}.get(p.kind)
            if col is None or p.coid:
                row[6] = _line(rng, p)
            else:
                row[col] = p.written
            rows.append(row)
        else:
            rows.append(
                [date, "Expense", str(1000 + n), rng.choice(_PAYEES), _line(rng, p),
                 rng.choice(_GL_ACCOUNTS), "Checking", _amount(rng)]
            )
    return rows


def _csv_text(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerows(rows)
    return buf.getvalue()


def id_plant(kind: str) -> bool:
    return kind in NO_DIGITS


def no_digit_plant(kind: str, digits: str, written: str) -> bool:
    return id_plant(kind) or len(digits) == 9 or _kind_of(normalize(written)) in NO_DIGITS


def _collides(text: str, plants: list[_Plant]) -> _Plant | None:
    reduced = text
    for p in plants:
        reduced = reduced.replace(p.written, f"|{p.digits[-4:]}|", 1)
    flat = _STRIP.sub("", reduced)
    hit = next((p for p in plants if p.digits[:-4] in flat), None)
    if hit is not None:
        return hit
    for p in plants:
        if no_digit_plant(p.kind, p.digits, p.written):
            own = text.replace(p.written, "||", 1)
            for q in plants:
                if q is not p:
                    own = own.replace(q.written, f"|{q.digits[-4:]}|", 1)
            if p.digits[-4:] in _STRIP.sub("", own):
                return p
    return None


def _redraw(rng: random.Random, p: _Plant) -> None:
    fresh = _make(rng, p.kind, p.path, p.piece)
    while fresh.coid != p.coid:
        fresh = _make(rng, p.kind, p.path, p.piece)
    p.digits, p.written = fresh.digits, fresh.written


def _render(rng: random.Random, path: str, i: int, plants: list[_Plant]) -> tuple[str, bytes]:
    while True:
        if path in ("pdf", "scan"):
            pages = _pdf_body(rng, plants)
            name = f"pdf/statement-{i:03d}.pdf" if path == "pdf" else f"scan/scan-{i:03d}.pdf"
            if plants[0].piece == "lookalike":
                name = f"pdf/lookalike-{i:03d}.pdf"
            text = "\n".join(pages)
        else:
            shape = _SHAPES[(i - 1) % 3]
            name, text = f"csv/{shape}-{i:03d}.csv", _csv_text(_csv_rows(rng, shape, plants))
            if plants[0].piece == "lookalike":
                name = f"csv/lookalike-{shape}-{i:03d}.csv"
        bad = _collides(text, plants)
        if bad is None:
            if path == "scan":
                return name, scan_pdf(pages)
            return name, text_pdf(pages) if path == "pdf" else text.encode("utf-8")
        _redraw(rng, bad)


def _round_robin(plants: list[_Plant]) -> list[_Plant]:
    by_kind = {k: [p for p in plants if p.kind == k] for k in TYPES}
    out: list[_Plant] = []
    while any(by_kind.values()):
        for k in TYPES:
            if by_kind[k]:
                out.append(by_kind[k].pop(0))
    return out


def plant(seed: int, out: Path, per_cell: int = 300, lookalike: int = 0) -> dict[str, object]:
    out = Path(out)
    files_dir = out / "files"
    if files_dir.exists() and any(files_dir.rglob("*")):
        raise FileExistsError("the plant folder must be absent or empty")
    rng = random.Random(seed)
    key: list[list[str]] = []
    counts: dict[str, int] = {}
    file_counts: dict[str, int] = {}
    for path in PATHS:
        plants = [_make(rng, k, path, "clean") for k in TYPES for _ in range(per_cell)]
        if path != "scan":
            half = per_cell // 2 if path == "pdf" else per_cell - per_cell // 2
            plants += [_make(rng, k, path, "messy") for k in TYPES for _ in range(half)]
        rng.shuffle(plants)
        plants = _round_robin(plants)
        size = PER_FILE[path]
        chunks = [plants[i : i + size] for i in range(0, len(plants), size)]
        file_counts[path] = len(chunks)
        for i, chunk in enumerate(chunks, start=1):
            name, data = _render(rng, path, i, chunk)
            target = files_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            for p in chunk:
                cell_path = "text" if p.piece == "messy" else path
                key.append([name, p.kind, cell_path, p.piece, p.written])
                cell = f"{p.kind}/{cell_path}/{p.piece}"
                counts[cell] = counts.get(cell, 0) + 1
    if lookalike:
        rng = random.Random(f"{seed}:lookalike")
        for path in ("pdf", "csv"):
            plants = [_make(rng, k, path, "lookalike") for k in LOOKALIKE_TYPES for _ in range(lookalike)]
            rng.shuffle(plants)
            plants = _round_robin(plants)
            size = PER_FILE[path]
            chunks = [plants[i : i + size] for i in range(0, len(plants), size)]
            file_counts[f"lookalike-{path}"] = len(chunks)
            for i, chunk in enumerate(chunks, start=1):
                name, data = _render(rng, path, i, chunk)
                target = files_dir / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                for p in chunk:
                    key.append([name, p.kind, "text", "lookalike", p.written])
                    cell = f"{p.kind}/text/lookalike"
                    counts[cell] = counts.get(cell, 0) + 1
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows([["file", "type", "path", "slice", "value"], *key])
    (out / "key.csv").write_text(buf.getvalue(), encoding="utf-8", newline="")
    return {"plants": len(key), "files": file_counts, "cells": dict(sorted(counts.items()))}


__all__ = ["PATHS", "PER_FILE", "TYPES", "aba_digit", "luhn_digit", "plant"]
