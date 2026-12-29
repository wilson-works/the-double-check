from __future__ import annotations

import re
from typing import Any

from doublecheck.app.vault import Vault
from doublecheck.app.vault_words import two_decimals


def _cents(text: str) -> int | None:
    digits = re.sub(r"[^\d.]", "", str(text))
    try:
        return int(round(float(digits) * 100)) if digits else None
    except ValueError:
        return None


def _shifts(run: dict[str, Any]) -> dict[int, int]:
    return {p["n"]: 1 for p in run.get("pages", []) if isinstance(p.get("n"), int)
            and p.get("lines") and str(p["lines"][0]).startswith("[page ")}


def _fixes(vault: Vault, sha: str, run: dict[str, Any]) -> dict[tuple[int, int], list[tuple[str, str]]]:
    pages = {p["n"]: p for p in run.get("pages", []) if isinstance(p.get("n"), int)}
    got: dict[tuple[int, int], list[tuple[str, str]]] = {}
    for e in vault.effective(vault.history(sha)):
        if e.get("op") != "fix_amount" or e.get("page") not in pages or not isinstance(e.get("line"), int):
            continue
        lines = pages[e["page"]].get("lines", [])
        if 0 <= e["line"] < len(lines) and isinstance(e.get("start"), int) and isinstance(e.get("end"), int):
            got.setdefault((e["page"], e["line"]), []).append((two_decimals(str(e["value"])),
                                                                lines[e["line"]][e["start"]:e["end"]]))
    return got


def _unfixed(copy: str, fixes: dict[tuple[int, int], list[tuple[str, str]]], shifts: dict[int, int]) -> str:
    out, page, k = [], 0, -1
    for line in copy.split("\n"):
        m = re.fullmatch(r"\[page (\d+)\]", line)
        if m:
            page, k = int(m.group(1)), -1
            out.append(line)
            continue
        k += 1
        for value, first in fixes.get((page, k + shifts.get(page, 0)), []):
            line = line.replace(value, first, 1)
        out.append(line)
    return "\n".join(out)


def doc_map(vault: Vault, sha: str) -> dict[str, Any] | None:
    run = vault.run(sha)
    if not run or run.get("state") != "done" or not run.get("pages"):
        return None
    from doublecheck.app import adapter, outbox, source_map

    copy = outbox.without_second_readings(vault.sent_text(sha))[0]
    rows = adapter.copy_rows(copy)
    placed = source_map.rows_map(vault.original(sha), run, copy, rows, sha)
    shifts = _shifts(run)
    for spot, row in zip(placed["rows"], rows):
        spot["copy_page"] = int(row["page"])
        spot["copy_line"] = int(row["line"]) + shifts.get(int(row["page"]), 0)
    fixes = _fixes(vault, sha, run)
    changed = [(spot, fixes[(spot["copy_page"], spot["copy_line"])]) for spot, row in zip(placed["rows"], rows)
               if (spot["copy_page"], spot["copy_line"]) in fixes
               and any(_cents(value) == _cents(str(row["amount"])) and _cents(value) != _cents(first)
                       for value, first in fixes[(spot["copy_page"], spot["copy_line"])])]
    if changed:
        before = _unfixed(copy, fixes, shifts)
        first_rows = adapter.copy_rows(before)
        first = source_map.rows_map(vault.original(sha), run, before, first_rows, sha)
        by_key = {(int(r["page"]), int(r["line"]) + shifts.get(int(r["page"]), 0)): s for s, r in zip(first["rows"], first_rows)}
        for spot, _ in changed:
            was = by_key.get((spot["copy_page"], spot["copy_line"])) or {}
            spot["changed"] = True
            spot["original"] = was.get("amount") or {"why": was.get("why") or source_map.NOT_FOUND}
    return placed


__all__ = ["doc_map"]
