from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

TOOL = "doublecheck-map/1"
UNITS = "share of the page from its top left: x, y, w, h from 0 to 1; page from 1"
NOT_PDF = "the source is not a PDF"
NO_PAGE = "the row's page is not in the read"
SCANNED = "the page was read from its picture and the reader's boxes for it are not kept"
SCAN_NO_FIGURE = "the scan reader kept no box for this figure on its line"
SCAN_NO_DATE = "the scan reader keeps no box for a date"
FLAGGED = "the page was left to a person"
NOT_FOUND = "the figure was not found on the page's text layer"
NO_DATE = "the row has no date"
OPEN_FAILED = "the source could not be opened to place figures"
FAILED = "placing this figure failed with an error (a fault to report, not a miss)"
SECOND = "a second reading of a picture on a typed page has no box on the page's text layer"

AMBIGUOUS = "the figure is printed more than once where the row could be, and the copy cannot say which"
BOX_HELD = "the readers did not agree on this box's figure, so it was held"
BOX_NOT_PLACED = "the box's figure on its page has no spot (or is not on the page)"
BOX_AMBIGUOUS = "more than one figure on the box's page has the box's value"

_DIGITS = re.compile(r"(?<![\d.])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![\d])")


def _bounded(core: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![0-9A-Za-z]){re.escape(core)}(?![0-9A-Za-z])")


def _cents(digits: str) -> int:
    return int(round(float(digits.replace(",", "")) * 100))


def _amount_core(line: str, amount: str) -> tuple[str, int] | None:
    want = amount.lstrip("-")
    for m in _DIGITS.finditer(line):
        if m.group().replace(",", "") == want:
            return m.group(), m.start()
    return None


def _forms(digits: str) -> list[str]:
    whole, _, frac = digits.replace(",", "").partition(".")
    return list(dict.fromkeys((f"{int(whole):,}.{frac}", f"{whole}.{frac}")))


def _equal_in(text: str, cents: int, upto: int | None = None) -> int:
    return sum(1 for m in _DIGITS.finditer(text if upto is None else text[:upto]) if _cents(m.group()) == cents)


class _Sheet:

    def __init__(self, page: Any) -> None:
        self._page, self._text = page, page.get_textpage()

    def get_textpage(self) -> "_Sheet._Text":
        return _Sheet._Text(self._text)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._page, name)

    class _Text:
        def __init__(self, text: Any) -> None:
            self._t = text

        def __getattr__(self, name: str) -> Any:
            return getattr(self._t, name)

        def search(self, query: str, **kw: Any) -> Any:
            found, t = self._t.search(query, **kw), self._t

            class _Hits:
                def get_next(self) -> Any:
                    while (hit := found.get_next()) is not None:
                        s = hit[0]
                        if query[:1].isdigit() and s >= 2 and t.get_text_range(s - 1, 1) in (",", ".") \
                                and t.get_text_range(s - 2, 1).isdigit():
                            continue
                        return hit
                    return None

            return _Hits()


def _places(sheet: object, forms: list[str]) -> list[list[list[float]]] | None:
    from doublecheck.app.adapter import _boxes_of

    by_form = [found for form in forms if (found := _boxes_of(sheet, form))]
    if len(by_form) > 1:
        return None
    return by_form[0] if by_form else []


_SIGNS_BEFORE, _SIGNS_AFTER = "$-(+ ", ")-"


def _whole(sheet: object, digits: str, place: list[list[float]]) -> list[list[float]]:
    from doublecheck.app.adapter import _boxes_of

    textpage = sheet.get_textpage()
    wider: dict[str, None] = {}
    for form in _forms(digits):
        searcher = textpage.search(form, match_case=False, match_whole_word=False)
        while (hit := searcher.get_next()) is not None:
            start, count = hit
            before = textpage.get_text_range(max(0, start - 4), min(4, start)) if start else ""
            k = len(before)
            while k and before[k - 1] in _SIGNS_BEFORE:
                k -= 1
            after = textpage.get_text_range(start + count, 1)
            pre, post = before[k:].lstrip(), after if after and after in _SIGNS_AFTER else ""
            if pre or post:
                wider[pre + form + post] = None
    (l0, t0, r0, b0), best = place[0], place
    for text in wider:
        for p in _boxes_of(sheet, text):
            if len(p) == 1 and _same_line(p[0], place[0]) and p[0][0] <= l0 + 1e-4 and p[0][2] >= r0 - 1e-4 \
                    and p[0][2] - p[0][0] > best[0][2] - best[0][0]:
                best = p
    return best


def _same_line(a: list[float], b: list[float]) -> bool:
    return min(a[3], b[3]) - max(a[1], b[1]) >= 0.5 * min(a[3] - a[1], b[3] - b[1])


def _value_box(sheet: object, lines: list[str], k: int, digits: str, start: int) -> dict[str, Any]:
    cents = _cents(digits)
    places = _places(sheet, _forms(digits))
    in_copy = sum(_equal_in(x, cents) for x in lines)
    if places is None:
        return {"why": AMBIGUOUS}
    if not places:
        return {"why": NOT_FOUND}
    if len(places) != in_copy:
        return {"why": AMBIGUOUS}
    n = sum(_equal_in(x, cents) for x in lines[:k]) + _equal_in(lines[k], cents, start)
    return _box(_whole(sheet, digits, places[n]) if len(places[n]) == 1 else places[n])


def _row_boxes(sheet: object, lines: list[str], k: int, date: str, digits: str, start: int) -> tuple[dict[str, Any], dict[str, Any]]:
    cents = _cents(digits)
    from doublecheck.app.adapter import _boxes_of

    dates = [p for p in _places(sheet, [date]) or [] if len(p) == 1]
    amounts = [p for form in _forms(digits) for p in _boxes_of(sheet, form) if len(p) == 1]
    lines_found = []
    for d in dates:
        right = sorted((a for a in amounts if _same_line(d[0], a[0]) and a[0][0] >= d[0][2] - 1e-4), key=lambda a: a[0][0])
        if right:
            lines_found.append((d, right))
    if not lines_found:
        if not dates:
            return {"why": NOT_FOUND}, _value_box(sheet, lines, k, digits, start)
        return {"why": NOT_FOUND}, {"why": NOT_FOUND}
    find = _bounded(date)
    rows_like = [i for i, x in enumerate(lines) if find.search(x) and _equal_in(x, cents)]
    if len(lines_found) != len(rows_like) or k not in rows_like:
        return {"why": AMBIGUOUS}, {"why": AMBIGUOUS}
    d, right = lines_found[rows_like.index(k)]
    after = lines[k][lines[k].find(date) + len(date):] if date in lines[k] else lines[k]
    shift = len(lines[k]) - len(after)
    in_line = _equal_in(after, cents)
    if len(right) == in_line:
        return _box(d), _box(_whole(sheet, digits, right[_equal_in(after, cents, start - shift)]))
    return _box(d), {"why": AMBIGUOUS}


def _box(place: list[list[float]]) -> dict[str, float]:
    left, top = min(b[0] for b in place), min(b[1] for b in place)
    right, bottom = max(b[2] for b in place), max(b[3] for b in place)
    return {"x": round(left, 5), "y": round(top, 5), "w": round(right - left, 5), "h": round(bottom - top, 5)}


def _blocks(copy: str) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    page = 0
    for line in copy.split("\n"):
        m = re.fullmatch(r"\[page (\d+)\]", line)
        if m:
            page = int(m.group(1))
            out[page] = []
        elif page in out:
            out[page].append(line)
    return out


def _edges(b: list[float]) -> dict[str, float]:
    return {"x": round(b[0], 5), "y": round(b[1], 5), "w": round(b[2] - b[0], 5), "h": round(b[3] - b[1], 5)}


def _scan_fig(place: dict[str, Any], line: str, cents: int, start: int) -> dict[str, Any]:
    figs = [f for f in place.get("figs", []) if f.get("box") and abs(int(f["cents"])) == cents]
    if not figs:
        return {"why": SCAN_NO_FIGURE}
    if len(figs) != _equal_in(line, cents):
        return {"why": AMBIGUOUS}
    return _edges(figs[_equal_in(line, cents, start)]["box"])


def _place_scanned(page: dict[str, Any], pic: int, lines: list[str], row: dict[str, Any]) -> dict[str, Any]:
    places = page.get("scan_places")
    k = int(row["line"])
    if not isinstance(places, list) or not 0 <= k < len(places):
        return {"why": SCANNED}
    place = places[k] or {}
    line = lines[k] if 0 <= k < len(lines) else ""
    core = _amount_core(line, str(row["amount"]))
    amount = _scan_fig(place, line, _cents(core[0]), core[1]) if core else {"why": SCAN_NO_FIGURE}
    got: dict[str, Any] = {"page": pic, "amount": amount}
    got["date"] = {"why": SCAN_NO_DATE}
    if place.get("box"):
        got["line"] = _edges(place["box"])
    return got


def _pic(pdf: Any, page: dict[str, Any] | None) -> int | None:
    pic = (page or {}).get("pic")
    if pic is None and page is not None and len(pdf) == 1:
        pic = 1
    return pic if isinstance(pic, int) and 1 <= pic <= len(pdf) else None


def _place_row(pdf: Any, sheets: dict[int, Any], page: dict[str, Any] | None, lines: list[str], row: dict[str, Any]) -> dict[str, Any]:
    if page is None:
        return {"why": NO_PAGE}
    if page.get("flagged"):
        return {"why": FLAGGED}
    pic = _pic(pdf, page)
    if pic is None:
        return {"why": NO_PAGE}
    if page.get("scanned"):
        return _place_scanned(page, pic, lines, row)
    k = int(row["line"])
    from doublecheck.app.adapter import SECOND_READING

    if SECOND_READING in lines and k >= lines.index(SECOND_READING):
        return {"page": pic, "amount": {"why": SECOND}, "date": {"why": SECOND}}
    lines = lines[:lines.index(SECOND_READING)] if SECOND_READING in lines else lines
    line = lines[k] if 0 <= k < len(lines) else ""
    sheet = sheets.setdefault(pic, _Sheet(pdf[pic - 1]))
    got: dict[str, Any] = {"page": pic}
    core = _amount_core(line, str(row["amount"]))
    date = str(row.get("date") or "").strip()
    if not core:
        got["amount"] = {"why": NOT_FOUND}
        got["date"] = {"why": NO_DATE} if not date else {"why": NOT_FOUND}
    elif not date or date not in line:
        got["amount"] = _value_box(sheet, lines, k, core[0], core[1])
        got["date"] = {"why": NO_DATE} if not date else {"why": NOT_FOUND}
    else:
        got["date"], got["amount"] = _row_boxes(sheet, lines, k, date, core[0], core[1])
    return got


def rows_map(original: str | Path, run: dict[str, Any], copy: str, rows: list[dict[str, Any]], source_sha256: str,
             form_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"tool": TOOL, "source_sha256": source_sha256, "units": UNITS, "pages": {}, "rows": []}
    if Path(original).suffix.lower() != ".pdf":
        out.update(why=NOT_PDF, values=[], rows=[{"row": i, "why": NOT_PDF} for i in range(1, len(rows) + 1)])
        out["boxes"] = _form_links(form_rows, [], {})
        return out
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(original))
    except Exception:
        out.update(why=OPEN_FAILED, values=[], rows=[{"row": i, "why": OPEN_FAILED} for i in range(1, len(rows) + 1)])
        out["boxes"] = _form_links(form_rows, [], {})
        return out
    try:
        by_n = {int(p["n"]): p for p in run.get("pages", []) if isinstance(p.get("n"), int)}
        blocks = _blocks(copy)
        sheets: dict[int, Any] = {}
        for i, row in enumerate(rows, start=1):
            n = int(row["page"])
            try:
                placed = _place_row(pdf, sheets, by_n.get(n), blocks.get(n, []), row)
            except Exception:
                placed = {"why": FAILED}
            out["rows"].append({"row": i, **placed})
            _size(pdf, out, placed.get("page"))
        out["values"] = _values(pdf, sheets, by_n, blocks, out)
        typed = {n for n, p in by_n.items() if not p.get("scanned") and not p.get("flagged")}
        out["boxes"] = _form_links(form_rows, out["values"], blocks, typed,
                                   lambda v: _both_forms_box(pdf, sheets, by_n.get(v["copy_page"]), blocks[v["copy_page"]], v))
    finally:
        pdf.close()
    return out


def _form_links(form_rows: list[dict[str, Any]] | None, values: list[dict[str, Any]], blocks: dict[int, list[str]],
                td: frozenset[int] | set[int] = frozenset(),
                both: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    from doublecheck.app import adapter

    fixed_codes = adapter.own_box_codes()
    got: list[dict[str, Any]] = []
    for r in form_rows or []:
        if not isinstance(r, dict) or not isinstance(r.get("page"), int) \
                or ((str(r.get("form", "")), str(r.get("box", ""))) not in fixed_codes
                    and (not re.fullmatch(r"(?=[A-Z-]*\d)[A-Z0-9-]{2,12}", str(r.get("form", "")))
                         or not re.fullmatch(r"(?:[A-Z]-)?(?:\d{1,2}[A-Za-z]{0,2}(?: [A-Z]{1,2})?|gain)", str(r.get("box", ""))))):
            continue
        key = {"form": str(r.get("form", "")), "box": str(r.get("box", "")), "copy_page": r["page"]}
        if r.get("figure") is None:
            got.append({**key, "why": BOX_HELD})
            continue
        want = _cents(str(r["figure"]).lstrip("-"))
        lines = blocks.get(r["page"], [])
        same = [v for v in values if v.get("copy_page") == r["page"] and v["line"] < len(lines)
                and _cents(lines[v["line"]][v["start"]:v["end"]]) == want]
        if len(same) > 1 and r["page"] in td and (own := _own_spot(lines, key["form"], key["box"], want)):
            line, col = own
            same = sorted((v for v in same if v["line"] == line and v["start"] >= col), key=lambda v: v["start"])[:1] or same
            if both and len(same) == 1 and "x" not in same[0]:
                try:
                    same = [{**same[0], **both(same[0])}]
                except Exception:
                    pass
        if len(same) == 1 and "x" in same[0]:
            v = same[0]
            got.append({**key, "line": v["line"], "page": v["page"], **{k: v[k] for k in ("x", "y", "w", "h")}})
        else:
            got.append({**key, "why": BOX_AMBIGUOUS if len(same) > 1 else BOX_NOT_PLACED})
    return got


def _both_forms_box(pdf: Any, sheets: dict[int, Any], page: dict[str, Any] | None, lines: list[str],
                    v: dict[str, Any]) -> dict[str, Any]:
    from doublecheck.app.adapter import SECOND_READING, _boxes_of

    pic = _pic(pdf, page)
    lines = lines[:lines.index(SECOND_READING)] if SECOND_READING in lines else lines
    if pic is None or v["line"] >= len(lines):
        return {}
    sheet, digits = sheets.setdefault(pic, _Sheet(pdf[pic - 1])), lines[v["line"]][v["start"]:v["end"]]
    cents, found = _cents(digits), []
    for form in _forms(digits):
        starts: list[int] = []
        found += zip(_boxes_of(sheet, form, starts), starts)
    if len(found) != sum(_equal_in(x, cents) for x in lines):
        return {}
    n = sum(_equal_in(x, cents) for x in lines[:v["line"]]) + _equal_in(lines[v["line"]], cents, v["start"])
    place = sorted(found, key=lambda p: p[1])[n][0]
    return {"page": pic, **_box(_whole(sheet, digits, place) if len(place) == 1 else place)}


def _own_spot(lines: list[str], form: str, box: str, want: int) -> tuple[int, int] | None:
    from doublecheck.app import adapter

    got = [(i, col) for f, b, cents, i, col in adapter.box_places(lines) if (f, b) == (form, box) and cents is not None
           and abs(cents) == want]
    return got[0] if len(got) == 1 else None


def _size(pdf: Any, out: dict[str, Any], pic: object) -> None:
    if isinstance(pic, int) and str(pic) not in out["pages"]:
        w, h = pdf[pic - 1].get_size()
        out["pages"][str(pic)] = {"size_pt": [round(float(w), 2), round(float(h), 2)]}


def _values(pdf: Any, sheets: dict[int, Any], by_n: dict[int, dict[str, Any]], blocks: dict[int, list[str]],
            out: dict[str, Any]) -> list[dict[str, Any]]:
    from doublecheck.app.adapter import SECOND_READING

    got: list[dict[str, Any]] = []
    for n, lines in sorted(blocks.items()):
        page = by_n.get(n)
        cut = lines.index(SECOND_READING) if SECOND_READING in lines else len(lines)
        pic = _pic(pdf, page)
        for k, line in enumerate(lines):
            for m in _DIGITS.finditer(line):
                key = {"copy_page": n, "line": k, "start": m.start(), "end": m.end()}
                try:
                    if page is None or pic is None:
                        got.append({**key, "why": NO_PAGE})
                    elif page.get("flagged"):
                        got.append({**key, "why": FLAGGED})
                    elif page.get("scanned"):
                        places = page.get("scan_places")
                        place = (places[k] or {}) if isinstance(places, list) and k < len(places) else {}
                        got.append({**key, "page": pic, **_scan_fig(place, line, _cents(m.group()), m.start())})
                    elif k >= cut:
                        got.append({**key, "why": SECOND})
                    else:
                        sheet = sheets.setdefault(pic, _Sheet(pdf[pic - 1]))
                        box = _value_box(sheet, lines[:cut], k, m.group(), m.start())
                        got.append({**key, **({"page": pic} if "x" in box else {}), **box})
                except Exception:
                    got.append({**key, "why": FAILED})
                _size(pdf, out, got[-1].get("page"))
    return got


def counts(m: dict[str, Any]) -> dict[str, int]:
    rows, values = m.get("rows", []), m.get("values", [])
    return {"rows": len(rows), "amounts_placed": sum(1 for r in rows if "x" in (r.get("amount") or {})),
            "dates_placed": sum(1 for r in rows if "x" in (r.get("date") or {})),
            "figures": len(values), "figures_placed": sum(1 for v in values if "x" in v),
            "form_boxes": len(m.get("boxes", [])), "form_boxes_placed": sum(1 for b in m.get("boxes", []) if "x" in b)}


__all__ = ["TOOL", "UNITS", "counts", "rows_map"]
