from __future__ import annotations

import re
from typing import Any, Final

from doublecheck.mask import rules

_EMAIL: Final = re.compile(r"[^\s,;:<>()\"]+@[^\s,;:<>()\"]*[^\s,;:<>()\".]")
_PHONE: Final = re.compile(r"(?<!\d)(?:\+?1[-. ]?)?(?:\(\d{3}\) ?|\d{3}[-. ])\d{3}[-. ]\d{4}(?!\d)")
_LONG: Final = re.compile(r"(?<![\w])\d(?:[-.]?\d){6,}(?![\w])")
_MIXED: Final = re.compile(r"(?<![\w-])(?=[\w-]*\d{5})(?=[\w-]*[A-Za-z])[\w-]{8,}(?![\w-])")
_CENTS: Final = re.compile(r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d{1,9})\.\d{2}(?![\w]|[.-]\d)")
_TOKEN: Final = re.compile(r"\[[^\[\]\n]{1,40}\]")


def _bare(line: str, more: list[tuple[int, int]]) -> str:
    keep = rules.walls(line, phones=False) + [m.span() for p in (_TOKEN, _CENTS) for m in p.finditer(line)] + more
    return "".join(" " if any(a <= i < b for a, b in keep) else c for i, c in enumerate(line))


def spans(line: str) -> list[tuple[int, int, str, str]]:
    got: list[tuple[int, int, str, str]] = [(m.start(), m.end(), "EMAIL", "[ID_EMAIL-]") for m in _EMAIL.finditer(line)
                                            if "." in m.group().split("@", 1)[1]]
    bare = _bare(line, [(a, b) for a, b, _, _ in got])
    for pattern, kind in ((_PHONE, "PHONE"), (_MIXED, "ACCOUNT"), (_LONG, "ACCOUNT")):
        for m in pattern.finditer(bare):
            if not any(a < m.end() and m.start() < b for a, b, _, _ in got):
                got.append((m.start(), m.end(), kind, "[ID_PHONE-]" if kind == "PHONE" else "[NUM-]"))
    return sorted(got)


def left(text: str) -> int:
    return sum(len(spans(line)) + sum(rules.mask_text(_bare(line, []))[1].values()) for line in text.splitlines())


def _masked(line: str) -> tuple[str, list[tuple[int, int, str, str]]]:
    found = spans(line)
    for a, b, _, token in reversed(found):
        line = line[:a] + token + line[b:]
    return line, found


def mask(result: dict[str, Any], identity: Any = None) -> int:
    count = 0
    for page in result.get("pages") or []:
        for i, line in enumerate(page.get("lines") or []):
            new, found = _masked(line)
            if not found:
                continue
            count += len(found)
            page["lines"][i] = new
            marks, moved = [], 0
            for a, b, kind, token in found:
                marks.append({"line": i, "start": a + moved, "end": a + moved + len(token), "kind": kind, "rule": "last-look"})
                moved += len(token) - (b - a)
            for k in page.get("masks") or []:
                if k.get("line") != i:
                    marks.append(k)
                elif not any(a < k["end"] and k["start"] < b for a, b, _, _ in found):
                    by = sum(len(t) - (b - a) for a, b, _, t in found if b <= k["start"])
                    marks.append({**k, "start": k["start"] + by, "end": k["end"] + by})
            page["masks"] = sorted(marks, key=lambda k: (k["line"], k["start"]))
            for row in page.get("rows") or []:
                if row.get("line") == i and isinstance(row.get("description"), str):
                    row["description"] = _masked(row["description"])[0]
            if identity is not None:
                page["held"] = [h for h in page.get("held") or [] if h.get("line") != i or not h.get("identity") or identity.survivors(new)]
    return count
