from __future__ import annotations

import difflib
import heapq
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from doublecheck.reader.scan import engine
from doublecheck.reader.scan import lines as L

HELD = "[SCAN-HELD]"
MARK = re.compile(r"\[(?:SCAN-HELD|ID-HIDDEN|ID-\d{4})\]")
DATE = re.compile(r"\W*(?:\d{1,2}[/.\-]\d{1,2}(?:[/.\-]\d{2}(?:\d{2})?)?|\d{4}-\d{2}-\d{2})\W*")
PHONE = re.compile(r"(?<!\d)\(?\d{3}\)?[ .\-]{0,2}\d{3}[ .\-]{0,2}(\d{4})(?!\d)")
GROUP = 8
USED = "\0"


def plain(word: str) -> str:
    said = "".join(c for c in unicodedata.normalize("NFKD", word.casefold()) if not unicodedata.combining(c))
    return re.sub(r"(?<!\d)[\W_]|[\W_](?!\d)", "", said)


@dataclass
class Word:
    start: int
    end: int
    said: str
    amount: bool
    agreed: bool = False


def split(line: str) -> list[Word]:
    figs = [(at, at + len(f.text)) for at, f in L.figs_at(line) if f.value is not None]
    out = []
    for m in re.finditer(r"\S+", line):
        said = plain(m.group())
        if said:
            inside = [(a, b) for a, b in figs if a < m.end() and m.start() < b]
            rest = m.group()
            for a, b in reversed(inside):
                rest = rest[:max(0, a - m.start())] + rest[max(0, b - m.start()):]
            out.append(Word(m.start(), m.end(), said, bool(inside) and not plain(rest)))
    return out


def _group(a: list[str], i: int, b: list[str], k: int) -> tuple[int, int] | None:
    x, y, i2, k2 = a[i], b[k], i + 1, k + 1
    while x != y:
        n = min(len(x), len(y))
        if x[:n] != y[:n] or max(i2 - i, k2 - k) >= GROUP:
            return None
        if len(x) < len(y):
            if i2 == len(a):
                return None
            x, i2 = x + a[i2], i2 + 1
        else:
            if k2 == len(b):
                return None
            y, k2 = y + b[k2], k2 + 1
    return None if USED in x else (i2, k2)


def match(a: list[str], b: list[str]) -> tuple[int, list[tuple[int, int, int, int]]]:
    best = [[(0, None)] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) - 1, -1, -1):
        for k in range(len(b) - 1, -1, -1):
            top = max((best[i + 1][k][0], None), (best[i][k + 1][0], None), key=lambda t: t[0])
            if a[i][0] == b[k][0] and (to := _group(a, i, b, k)):
                got = sum(len(x) for x in a[i:to[0]]) + best[to[0]][to[1]][0]
                if got >= top[0]:
                    top = (got, to)
            best[i][k] = top
    runs, i, k = [], 0, 0
    while i < len(a) and k < len(b) and best[i][k][0]:
        to = best[i][k][1]
        if to:
            runs.append((i, to[0], k, to[1]))
            i, k = to
        elif best[i + 1][k][0] == best[i][k][0]:
            i += 1
        else:
            k += 1
    return best[0][0][0], runs


@dataclass
class Page:
    lines: list[list[Word]]
    rows: list[list[Word]]
    row_of: dict[int, int] = field(default_factory=dict)


def _take(page: Page, j: int, i: int, letters_only: bool = False) -> int:
    def left(words: list[Word]) -> list[str]:
        return [USED if w.agreed or (letters_only and re.search(r"\d", w.said)) else w.said for w in words]

    n, runs = match(left(page.lines[j]), left(page.rows[i]))
    for i1, i2, k1, k2 in runs:
        for w in (*page.lines[j][i1:i2], *page.rows[i][k1:k2]):
            w.agreed = True
    return n


def agree(lines: list[str], rows: list[str]) -> Page:
    page = Page([split(x) for x in lines], [split(x) for x in rows])
    said = [[w.said for w in x] for x in page.lines]
    seen = [[w.said for w in x] for x in page.rows]
    score = {(j, i): n for j, a in enumerate(said) for i, b in enumerate(seen) if a and b and (n := match(a, b)[0])}

    def rank(j: int, i: int, n: int) -> tuple[int, int, float, int, int]:
        near = score.get((j - 1, i - 1), 0) + score.get((j + 1, i + 1), 0)
        return -n, -near, abs(j / len(lines) - i / len(rows)), j, i

    todo = [rank(j, i, n) for (j, i), n in score.items()]
    heapq.heapify(todo)
    while todo:
        n, _near, _far, j, i = heapq.heappop(todo)
        if j in page.row_of:
            continue
        now = match(said[j], [USED if w.agreed else w.said for w in page.rows[i]])[0]
        if now < -n:
            if now:
                heapq.heappush(todo, rank(j, i, now))
            continue
        page.row_of[j] = i
        _take(page, j, i)
    for j, i in page.row_of.items():
        other = any(not w.agreed and re.search(r"\d", w.said) for w in page.rows[i])
        for near in (i - 1, i + 1, i - 2, i + 2):
            if 0 <= near < len(rows) and not all(w.agreed for w in page.lines[j]):
                _take(page, j, near, letters_only=other)
    for j, words in enumerate(page.lines):
        for i in range(len(rows)):
            if all(w.agreed for w in words):
                break
            _take(page, j, i, letters_only=True)
    return page


def _spread(line: str, words: list[Word], held: set[int]) -> set[int]:
    def goes(w: Word) -> bool:
        said = line[w.start:w.end]
        first = re.search(r"[^\W_]", MARK.sub("", said))
        if not first or DATE.fullmatch(said) or (w.amount and re.search(r"[.,]\d", said)):
            return False
        return first.group().isupper() or first.group().isdigit()

    out = set(held)
    for at in held:
        for step in (-1, 1):
            k = at + step
            while 0 <= k < len(words) and k not in out and goes(words[k]):
                out.add(k)
                k += step
    return out


def hold(text: str, raw: str, checked: list[Word]) -> str:
    parts = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    before = [m.group() for m in re.finditer(r"\S+", raw)]
    starts = {w.start: w for w in checked}
    fine = [(w := starts.get(m.start())) is None or w.agreed or w.amount for m in re.finditer(r"\S+", raw)]
    ok = [False] * len(parts)
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, before, [p[2] for p in parts], autojunk=False).get_opcodes():
        for k in range(b1, b2):
            ok[k] = fine[a1 + k - b1] if op == "equal" else a2 > a1 and all(fine[a1:a2])
    words, bad = [], set()
    for k, (a, b, said) in enumerate(parts):
        words.append(Word(a, b, plain(MARK.sub("", said)), bool(MARK.search(said)) or _amount(said)))
        if not ok[k] and words[-1].said and not _amount(said):
            bad.add(k)
    held = _spread(text, words, bad)
    out, at = [], 0
    for k in sorted(held):
        marks = MARK.findall(parts[k][2])
        if not marks and k - 1 in held and not MARK.search(parts[k - 1][2]):
            at = words[k].end
            continue
        out += [text[at:words[k].start], " ".join([HELD, *(m for m in marks if m != HELD)])]
        at = words[k].end
    said = "".join(out) + text[at:]
    for last in PHONE.findall(raw):
        said = said.replace(f"[ID-{last}]", "[ID-HIDDEN]")
    return said


def _amount(said: str) -> bool:
    got = split(said)
    return bool(got) and all(w.amount for w in got)


def page(text: str, pj: L.PageJudgment) -> tuple[str, list[dict[str, object]], float]:
    raw = list(pj.lines or [])
    rows = pj.rows
    got = agree(raw, [r.text for r in rows])
    alone = [i for i, r in enumerate(rows) if r.figs and r.line_no < 0]
    body = text.split("\n")
    if len(body) != len(raw) + len(alone) + 1 or body[-1]:
        raise ValueError("the page's text and its lines do not go together")
    looks: list[dict[str, object]] = []
    for j, line in enumerate(raw):
        i = got.row_of.get(j)
        looks.append({"first": rows[i].text if i is not None else "", "second": line, "safe": hold(body[j], line, got.lines[j]),
                      "row": i, "text": True})
    for n, i in enumerate(alone, start=len(raw)):
        if got.rows[i] and all(w.agreed for w in got.rows[i]):
            continue
        looks.append({"first": rows[i].text, "second": "", "safe": hold(body[n], rows[i].text, got.rows[i]), "row": i,
                      "text": True})
    out = "\n".join(str(x["safe"]) for x in looks) + "\n"
    shown = {x["row"] for x in looks if HELD in str(x["safe"])}
    for i, words in enumerate(got.rows):
        lost = [w for w in words if not w.agreed and not w.amount and len(w.said) > 1]
        if lost and i not in shown and i not in alone:
            looks.append({"first": rows[i].text, "second": "", "safe": "", "row": i, "text": False})
    every = [w for ws in got.lines for w in ws if not w.amount]
    return out, looks, sum(1 for w in every if not w.agreed) / max(1, len(every))


def compare(work: str | Path, res: dict[str, object]) -> None:
    work = Path(work)
    side = Path(str(work) + ".scan-held")
    record = json.loads((work / "scan-read.json").read_text(encoding="utf-8"))
    whole = json.loads((work / "scan-refused.json").read_text(encoding="utf-8"))
    look: dict[str, object] = {}
    for rec in record["pages"]:
        name = f"{rec['source_sha256']}-p{rec['page']}"
        target = work / "scan-text" / f"{name}.txt"
        if rec["status"] != "read":
            continue
        code = "S4"
        try:
            st = json.loads((side / "state" / f"{name}.json").read_text(encoding="utf-8"))
            pj = L.PageJudgment("read", None, [engine._row_of(d) for d in st["rows"]], bool(st.get("statement")), st.get("lines"))
            text, looks, share = page(target.read_text(encoding="utf-8"), pj)
            code = "W1" if share > 0.5 else ""
            if not code:
                _boxes(target.with_name(f"{name}.boxes.json"), pj, looks)
                target.write_text(text, encoding="utf-8", newline="\n")
                look[name] = looks
        except Exception:
            code = code or "S4"
        if code:
            target.unlink(missing_ok=True)
            target.with_name(f"{name}.boxes.json").unlink(missing_ok=True)
            look.pop(name, None)
            rec.update(status="whole", code=code)
            whole.append({"source_sha256": rec["source_sha256"], "page": rec["page"], "code": code, "why": engine.WHOLE[code]})
    for path, data in ((work / "scan-read.json", record), (work / "scan-refused.json", whole), (side / "look.json", look)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    res["pages_read"] = sum(1 for r in record["pages"] if r["status"] == "read")
    res["pages_to_person"] = len(whole)


def _boxes(path: Path, pj: L.PageJudgment, looks: list[dict[str, object]]) -> None:
    if not path.is_file():
        return
    boxes = json.loads(path.read_text(encoding="utf-8"))
    alone = [i for i, r in enumerate(pj.rows) if r.figs and r.line_no < 0]
    kept = {x["row"] for x in looks if x["text"] and x["row"] in alone and not x["second"]}
    lines = len(pj.lines or [])
    if len(boxes) == lines + len(alone):
        boxes = boxes[:lines] + [b for b, i in zip(boxes[lines:], alone) if i in kept]
        path.write_text(json.dumps(boxes) + "\n", encoding="utf-8", newline="\n")
    else:
        path.unlink()


__all__ = ["HELD", "compare", "page"]
