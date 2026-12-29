from __future__ import annotations

import difflib
import re
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.ocrtrial.amounts import strict, tokens

PAGE_SHARE: Final = 1 / 20
NEAR: Final = 30.0
REFUSE: Final = {
    "S1": "This page was scanned under 300 dpi, so it is too blurred to read safely; please rescan it at 300 dpi.",
    "S2": "The two readers disagree on too many numbers on this page, so a person must read it.",
    "S3": "This statement page does not add up as read (a balance does not follow from the line above), so a person "
          "must check it.",
    "S4": "A reader failed on this page, so it was not read; a person must read it.",
}


@dataclass
class Num:
    text: str
    value: int | None
    cx: float | None
    cy: float | None
    h: float
    line: int


@dataclass
class Mark:
    mark: str
    readings: list[str | None]
    value: int | None
    cy: float | None = None
    cx: float | None = None


@dataclass
class PageResult:
    status: str
    code: str | None
    marks: list[Mark] = field(default_factory=list)
    text: str = ""
    tie: str = "not a statement"


def numbers(items: list[dict[str, object]]) -> list[Num]:
    out: list[Num] = []
    for i, it in enumerate(items):
        toks = [t for t, opt in tokens(str(it["text"])) if not opt]
        box = it.get("box")
        for t in toks:
            if box is not None and len(toks) == 1:
                x0, y0, x1, y1 = (float(v) for v in box)
                out.append(Num(t, strict(t), (x0 + x1) / 2, (y0 + y1) / 2, y1 - y0, i))
            else:
                out.append(Num(t, strict(t), None, None, 0.0, i))
    return out


def _order(ns: list[Num]) -> list[Num]:
    if all(n.cy is not None for n in ns):
        return sorted(ns, key=lambda n: (round(n.cy / 25), n.cx))
    return ns


def _match_boxes(a: list[Num], b: list[Num], scale: float) -> list[tuple[Num | None, Num | None]]:
    pairs: list[tuple[Num | None, Num | None]] = []
    used: set[int] = set()
    for na in a:
        best, bd = None, None
        for j, nb in enumerate(b):
            if j in used:
                continue
            dy = abs(na.cy - nb.cy)
            dx = abs(na.cx - nb.cx)
            if dy <= max(na.h, nb.h, 1.0) * 0.6 and dx <= NEAR * scale * 4 and (bd is None or dx + dy < bd):
                best, bd = j, dx + dy
        if best is None:
            pairs.append((na, None))
        else:
            used.add(best)
            pairs.append((na, b[best]))
    pairs += [(None, nb) for j, nb in enumerate(b) if j not in used]
    return pairs


def _match_order(a: list[Num], b: list[Num]) -> list[tuple[Num | None, Num | None]]:
    sa, sb = [n.text for n in a], [n.text for n in b]
    sm = difflib.SequenceMatcher(a=sa, b=sb, autojunk=False)
    pairs: list[tuple[Num | None, Num | None]] = []
    for op, i0, i1, j0, j1 in sm.get_opcodes():
        if op == "equal" or (op == "replace" and i1 - i0 == j1 - j0):
            pairs += list(zip(a[i0:i1], b[j0:j1]))
        else:
            pairs += [(x, None) for x in a[i0:i1]] + [(None, y) for y in b[j0:j1]]
    return pairs


def compare(readings: list[list[dict[str, object]]], scale: float = 1.0) -> list[Mark]:
    nums = [_order(numbers(r)) for r in readings]
    boxed = all(n.cy is not None for ns in nums for n in ns)
    groups: list[list[Num | None]] = [[n] for n in nums[0]]
    for k in range(1, len(nums)):
        frame = [g[0] if g[0] is not None else next((x for x in g if x is not None), None) for g in groups]
        present = [f for f in frame if f is not None]
        pairs = _match_boxes(present, nums[k], scale) if boxed else _match_order(present, nums[k])
        index = {id(f): i for i, f in enumerate(frame) if f is not None}
        new: list[list[Num | None]] = []
        for a, b in pairs:
            if a is not None:
                groups[index[id(a)]].append(b)
            else:
                new.append([None] * k + [b])
        groups += new
    marks = []
    for g in groups:
        g = g + [None] * (len(nums) - len(g))
        vals = [n.value if n is not None else None for n in g]
        texts = [n.text if n is not None else None for n in g]
        first = next(n for n in g if n is not None)
        if all(n is not None for n in g) and len(set(vals)) == 1 and vals[0] is not None:
            m = Mark("agreed", texts, vals[0], first.cy, first.cx)
        elif all(n is not None for n in g) and all(v is None for v in vals) and \
                len({re.sub(r"\D", "", t or "") for t in texts}) == 1:
            m = Mark("agreed", texts, None, first.cy, first.cx)
        elif all(n is not None for n in g):
            m = Mark("disagreed", texts, None, first.cy, first.cx)
        else:
            m = Mark("unread", texts, None, first.cy, first.cx)
        marks.append(m)
    if boxed:
        marks.sort(key=lambda m: (round((m.cy or 0) / 25), m.cx or 0))
    return marks


def rows(marks: list[Mark], scale: float = 1.0) -> list[list[Mark]]:
    pts = [m for m in marks if m.cy is not None and m.cx is not None]
    slopes = sorted((b.cy - a.cy) / (b.cx - a.cx) for i, a in enumerate(pts) for b in pts[i + 1:]
                    if abs(b.cx - a.cx) > 300 * scale and abs(b.cy - a.cy) < 90 * scale)
    slope = slopes[len(slopes) // 2] if slopes else 0.0
    keyed = sorted(pts, key=lambda m: m.cy - slope * m.cx)
    out: list[list[Mark]] = []
    last = None
    for m in keyed:
        y = m.cy - slope * m.cx
        if last is None or y - last > 30 * scale:
            out.append([])
        out[-1].append(m)
        last = y
    return [sorted(r, key=lambda m: m.cx or 0) for r in out]


def tie(marks: list[Mark], scale: float = 1.0) -> str:
    if any(m.cy is None for m in marks):
        return "not a statement"
    seq = rows(marks, scale)
    held = broke = 0
    for prev, row in zip(seq, seq[1:]):
        if len(row) < 2:
            continue
        bal_prev, line, bal = prev[-1], row[-2], row[-1]
        if None in (bal_prev.value, line.value, bal.value):
            continue
        if bal_prev.value + line.value == bal.value:
            held += 1
        else:
            broke += 1
    if held >= 1 and held + broke >= 3:
        return "ties" if broke == 0 and held >= 3 and \
            not any(m.mark != "agreed" for r in seq for m in r if len(r) >= 2) else "does not tie"
    if broke >= 5:
        return "cannot check"
    return "not a statement"


def judge_page(readings: list[list[dict[str, object]]], dpi: float, scale: float = 1.0) -> PageResult:
    if round(dpi) < 300:
        return PageResult("refused", "S1")
    marks = compare(readings, scale)
    bad = sum(1 for m in marks if m.mark != "agreed")
    if marks and bad > PAGE_SHARE * len(marks):
        return PageResult("refused", "S2", marks)
    t = tie(marks, scale)
    if t in ("does not tie", "cannot check"):
        return PageResult("refused", "S3", marks, tie=t)
    return PageResult("read", None, marks, text_of(readings[0], marks), t)


def text_of(items: list[dict[str, object]], marks: list[Mark]) -> str:
    flagged: dict[str, list[Mark]] = {}
    for m in marks:
        if m.mark != "agreed" and m.readings[0] is not None:
            flagged.setdefault(m.readings[0], []).append(m)
    lines: list[str] = []
    for it in items:
        s = str(it["text"])
        for t in list(flagged):
            if t in s and flagged[t]:
                m = flagged[t].pop(0)
                s = s.replace(t, "{?" + "|".join(r or "" for r in m.readings) + "?}", 1)
        lines.append(s)
    extra = [m for m in marks if m.mark != "agreed" and m.readings[0] is None]
    if extra:
        lines.append("Numbers only another reader printed: " +
                     " ".join("{?|" + "|".join(r or "" for r in m.readings[1:]) + "?}" for m in extra))
    return "\n".join(lines) + "\n"


def pages_of(queue: list[dict[str, object]]) -> list[tuple[dict[str, object], list[dict[str, object]]]]:
    groups: dict[tuple[str, object], list[dict[str, object]]] = {}
    for e in queue:
        groups.setdefault((str(e["source_sha256"]), e["page"]), []).append(e)
    out = []
    for es in groups.values():
        es.sort(key=lambda s: int(s.get("k") or s.get("picture") or 1))
        out.append((es[0], es))
    return out


def read_strips(engs: list[object], arrs: list[object]) -> list[list[dict[str, object]]]:
    readings: list[list[dict[str, object]]] = [[] for _ in engs]
    top = 0.0
    for arr in arrs:
        for i, eng in enumerate(engs):
            for it in eng.read(arr)[0]:
                box = it.get("box")
                if box is not None:
                    x0, y0, x1, y1 = box
                    it = {**it, "box": [x0, y0 + top, x1, y1 + top]}
                readings[i].append(it)
        top += float(arr.shape[0])
    return readings


def read_queue(work: Path, readers: list[str]) -> list[str]:
    from doublecheck.ocrtrial.readrun import load_rgb, picture_dpi
    from doublecheck.reader.scan import engines

    work = Path(work)
    qd = work / "scan-queue"
    queue = json.loads((qd / "queue.json").read_text(encoding="utf-8"))
    out_dir = work / "scan-text"
    if (work / "scan-read.json").exists():
        raise FileExistsError("the scan record already exists; a work folder is read once")
    engines.no_network()
    engs = [engines.engine(r) for r in readers]
    out_dir.mkdir(exist_ok=True)
    record, refused = [], []
    for e, strips in pages_of(queue):
        dpis = [float(s.get("dpi") or picture_dpi(qd / str(s["png"]))) for s in strips]
        dpi = min(dpis)
        t0 = time.perf_counter()
        res: PageResult
        if round(dpi) < 300:
            res = PageResult("refused", "S1")
        else:
            try:
                readings = read_strips(engs, [load_rgb(qd / str(s["png"])) for s in strips])
            except Exception:
                readings = None
            res = PageResult("refused", "S4") if readings is None else judge_page(readings, dpi, dpi / 300)
        name = f"{e['source_sha256']}-p{e['page']}"
        if res.status == "read":
            (out_dir / f"{name}.txt").write_text(res.text, encoding="utf-8", newline="\n")
            with (out_dir / f"{name}.marks.jsonl").open("w", encoding="utf-8", newline="\n") as f:
                for m in res.marks:
                    f.write(json.dumps({"mark": m.mark, "readings": m.readings, "readers": readers}) + "\n")
        else:
            refused.append({"source_sha256": e["source_sha256"], "page": e["page"], "code": res.code,
                            "why": REFUSE[str(res.code)]})
        c = {k: sum(1 for m in res.marks if m.mark == k) for k in ("agreed", "disagreed", "unread")}
        record.append({"source_sha256": e["source_sha256"], "page": e["page"], "status": res.status,
                       "code": res.code, "tie": res.tie, **c, "seconds": round(time.perf_counter() - t0, 2)})
    (work / "scan-refused.json").write_text(json.dumps(refused, indent=1) + "\n", encoding="utf-8", newline="\n")
    (work / "scan-read.json").write_text(json.dumps({"readers": readers, "pages": record}, indent=1) + "\n",
                                         encoding="utf-8", newline="\n")
    n_read = sum(1 for r in record if r["status"] == "read")
    return [f"SCAN: {len(record)} pages, {n_read} read, {len(refused)} to a person "
            f"({', '.join(f'{c} {sum(1 for r in refused if r['code'] == c)}' for c in REFUSE)})"]


__all__ = ["PAGE_SHARE", "REFUSE", "Mark", "PageResult", "compare", "judge_page", "read_queue", "text_of", "tie"]
