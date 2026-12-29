from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Final

from doublecheck.ocrtrial.amounts import strict

MATCH: Final = 0.55
LAYOUT_SHARE: Final = 0.5
WHY: Final = {
    "differ": "the two readers print this figure differently",
    "missing": "one reader saw no figure here",
    "noline": "one reader did not see this line at all",
    "sum": "this line does not add up with the line above",
    "unproved": "one reader only, and the statement's own sum does not prove this figure",
}


@dataclass
class Fig:
    text: str
    value: int | None
    box: tuple[float, float, float, float] | None = None
    orig: str = ""

    def __post_init__(self) -> None:
        self.orig = self.orig or self.text


@dataclass
class Row:
    n: int
    text: str
    figs: list[Fig]
    box: tuple[float, float, float, float] | None
    other: list[Fig] | None = None
    other_text: str | None = None
    line_no: int = -1
    line_nos: list[int] = field(default_factory=list)
    status: str = "kept"
    held: list[tuple[int, str]] = field(default_factory=list)
    proved: bool = False
    second: str = ""
    typed: dict[int, int] = field(default_factory=dict)
    id_unsure: set[int] = field(default_factory=set)


def _value(t: str) -> int | None:
    whole = re.sub(r"[^\d.,]", "", t).split(".")[0]
    if "," not in whole and len(whole) >= 7:
        return None
    return strict(t)


_BARE_RUN = re.compile(r"(?<![\d,.])\d+(?:[ \-]\d+)*(?![\d,]|\.\d)")


def figs_of(text: str) -> list[Fig]:
    return [f for _a, f in figs_at(text)]


def figs_at(text: str) -> list[tuple[int, Fig]]:
    from doublecheck.ocrtrial.amounts import TOKEN

    runs = [m.span() for m in _BARE_RUN.finditer(text) if sum(c.isdigit() for c in m.group()) >= 7]
    out = []
    for m in TOKEN.finditer(text):
        if m.group("date"):
            continue
        t, at = m.group(0), m.start()
        if t.startswith("-") and at > 0 and text[at - 1].isalnum():
            t, at = t[1:], at + 1
        in_run = any(a <= at and m.end() <= b for a, b in runs)
        if t.isdigit() and len(t) <= 4 and not in_run:
            continue
        out.append((at, Fig(t, None if in_run else _value(t))))
    return out


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def _segments(items: list[dict[str, object]]) -> list[list[tuple]]:
    segs: list[list[tuple]] = []
    for it in items:
        if it.get("box") is None or not str(it.get("text", "")).strip():
            continue
        x0, y0, x1, y1 = (float(v) for v in it["box"])
        c = ((x0 + x1) / 2, (y0 + y1) / 2, y1 - y0, (x0, y0, x1, y1), it)
        if segs and segs[-1][-1][3][1] == y0 and segs[-1][-1][3][3] == y1 and x0 >= segs[-1][-1][3][0]:
            segs[-1].append(c)
        else:
            segs.append([c])
    return segs


def _centre(s: list[tuple]) -> tuple:
    x0, y0 = min(c[3][0] for c in s), min(c[3][1] for c in s)
    x1, y1 = max(c[3][2] for c in s), max(c[3][3] for c in s)
    return ((x0 + x1) / 2, (y0 + y1) / 2, y1 - y0)


def _slope(cs: list[tuple]) -> float:
    if not cs:
        return 0.0
    hs = sorted(c[2] for c in cs)
    h = max(hs[len(hs) // 2], 8.0)
    xs = sorted(cs, key=lambda c: c[1])
    slopes = sorted((b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(xs) for b in xs[i + 1: i + 60]
                    if abs(b[0] - a[0]) > 6 * h and abs(b[1] - a[1]) < 0.6 * h)
    s = slopes[len(slopes) // 2] if slopes else 0.0
    return s if abs(s) <= 0.2 else 0.0


def _local_slopes(cs: list[tuple]) -> list[float]:
    if not cs:
        return []
    hs = sorted(c[2] for c in cs)
    h = max(hs[len(hs) // 2], 8.0)
    xs = sorted(cs, key=lambda c: c[1])
    pairs = [((a[1] + b[1]) / 2, (b[1] - a[1]) / (b[0] - a[0])) for i, a in enumerate(xs) for b in xs[i + 1: i + 60]
             if abs(b[0] - a[0]) > 6 * h and abs(b[1] - a[1]) < 0.6 * h]
    page = _slope(cs)
    out = []
    for c in cs:
        near = sorted(s for y, s in pairs if abs(y - c[1]) < 10 * h)
        s = near[len(near) // 2] if len(near) >= 3 else page
        out.append(s if abs(s) <= 0.2 else page)
    return out


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) / max(1.0, min(a[1] - a[0], b[1] - b[0]))


def frame_rows(items: list[dict[str, object]]) -> list[Row]:
    segs = _segments(items)
    if not segs:
        return []
    cen = [_centre(s) for s in segs]
    slopes = _local_slopes(cen)
    span = [(min(c[3][0] for c in s), min(c[3][1] for c in s), max(c[3][2] for c in s), max(c[3][3] for c in s))
            for s in segs]
    order = sorted(range(len(segs)), key=lambda i: span[i][0])
    chains: list[list[int]] = []
    for i in order:
        x0, y0, _x1, y1 = span[i]
        best, score = None, 0.5
        for k, ch in enumerate(chains):
            j = ch[-1]
            last = span[j]
            if last[2] > x0 + 0.5 * (y1 - y0):
                continue
            dy = slopes[j] * (cen[i][0] - cen[j][0])
            ov = _overlap((y0, y1), (last[1] + dy, last[3] + dy))
            if ov >= score:
                best, score = k, ov
        if best is None:
            chains.append([i])
        else:
            chains[best].append(i)
    chains.sort(key=lambda ch: min(span[i][1] for i in ch) + min(span[i][3] for i in ch))
    groups = [[c for i in ch for c in segs[i]] for ch in chains]
    rows: list[Row] = []
    n = 0
    for g in groups:
        g.sort(key=lambda c: c[0])
        text = " ".join(str(c[4]["text"]) for c in g)
        starts, pos = [], 0
        for c in g:
            starts.append(pos)
            pos += len(str(c[4]["text"])) + 1
        figs: list[Fig] = []
        for at, f in figs_at(text):
            k = max(i for i, s in enumerate(starts) if s <= at)
            f.box = g[k][3]
            figs.append(f)
        box = (min(c[3][0] for c in g), min(c[3][1] for c in g), max(c[3][2] for c in g), max(c[3][3] for c in g))
        if figs:
            n += 1
        rows.append(Row(n if figs else 0, text, figs, box))
    return rows


def _toks(s: str) -> list[str]:
    return [t for t in re.split(r"\s+", s.lower().strip()) if t]


def _contig(a: list[int | None], b: list[int | None]) -> bool:
    return any(b[s:s + len(a)] == a for s in range(len(b) - len(a) + 1))


def match(rows: list[Row], lines: list[str]) -> dict[int, int]:
    from collections import Counter

    fr = [i for i, r in enumerate(rows) if r.figs]
    ml = [j for j, ln in enumerate(lines) if figs_of(ln)]
    rt = {i: Counter(_toks(rows[i].text)) for i in fr}
    cands = []
    for jj, j in enumerate(ml):
        lt = Counter(_toks(lines[j]))
        n = sum(lt.values())
        if n < 2:
            continue
        lf = figs_of(lines[j])
        figtoks = {f.text.lower() for f in lf}
        lv = [f.value for f in lf if f.value is not None]
        for ii, i in enumerate(fr):
            shared = rt[i] & lt
            k = sum(shared.values())
            words = sum(v for t, v in shared.items() if t not in figtoks)
            c = k / n
            ok = c >= MATCH and k >= 2 and words >= 1
            rv = [f.value for f in rows[i].figs if f.value is not None]
            if not ok and len(rv) >= 2 and len(rv) == len(rows[i].figs) and _contig(rv, lv):
                ok, c, k = True, len(rv) / max(1, len(lv)), len(rv)
            if ok:
                cands.append((-c, -k, abs(ii / max(1, len(fr)) - jj / max(1, len(ml))), i, j))
    cands.sort()
    out: dict[int, list[int]] = {}
    used: set[int] = set()
    for _c, _k, _d, i, j in cands:
        if i in out or j in used:
            continue
        out[i] = [j]
        used.add(j)
    def amounts(fs: list[Fig]) -> list[int]:
        return [f.value for f in fs if f.value is not None]

    line_amts = {j: [f.value for f in figs_of(lines[j]) if f.value is not None] for j in range(len(lines))}
    row_amts = {i: [f.value for f in rows[i].figs if f.value is not None] for i in fr}
    for i in fr:
        rv = row_amts[i]
        if i in out or not rv or len(rv) != len(rows[i].figs):
            continue
        js1 = []
        for v in rv:
            on_lines = [j for j, lv in line_amts.items() if v in lv]
            on_rows = sum(lv.count(v) for lv in row_amts.values())
            if len(on_lines) == 1 and on_rows == 1 and on_lines[0] not in used and line_amts[on_lines[0]] == [v] \
                    and on_lines[0] not in js1:
                js1.append(on_lines[0])
        if len(js1) == len(rv):
            out[i] = js1
            used.update(js1)
            continue
        if len(rv) == 1:
            continue
        for j0 in range(len(lines)):
            got, js, j = [], [], j0
            while j < len(lines) and len(got) < len(rv):
                if j in used:
                    break
                if line_amts[j]:
                    got += line_amts[j]
                    js.append(j)
                elif js:
                    j += 1
                    continue
                else:
                    break
                j += 1
            if got == rv and js:
                out[i] = js
                used.update(js)
                break
    for _c, _k, _d, i, j in cands:
        if j in used or i not in out:
            continue
        left = amounts(rows[i].figs)
        for jj in out[i]:
            for v in amounts(figs_of(lines[jj])):
                if v in left:
                    left.remove(v)
        new = amounts(figs_of(lines[j]))
        if new and all(left.count(v) >= new.count(v) for v in set(new)):
            out[i] = sorted(out[i] + [j])
            used.add(j)
    return out


def align(rows: list[Row], lines: list[str]) -> list[tuple[int | None, int | None]]:
    a = [_norm(r.text) for r in rows]
    b = [_norm(x) for x in lines]
    n, m = len(a), len(b)
    sim = [[0.0] * m for _ in range(n)]
    for i in range(n):
        for j in range(max(0, i - 40), min(m, i + 40)) if abs(n - m) < 30 else range(m):
            sim[i][j] = difflib.SequenceMatcher(None, a[i], b[j], autojunk=False).ratio()
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if i == 0 and j == 0:
                continue
            opts = []
            if i and j and sim[i - 1][j - 1] >= MATCH:
                opts.append((best[i - 1][j - 1] + sim[i - 1][j - 1], 0))
            if i:
                opts.append((best[i - 1][j], 1))
            if j:
                opts.append((best[i][j - 1], 2))
            best[i][j], back[i][j] = max(opts)
    out: list[tuple[int | None, int | None]] = []
    i, j = n, m
    while i or j:
        k = back[i][j]
        if k == 0:
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif k == 1:
            out.append((i - 1, None))
            i -= 1
        else:
            out.append((None, j - 1))
            j -= 1
    return out[::-1]


def _same(a: Fig, b: Fig) -> bool:
    if a.value is not None or b.value is not None:
        return a.value is not None and a.value == b.value
    return re.sub(r"\D", "", a.text) == re.sub(r"\D", "", b.text)


_AMOUNT_PART = re.compile(r"-?\d{1,3}(?:,\d{3})*\.\d{2}")


def split_glued(row: Row) -> None:
    if row.other is None:
        return
    model = [f.text for f in row.other]
    out: list[Fig] = []
    for f in row.figs:
        parts = _glued_parts(f, model)
        if parts is None:
            out.append(f)
        else:
            out += [Fig(t, _value(t), f.box, orig=t) for t in parts]
    row.figs = out


COLUMN_GAP: Final = 4.0


def edge_of_id(run_digits: str, dg: str) -> bool:
    return len(dg) >= 5 and len(run_digits) - len(dg) >= 7 and (run_digits.startswith(dg) or run_digits.endswith(dg))


def split_id_amount(row: Row) -> None:
    if row.other is None or row.other_text is None:
        return
    at = [a for a, _f in figs_at(row.text)]
    if len(at) != len(row.figs):
        return
    for m in _BARE_RUN.finditer(row.text):
        run = re.sub(r"\D", "", m.group())
        inside = [i for i, a in enumerate(at) if m.start() <= a < m.end()]
        if len(run) < 7 or len(inside) < 2:
            continue
        for i, nb in ((inside[0], inside[1]), (inside[-1], inside[-2])):
            f, n = row.figs[i], row.figs[nb]
            if f.value is not None or not f.text.isdigit() or not edge_of_id(run, f.text):
                continue
            rest = run[len(f.text):] if i == inside[0] else run[:-len(f.text)]
            model_ids = "".join(re.sub(r"\D", "", o.text) for o in row.other if o.value is None)
            if not any(o.value is not None and o.text == f.text for o in row.other) or rest not in model_ids:
                continue
            if row.text.count(f.text) != 1 or row.other_text.count(f.text) != 1:
                continue
            if f.box is None or n.box is None or f.box == n.box:
                continue
            gap = (f.box[0] - n.box[2]) if i == inside[-1] else (n.box[0] - f.box[2])
            if gap >= COLUMN_GAP * (f.box[3] - f.box[1]) > 0:
                row.figs[i] = Fig(f.text, _value(f.text), f.box, orig=f.orig)


def _glued_parts(f: Fig, model: list[str]) -> list[str] | None:
    if f.value is not None or "." not in f.text:
        return None
    found = [model[a:a + k] for k in (2, 3) for a in range(len(model) - k + 1)
             if "".join(model[a:a + k]) == f.text and all(_AMOUNT_PART.fullmatch(t) for t in model[a:a + k])]
    return found[0] if len(found) == 1 else None


def compare_row(row: Row) -> None:
    row.held = []
    row.id_unsure = set()
    a, b = row.figs, row.other
    if b is None:
        bad = {i: "noline" for i in range(len(a))}
    elif len(a) == len(b):
        bad = {i: "differ" for i in range(len(a)) if not _same(a[i], b[i])}
    else:
        sm = difflib.SequenceMatcher(None, [f.value if f.value is not None else f.text for f in a],
                                     [f.value if f.value is not None else f.text for f in b], autojunk=False)
        ok: set[int] = set()
        for op, i0, i1, _j0, _j1 in sm.get_opcodes():
            if op == "equal":
                ok.update(range(i0, i1))
        bad = {i: "missing" for i in range(len(a)) if i not in ok}
        extra = [f for f in b if f.value is not None and f.value not in {x.value for x in a}]
        if not bad and extra and any(f.value is not None for f in a):
            bad = {max(i for i, f in enumerate(a) if f.value is not None): "missing"}
    for i, why in sorted(bad.items()):
        if a[i].value is not None or (why == "differ" and b is not None and b[i].value is not None):
            row.held.append((i, why))
        else:
            row.id_unsure.add(i)


def values(row: Row) -> list[int | None]:
    return [row.typed.get(i, f.value) for i, f in enumerate(row.figs)]


def _amounts(row: Row) -> list[int]:
    return [v for v in values(row) if v is not None]


def statement_check(rows: list[Row], one_reader: bool) -> bool:
    fr = [r for r in rows if r.figs]
    ties = []
    for p, r in zip(fr, fr[1:]):
        ra, pa = _amounts(r), _amounts(p)
        if not one_reader and (p.held or r.held):
            continue
        if len(ra) >= 2 and pa:
            ties.append((p, r, pa[-1] + ra[-2] == ra[-1]))
    is_statement = sum(1 for _p, _r, ok in ties if ok) >= 3
    for p, r, ok in ties:
        if ok:
            r.proved = True
            if len(_amounts(p)) == 1:
                p.proved = True
    if one_reader:
        for r in fr:
            if not r.proved:
                r.held = sorted(set(r.held) | {(i, "unproved") for i in range(len(r.figs))
                                               if i not in {h[0] for h in r.held} and r.figs[i].value is not None})
                r.id_unsure = {i for i, f in enumerate(r.figs) if f.value is None}
        return is_statement
    if not is_statement:
        return False
    for p, r, ok in ties:
        if ok:
            continue
        if not r.held:
            r.held = [(i, "sum") for i in range(len(r.figs)) if r.figs[i].value is not None]
        if not p.proved and not p.held:
            p.held = [(i, "sum") for i in range(len(p.figs)) if p.figs[i].value is not None]
    return True


@dataclass
class PageJudgment:
    status: str
    code: str | None
    rows: list[Row]
    statement: bool = False
    lines: list[str] | None = None


def judge(frame_items: list[dict[str, object]], model_lines: list[str] | None, third=None) -> PageJudgment:
    rows = frame_rows(frame_items)
    fr = [r for r in rows if r.figs]
    if model_lines is not None:
        for i, js in match(rows, model_lines).items():
            rows[i].other = [f for j in js for f in figs_of(model_lines[j])]
            rows[i].other_text = "  ".join(model_lines[j] for j in js)
            rows[i].line_no = js[0]
            rows[i].line_nos = js
        matched = sum(1 for r in fr if r.other is not None)
        if fr and matched < LAYOUT_SHARE * len(fr):
            return PageJudgment("whole", "L1", rows)
        for r in fr:
            split_id_amount(r)
            split_glued(r)
            compare_row(r)
        if third is not None:
            third(fr)
        st = statement_check(rows, one_reader=False)
    else:
        st = statement_check(rows, one_reader=True)
    for r in fr:
        r.status = "held" if r.held else "kept"
    return PageJudgment("read", None, rows, st, list(model_lines) if model_lines is not None else None)


def recheck(pj: PageJudgment, one_reader: bool) -> None:
    for r in pj.rows:
        r.held = [h for h in r.held if h[1] != "sum"]
        r.proved = False
        if one_reader:
            r.held = [h for h in r.held if h[1] != "unproved" or h[0] not in r.typed]
    statement_check(pj.rows, one_reader)
    for r in pj.rows:
        if r.figs:
            r.held = [h for h in r.held if h[0] not in r.typed]
            r.status = "held" if r.held else "kept"


def row_centre(row: Row) -> float | None:
    ys = [(f.box[1] + f.box[3]) / 2 for f in row.figs if f.value is not None and f.box is not None]
    return sum(ys) / len(ys) if ys else None


def _in_id_run(row: Row, i: int) -> bool:
    runs = [m for m in _BARE_RUN.finditer(row.text) if sum(c.isdigit() for c in m.group()) >= 7]
    at = [a for a, _f in figs_at(row.text)]
    if len(at) == len(row.figs) and any(m.start() <= at[i] < m.end() for m in runs):
        return True
    piece = row.figs[i].orig
    return bool(piece.isdigit()) and any(piece in re.split(r"[ \-]", m.group()) for m in runs)


def second_look(row: Row, frame_items: list[dict[str, object]], model_lines: list[str] | None,
                centre_y: float | None = None) -> bool:
    if model_lines is None:
        return False
    held = {h[0] for h in row.held}
    if any(row.figs[i].value is None and _in_id_run(row, i) for i in held if i < len(row.figs)):
        row.second = "held"
        return False
    idx = [i for i, f in enumerate(row.figs) if f.value is not None or i in held]
    cand =[it for it in frame_items if it.get("box") is not None and
            (centre_y is None or float(it["box"][1]) <= centre_y <= float(it["box"][3]))]
    got = [f for it in sorted(cand, key=lambda it: float(it["box"][0]))
           for f in figs_of(str(it["text"])) if f.value is not None]
    vals = [f.value for f in got]
    same = [ln for ln in model_lines if [f.value for f in figs_of(ln) if f.value is not None] == vals]
    if not idx or len(got) != len(idx) or not same:
        row.second = "held"
        return False
    for k, i in enumerate(idx):
        row.figs[i] = Fig(got[k].text, got[k].value, row.figs[i].box, row.figs[i].orig)
    row.other = figs_of(same[0])
    row.held = []
    row.second = "kept"
    return True


__all__ = ["Fig", "MATCH", "PageJudgment", "Row", "WHY", "align", "compare_row", "figs_of", "frame_rows", "judge",
           "recheck", "second_look", "statement_check", "values"]
