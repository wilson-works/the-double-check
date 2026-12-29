from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Final

SECOND_READING: Final = "-- Second reading, from the page picture --"

_HEAD: Final = re.compile(r"(?<![\w-])1099\s*-\s*(DIV|INT|B|MISC|OID)(?![\w-])", re.I)
_HEAD_MAX: Final = 120
_W2_HEAD: Final = re.compile(r"(?<![\w-])W\s*-\s*2(?![\w-])", re.I)
_W2_TITLE: Final = re.compile(r"wage\s+and\s+tax\s+statement|^\s*form\s+w\s*-\s*2(?:\s+\(?\d{4}\)?)?\s*$", re.I)
_WITHHELD: Final = r"federal\s+income\s+tax\s+withheld"
_PL: Final = r"profit\s+or\s+\(?loss\)?"

LABELS: Final[dict[str, tuple[tuple[str, str, str, bool], ...]]] = {
    "1099-DIV": (
        ("1a", "Total ordinary dividends", r"total\s+ordinary\s+dividends", False),
        ("1b", "Qualified dividends", r"qualified\s+dividends", False),
        ("2a", "Total capital gain distributions", r"total\s+capital\s+gain\s+distr", False),
        ("2b", "Unrecaptured section 1250 gain", r"unrecap(?:tured|\.)?\s+sec(?:tion|\.)?\s+1250\s+gain", False),
        ("2c", "Section 1202 gain", r"sec(?:tion|\.)?\s+1202\s+gain", False),
        ("2d", "Collectibles (28%) gain", r"collectibles\s*\(?\s*28\s*%\s*\)?\s+(?:rate\s+)?gain", False),
        ("3", "Nondividend distributions", r"non-?\s?dividend\s+distributions?", False),
        ("4", "Federal income tax withheld", _WITHHELD, False),
        ("5", "Section 199A dividends", r"section\s+199a\s+dividends", False),
        ("7", "Foreign tax paid", r"foreign\s+tax\s+paid", False),
        ("12", "Exempt-interest dividends", r"exempt[-\s]interest\s+dividends", False),
        ("13", "Specified private activity bond interest dividends",
         r"specified\s+private\s+activity\s+bond\s+interest\s+dividends", False),
    ),
    "1099-INT": (
        ("1", "Interest income", r"interest\s+income", False),
        ("2", "Early withdrawal penalty", r"early\s+withdrawal\s+penalty", False),
        ("3", "Interest on U.S. Savings Bonds and Treasury obligations", r"interest\s+on\s+u\.?\s?s\.?\s+savings\s+bonds", False),
        ("4", "Federal income tax withheld", _WITHHELD, False),
        ("6", "Foreign tax paid", r"foreign\s+tax\s+paid", False),
        ("8", "Tax-exempt interest", r"tax[-\s]exempt\s+interest", False),
        ("9", "Specified private activity bond interest",
         r"specified\s+private\s+activity\s+bond\s+interest(?!\s+dividends)", False),
        ("10", "Market discount", r"market\s+discount", False),
        ("11", "Bond premium", r"bond\s+premium(?!\s+on\b)", False),
        ("12", "Bond premium on Treasury obligations", r"bond\s+premium\s+on\s+treasury", False),
        ("13", "Bond premium on tax-exempt bond", r"bond\s+premium\s+on\s+tax[-\s]exempt", False),
    ),
    "1099-B": (
        ("4", "Federal income tax withheld", _WITHHELD, False),
        ("8", "Section 1256: profit or (loss) realized on closed contracts", _PL + r"\s+realized", False),
        ("9", "Section 1256: unrealized profit or (loss) on open contracts, prior year", r"unrealized\s+" + _PL, True),
        ("10", "Section 1256: unrealized profit or (loss) on open contracts, this year", r"unrealized\s+" + _PL, True),
        ("11", "Section 1256: aggregate profit or (loss) on contracts", r"aggregate\s+" + _PL, False),
    ),
    "1099-MISC": (
        ("2", "Royalties", r"royalties", False),
        ("3", "Other income", r"other\s+income", False),
        ("4", "Federal income tax withheld", _WITHHELD, False),
        ("8", "Substitute payments in lieu of dividends or interest",
         r"substitute\s+payments\s+in\s+lieu\s+of\s+dividends", False),
    ),
    "1099-OID": (
        ("1", "Original issue discount", r"original\s+issue\s+discount(?!\s+on\s+u\.?\s?s\.?\s+treasury)", False),
        ("2", "Other periodic interest", r"other\s+periodic\s+interest", False),
        ("3", "Early withdrawal penalty", r"early\s+withdrawal\s+penalty", False),
        ("4", "Federal income tax withheld", _WITHHELD, False),
        ("5", "Market discount", r"market\s+discount", False),
        ("6", "Acquisition premium", r"acquisition\s+premium", False),
        ("8", "Original issue discount on U.S. Treasury obligations",
         r"(?:original\s+issue\s+discount|oid)\s+on\s+u\.?\s?s\.?\s+treasury\s+obligations", False),
    ),
    "W-2": (
        ("1", "Wages, tips, other compensation", r"wages,?\s+tips,?\s+other\s+comp", False),
        ("2", "Federal income tax withheld", _WITHHELD, False),
        ("3", "Social security wages", r"social\s+security\s+wages", False),
        ("4", "Social security tax withheld", r"social\s+security\s+tax\s+withheld", False),
        ("5", "Medicare wages and tips", r"medicare\s+wages\s+and\s+tips", False),
        ("6", "Medicare tax withheld", r"medicare\s+tax\s+withheld", False),
        ("7", "Social security tips", r"social\s+security\s+tips", False),
        ("8", "Allocated tips", r"allocated\s+tips", False),
        ("10", "Dependent care benefits", r"dependent\s+care\s+benefits", False),
        ("11", "Nonqualified plans", r"nonqualified\s+plans", False),
        ("16", "State wages", r"state\s+wages", False),
        ("17", "State income tax", r"state\s+income\s+tax", False),
        ("18", "Local wages", r"local\s+wages", False),
        ("19", "Local income tax", r"local\s+income\s+tax", False),
    ),
}
_COMPILED: Final = {form: [(box, label, re.compile(words, re.I), need) for box, label, words, need in rows]
                    for form, rows in LABELS.items()}

from doublecheck.reader.forms.property_papers import (
    PROPERTY_HEADS, PROPERTY_LABELS, PURPOSE_FORMS, PURPOSE_SETTING, _property_on, property_read)

_PREFIX: Final = re.compile(r"\s*(?:box\s*)?(?:(?P<num>\d{1,2}[a-h]?)(?![\d.,/])\s*[-.:)]?\s*)?", re.I)

CATEGORIES: Final = {"A": "Short-term, basis reported to the IRS", "B": "Short-term, basis not reported to the IRS",
                     "D": "Long-term, basis reported to the IRS", "E": "Long-term, basis not reported to the IRS",
                     "X": "Term undetermined, basis not reported to the IRS (Form 8949 box B or E)"}
COLUMNS: Final = (("1d", "Proceeds"), ("1e", "Cost basis"), ("1f", "Market discount"),
                  ("1g", "Wash sale loss disallowed"), ("gain", "Gain or loss"))
_TOTAL: Final = re.compile(r"\s*(?:grand\s+)?totals?\b", re.I)
_CENTS: Final = re.compile(r"\.\d{2}\)?$")
_FIGURE: Final = re.compile(r"-?\d+\.\d{2}")
CSV_HEAD: Final = ("form", "box", "label", "figure", "page", "readers_agree")
W2_BOX12: Final = "Box 12 code and amount"
W2_CODES: Final = frozenset("A B C D E F G H J K L M N P Q R S T V W Y Z AA BB DD EE FF GG HH".split())
_W2_AT: Final = re.compile(r"(?<![\w.,])(?:(?:box\s*)?(?P<num>\d{1,2})(?![\d.,/])\s*(?:[-.:)]\s*)?)?(?:"
                           + "|".join(f"(?P<b{box}>{words})" for box, _l, words, _n in LABELS["W-2"]) + ")", re.I)
_W2_12: Final = re.compile(r"\s*(?:box\s*)?12\s*(?P<l>[a-d])\b\s*(?:[-.:)]\s*)?(?:see\s+instructions\s+for\s+box\s+12\s*)?"
                           r"(?:code\s+)?(?:(?-i:(?P<code>[A-Z]{1,2}))\b)?", re.I)
_W2_STOP: Final = re.compile(r"(?<![\w.,])(?:box\s*)?12\s*[a-d]\b", re.I)
_KNOWN: Final = frozenset([label for rows in LABELS.values() for _b, label, _w, _n in rows] + [W2_BOX12]
                          + [label for rows in PROPERTY_LABELS.values() for _b, label, _w in rows]
                          + [f"{cat}: {name}" for cat in CATEGORIES.values() for _b, name in COLUMNS])


def _money_at(text: str) -> list[tuple[int, int]] | None:
    from doublecheck.reader.scan.lines import figs_at

    got = []
    for at, f in figs_at(text):
        if f.value is None or not _CENTS.search(f.text):
            return None
        got.append((at, f.value))
    return got


def _money(text: str) -> list[int] | None:
    got = _money_at(text)
    return None if got is None else [c for _at, c in got]


def _first_figure_at(text: str) -> int:
    from doublecheck.reader.scan.lines import figs_at

    found = figs_at(text)
    return found[0][0] if found else len(text)


def _heading(line: str, prop: bool = False) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(f"1099-{m.upper()}" for m in _HEAD.findall(line)))
    if _W2_HEAD.search(line) and _W2_TITLE.search(line):
        names += ("W-2",)
    if not names and prop:
        names = next(((kind,) for kind, head in PROPERTY_HEADS.items() if head.search(line)), ())
    if not names or len(line.strip()) > _HEAD_MAX or _money(line):
        return ()
    return names


def _figures(rest: str, nxt: str | None, want: int) -> list[int] | None:
    here = _money(rest)
    if here is None:
        return None
    if here:
        return here if len(here) == want else None
    if nxt is None or re.search(r"[A-Za-z]", nxt):
        return None
    below = _money(nxt)
    return below if below is not None and len(below) == want else None


def _category(words: str) -> str | None:
    if _TOTAL.match(words):
        return None
    m = re.search(r"\bbox\s*([abdex])\b", words, re.I)
    if m:
        return m.group(1).upper()
    w = words.lower()
    if re.search(r"undetermined|unknown\s+term", w):
        return "X"
    term = "short" if "short" in w else "long" if "long" in w else None
    if term is None:
        return None
    if re.search(r"not\s+reported|non-?\s?covered", w):
        return "B" if term == "short" else "E"
    if re.search(r"reported|covered", w):
        return "A" if term == "short" else "D"
    return None


def _boxes_on(line: str, nxt: str | None, forms: tuple[str, ...]) -> list[tuple[str, str, str, int]]:
    if "1099-B" in forms:
        cat = _category(line[:_first_figure_at(line)])
        if cat is not None:
            figs = _figures(line[_first_figure_at(line):], nxt, len(COLUMNS))
            if figs is None:
                return []
            return [("1099-B", f"{cat}-{box}", f"{CATEGORIES[cat]}: {name}", c) for (box, name), c in zip(COLUMNS, figs)]
    pre = _PREFIX.match(line)
    num, at = (pre.group("num") or "").lower(), pre.end()
    hits = []
    for form in forms:
        for box, label, words, need in _COMPILED[form]:
            m = words.match(line, at)
            if m and (num == box if (need or num) else True):
                hits.append((form, box, label, m.end()))
                break
    if len({h[0] for h in hits}) != 1:
        return []
    form, box, label, end = hits[0]
    figs = _figures(line[end:], nxt, 1)
    return [(form, box, label, figs[0])] if figs else []


def _w2_on(line: str, nxt: str | None, nxt2: str | None = None) -> list[tuple[str, str, str, int | None, int, int]]:
    m12 = _W2_12.match(line)
    if m12:
        got = _money_at(line[m12.end():])
        if not got or len(got) != 1:
            return []
        code, letter = m12.group("code"), m12.group("l").lower()
        good = code in W2_CODES
        return [("W-2", f"12{letter} {code}" if good else f"12{letter}", W2_BOX12, got[0][1] if good else None,
                 0, m12.end() + got[0][0])]
    hits = list(_W2_AT.finditer(line))
    rests = [line[h.end(): hits[k + 1].start() if k + 1 < len(hits) else len(line)] for k, h in enumerate(hits)]
    rests = [r[:m.start()] if (m := _W2_STOP.search(r)) else r for r in rests]
    boxes = [next(k[1:] for k, v in h.groupdict().items() if k[0] == "b" and v is not None) for h in hits]
    ok = [not h.group("num") or h.group("num") == b for h, b in zip(hits, boxes)]
    label = {b: lab for b, lab, _w, _n in LABELS["W-2"]}
    figs = [_money_at(r) for r in rests]
    if hits and all(f == [] for f in figs):
        below = _money_at(nxt) if nxt is not None and not re.search(r"[A-Za-z]", nxt) else None
        more = nxt2 is not None and nxt2.strip() and not re.search(r"[A-Za-z]", nxt2)
        if below is None or len(below) != len(hits) or more:
            return []
        return [("W-2", b, label[b], c, 1, at) for b, good, (at, c) in zip(boxes, ok, below) if good]
    return [("W-2", b, label[b], f[0][1], 0, h.end() + f[0][0])
            for h, b, good, f in zip(hits, boxes, ok, figs) if good and f and len(f) == 1]


def _scan(lines: list[str], prop: bool = False) -> list[tuple[tuple[str, str, str, int | None], int, int | None]]:
    found: list = []
    forms: tuple[str, ...] = ()
    tax_named = False
    for i, line in enumerate(lines):
        named = _heading(line, prop and not tax_named)
        if named:
            forms = named
            tax_named = tax_named or named[0] not in PROPERTY_LABELS
        elif forms:
            nxt = lines[i + 1] if i + 1 < len(lines) else None
            if forms[0] in PROPERTY_LABELS:
                found += [(r, i, None) for r in _property_on(line, nxt, forms[0])]
            elif forms == ("W-2",):
                nxt2 = lines[i + 2] if i + 2 < len(lines) else None
                found += [((f, b, lab, c), i + down, col) for f, b, lab, c, down, col in _w2_on(line, nxt, nxt2)]
            else:
                found += [(r, i, None) for r in _boxes_on(line, nxt, forms)]
    return found


def read_lines(lines: list[str], prop: bool = False) -> list[tuple[str, str, str, int]]:
    return [r for r, _line, _col in _scan(lines, prop)]


def read_places(lines: list[str]) -> list[tuple[str, str, int | None, int, int]]:
    return [(r[0], r[1], r[3], i, col) for r, i, col in _scan(lines) if col is not None]


def _by_box(found: list[tuple[str, str, str, int | None]]) -> dict[tuple[str, str], tuple[str, set[int | None]]]:
    got: dict[tuple[str, str], tuple[str, set[int | None]]] = {}
    for form, box, label, cents in found:
        got.setdefault((form, box), (label, set()))[1].add(cents)
    return got


def _figure(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _row(key: tuple[str, str], label: str, page: object, cents: int | None, agree: bool | None) -> dict[str, object]:
    return {"form": key[0], "box": key[1], "label": label, "figure": None if cents is None else _figure(cents),
            "page": page, "readers_agree": agree, "held": cents is None}


def typed_rows(lines: list[str], page: object, prop: bool = False) -> list[dict[str, object]]:
    return [_row(key, label, page, next(iter(vals)) if len(vals) == 1 else None, None)
            for key, (label, vals) in _by_box(read_lines(lines, prop)).items()]


def picture_rows(frame: list[str], model: list[str], page: object, prop: bool = False) -> list[dict[str, object]]:
    a, b = _by_box(read_lines(frame, prop)), _by_box(read_lines(model, prop))
    rows = []
    for key in [*a, *(k for k in b if k not in a)]:
        va, vb = a.get(key), b.get(key)
        agree = va is not None and vb is not None and len(va[1]) == 1 and va[1] == vb[1] and None not in va[1]
        rows.append(_row(key, (va or vb)[0], page, next(iter(va[1])) if agree else None, agree))
    return rows


def _reading(stores: list[dict[str, object]], pic: object) -> tuple[list[str] | None, list[str] | None]:
    from doublecheck.reader.scan import lines as L

    got: list[object] = []
    for store in stores:
        keys = [k for k in store if isinstance(pic, int) and k.endswith(f"-p{pic}")]
        got.append(store[keys[0]] if len(keys) == 1 else None)
    frame, model = got
    return ([r.text for r in L.frame_rows(frame)] if isinstance(frame, list) else None,
            [str(x) for x in model] if isinstance(model, list) else None)


def run_boxes(pages: list[dict[str, object]], out: Path, prop: bool | None = None) -> list[dict[str, object]]:
    prop = property_read() if prop is None else prop
    rows: list[dict[str, object]] = []
    stores: list[dict[str, object]] | None = None
    for pg in pages:
        if pg.get("flagged"):
            continue
        lines = [str(x) for x in pg.get("lines") or []]
        cut = lines.index(SECOND_READING) if SECOND_READING in lines else len(lines)
        typed = [] if pg.get("scanned") else lines[:cut]
        if any(_heading(x, prop) for x in typed):
            rows += typed_rows(typed, pg.get("n"), prop)
            continue
        picture = lines if pg.get("scanned") else lines[cut + 1:]
        if not pg.get("scanned") and cut == len(lines):
            continue
        if stores is None:
            from doublecheck.reader.scan.phased import Store

            side = Path(out) / "work.scan-held" / "readings"
            stores = [Store(side / "frame.jsonl").d, Store(side / "model.jsonl").d]
        frame, model = _reading(stores, pg.get("pic"))
        if frame is None and model is None:
            frame, model = picture, []
        if any(_heading(x, prop) for x in (frame or []) + (model or [])):
            rows += picture_rows(frame or [], model or [], pg.get("n"), prop)
    return rows


def csv_bytes(rows: list[dict[str, object]]) -> bytes:
    table = io.StringIO()
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(CSV_HEAD)
    for r in rows:
        form, box, fig, page = r.get("form"), str(r.get("box", "")), r.get("figure"), r.get("page")
        if (form not in LABELS and form not in PROPERTY_LABELS) or r.get("label") not in _KNOWN or not re.fullmatch(r"[A-Za-z0-9-]{1,8}(?: [A-Z]{1,2})?", box) or not isinstance(page, int):
            continue
        if fig is not None and not (isinstance(fig, str) and _FIGURE.fullmatch(fig)):
            continue
        agree = r.get("readers_agree")
        writer.writerow([form, box, str(r.get("label", "")), "held" if fig is None else fig, page,
                         "typed" if agree is None else ("yes" if agree else "no")])
    return table.getvalue().encode("utf-8")


def send_csv(run: dict[str, object], purpose: str) -> tuple[bytes, int, int] | None:
    rows = rows_for(run, purpose)
    if not rows:
        return None
    return csv_bytes(rows), len(rows), sum(1 for r in rows if isinstance(r, dict) and r.get("held"))


def rows_for(run: dict[str, object], purpose: str) -> list[dict[str, object]] | None:
    rows = run.get("form_boxes")
    if purpose not in ("tax-prep", "cost-seg") or not isinstance(rows, list):
        return None
    own = PURPOSE_FORMS.get(purpose)
    kept = [r for r in rows if isinstance(r, dict) and ((r.get("form") in own) if own else (r.get("form") not in PROPERTY_LABELS))]
    return kept or None


__all__ = ["CATEGORIES", "COLUMNS", "CSV_HEAD", "LABELS", "PROPERTY_HEADS", "PROPERTY_LABELS", "SECOND_READING", "csv_bytes",
           "picture_rows", "read_lines", "read_places", "rows_for", "run_boxes", "send_csv", "typed_rows"]
