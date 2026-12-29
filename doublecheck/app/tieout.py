from __future__ import annotations

import csv
import io
import re
from typing import Any

from doublecheck.app.source_map import _DIGITS, _blocks

OPENING = re.compile(r"\b(?:beginning|opening|previous|starting|prior)\s+balance\b", re.I)
CLOSING = re.compile(r"\b(?:ending|closing|new)\s+balance\b", re.I)
NOT_FOUND = "no {} balance line in the copy"
TWO = "more than one {} balance in the copy, with different figures"


def _signed(line: str, label: re.Pattern[str]) -> int | None:
    at = label.search(line)
    m = _DIGITS.search(line, at.end()) if at else None
    if m is None:
        return None
    cents = int(round(float(m.group().replace(",", "")) * 100))
    before, after = line[:m.start()].rstrip("$ "), line[m.end():]
    return -cents if before.endswith(("-", "(")) or after.startswith(")") else cents


def _balance(blocks: dict[int, list[str]], label: re.Pattern[str]) -> tuple[list[tuple[int, int, int]], set[int]]:
    hits = [(cents, n, k) for n, lines in sorted(blocks.items()) for k, line in enumerate(lines)
            if label.search(line) and (cents := _signed(line, label)) is not None]
    return hits, {c for c, _, _ in hits}


def tie_out(copy: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    blocks = _blocks(copy)
    total = sum(int(round(float(str(r["amount"])) * 100)) for r in rows)
    out: dict[str, Any] = {"rows": len(rows), "rows_total": total, "opening": None, "closing": None, "ties": None, "why": []}
    for key, label in (("opening", OPENING), ("closing", CLOSING)):
        hits, figures = _balance(blocks, label)
        if not hits:
            out["why"].append(NOT_FOUND.format(key))
        elif len(figures) > 1:
            out["why"].append(TWO.format(key))
        else:
            first = hits[0] if key == "opening" else hits[-1]
            out[key] = {"amount": first[0], "copy_page": first[1], "line": first[2]}
    if out["opening"] and out["closing"]:
        out["difference"] = out["closing"]["amount"] - out["opening"]["amount"] - total
        out["ties"] = out["difference"] == 0
    return out


def _money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def csv_bytes(t: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["item", "amount", "copy_page", "line"])
    for key in ("opening", "closing"):
        b = t[key]
        w.writerow([f"{key} balance", _money(b["amount"]) if b else "", b["copy_page"] if b else "", b["line"] if b else ""])
    w.writerow(["rows total", _money(t["rows_total"]), "", ""])
    w.writerow(["difference", _money(t["difference"]) if "difference" in t else "", "", ""])
    return buf.getvalue().encode("utf-8")


def counts(t: dict[str, Any]) -> dict[str, Any]:
    return {"opening_found": t["opening"] is not None, "closing_found": t["closing"] is not None, "ties": t["ties"],
            "why": list(t["why"])}


__all__ = ["counts", "csv_bytes", "tie_out"]
