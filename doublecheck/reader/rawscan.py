from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Final

_MARK: Final = re.compile(r"(?<=\d)([.,])(\d{2})")
_DIGITS: Final = re.compile(r"\d+")
_CUR: Final = r"(?:[$€£¥]|USD|EUR|GBP|CAD|AUD|CHF)"
_LEFT_MINUS: Final = re.compile(r"(?:^|(?<=[\s,;|\t\"'>:(=]))([-−–])[ \t]*" + _CUR + r"?[ \t]*$|"
                                r"(?:^|(?<=[\s,;|\t\"'>:=]))" + _CUR + r"[ \t]*([-−–])[ \t]*$")
_LEFT_DR: Final = re.compile(r"(?:^|(?<=[\s,;|\t\"'>:(=]))DR[ \t]*" + _CUR + r"?[ \t]*$", re.I)
_LEFT_PAREN: Final = re.compile(r"\([ \t]*" + _CUR + r"?[ \t]*$")
_RIGHT_MINUS: Final = re.compile(r"^[ \t]*" + _CUR + r"?[ \t]*(?:[-−–](?!\d|[.,]\d)|DR\b)", re.I)
_RIGHT_PAREN: Final = re.compile(r"^[ \t]*" + _CUR + r"?[ \t]*\)")
_DEBIT_FIELD: Final = re.compile(r"(?:^|[,;|\t])[ \t]*\"?(?:debit|dr|withdrawal)\"?[ \t]*(?=$|[,;|\t])", re.I | re.M)
_BROKEN: Final = re.compile(r"(?:(?<=[\s>])|^)(\d{1,3}(?:[.,]\d{3})*[.,]\d{0,1}|\d{1,3}(?:,\d{3})*,\d{1,2})"
                            r"[ \t]*\r?\n[ \t]*(\d[\d.,]*)", re.M)
_WHOLE: Final = re.compile(r"^(?:\d{1,3}(?:([.,])\d{3})*|\d+)[.,]\d{2}$")
_MONTH_AFTER: Final = re.compile(r"[-/](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6}[-/]\d{2,4}\b",
                                 re.I)


@dataclass
class Site:
    sizes: tuple[int, ...]
    sign: str
    where: str
    start: int = 0
    end: int = 0


def rejoin(text: str) -> str:

    def fix(m: re.Match[str]) -> str:
        joined = m.group(1) + m.group(2)
        head = re.match(r"^(?:\d{1,3}(?:[.,]\d{3})*[.,]\d{2}|\d+[.,]\d{2})", joined)
        if head and _WHOLE.match(head.group()) and len(head.group()) > len(m.group(1)):
            return joined
        return m.group(0)

    return _BROKEN.sub(fix, text)


def broken_joins(text: str) -> list[tuple[int, list[int]]]:
    out: list[tuple[int, list[int]]] = []
    for m in _BROKEN.finditer(text):
        joined = m.group(1) + m.group(2)
        head = re.match(r"^(?:\d{1,3}(?:[.,]\d{3})*[.,]\d{2}|\d+[.,]\d{2})", joined)
        if head and _WHOLE.match(head.group()) and len(head.group()) > len(m.group(1)):
            sites = sites_in(joined, "")
            if sites:
                out.append((text.count("\n", 0, m.start(1)) + 1, list(sites[0].sizes)))
    return out


def _sizes(text: str, start: int, mark: str, cents: str) -> tuple[list[int], int]:
    i = start
    while i > 0 and text[i - 1].isdigit():
        i -= 1
    core = text[i:start]
    if len(core.lstrip("0")) > 13:
        return [], i
    out = [int(core + cents)]
    widest = i
    before = text[i - 1] if i > 0 else ""
    seps = (",", "'", " ", " ", " ") if mark == "." else (".", "'", " ", " ", " ")
    if before == mark and i >= 2 and text[i - 2].isdigit():
        if len(core) > 2 and re.search(r"(?<![\d.,])\d+$", text[:i - 1]):
            return [int(core[2:] + cents)], i + 2
        return [], i
    if mark == "," and before == "," :
        return [], i
    if mark == "." and before == "." and i >= 2 and text[i - 2].isdigit():
        return [], i
    if len(core) == 3 and before in seps and i >= 2 and text[i - 2].isdigit():
        sep = before
        digits = core
        j = i - 1
        while True:
            k = j
            while k > 0 and text[k - 1].isdigit():
                k -= 1
            grp = text[k:j]
            if not 1 <= len(grp) <= 3:
                break
            if k >= 2 and text[k - 1] in ".," and text[k - 1] != sep and text[k - 2].isdigit():
                break
            if (len(grp) < 3 or k == 0 or not text[k - 1] == sep) and (
                    (len(grp) > 1 and grp[0] == "0") or (k >= 2 and text[k - 1] in "-/:" and text[k - 2].isdigit())):
                break
            digits = grp + digits
            out.append(int(digits + cents))
            widest = k
            if len(grp) == 3 and k >= 2 and text[k - 1] == sep and text[k - 2].isdigit():
                j = k - 1
                continue
            break
    elif before == "." and mark == "," and i >= 2 and text[i - 2].isdigit():
        return [], i
    return out, widest


def sites_in(text: str, where: str, *, decimal_comma_ok: bool = True) -> list[Site]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    found: list[Site] = []
    lines_of: list[int] = []
    for m in _MARK.finditer(text):
        mark, cents = m.group(1), m.group(2)
        end = m.end()
        glued = _DIGITS.match(text, end)
        if glued:
            nxt = text[glued.end():glued.end() + 2]
            if mark == "," or (nxt[:1] in ".," and nxt[1:2].isdigit()):
                continue
        after = text[end:end + 3]
        if after[:1] in (mark,) and after[1:2].isdigit():
            continue
        if re.match(r"\s?%", after) or re.match(r"\d*[eE][-+]?\d", text[end:end + 30]):
            continue
        if mark == ",":
            if not decimal_comma_ok:
                continue
            if after[:1].isdigit() or (after[:1] in "/-:" and after[1:2].isdigit()):
                continue
            if after[:1] in ",." and after[1:2].isdigit():
                continue
            if 1 <= int(cents) <= 31 and _MONTH_AFTER.match(text, end):
                continue
            k = m.start(1)
            while k > 0 and text[k - 1].isdigit():
                k -= 1
            if k >= 2 and text[k - 1] in "/-:" and text[k - 2].isdigit():
                continue
        sizes, s = _sizes(text, m.start(1), mark, cents)
        if not sizes:
            continue
        line_start = text.rfind("\n", 0, s) + 1
        line_end = text.find("\n", end)
        line_end = len(text) if line_end < 0 else line_end
        left = text[line_start:s]
        right = text[end:line_end]
        sign = "+"
        dr = _LEFT_DR.search(left)
        if dr and re.search(r"\d[.,]\d{2}\)?[-−]?$|\)$", left[:dr.start()].rstrip()):
            dr = None
        if _LEFT_MINUS.search(left) or (_LEFT_PAREN.search(left) and _RIGHT_PAREN.match(right)) or dr:
            sign = "-"
        elif _RIGHT_MINUS.match(right):
            sign = "-"
        found.append(Site(tuple(sorted(set(sizes))), sign, where, s, end))
        lines_of.append(line_start)
    by_line: dict[int, list[int]] = {}
    for k, ls in enumerate(lines_of):
        by_line.setdefault(ls, []).append(k)
    for ls, ks in by_line.items():
        le = text.find("\n", ls)
        if all(found[k].sign == "+" for k in ks) and _DEBIT_FIELD.search(text[ls:len(text) if le < 0 else le]):
            found[ks[0]].sign = "-"
    return found


def loose_sizes(text: str, spans: list[tuple[int, int]] | None = None) -> list[int]:
    spans = spans or []
    return [x.sizes[0] for x in sites_in(text, "") if not any(x.start < b and a < x.end for a, b in spans)]


_WEAK: Final = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+\.\d)(?![\d]|[.,]\d)")
_WEAK_MONEY: Final = re.compile(r"(?:[$€£]|USD|EUR|GBP)\s?[-(]?\s?$")


def _weak_cents(tok: str) -> int:
    if "." in tok:
        whole, frac = tok.split(".")
        return int(whole) * 100 + int(frac) * 10
    return int(tok.replace(",", "")) * 100


def weak_sizes(text: str) -> list[int]:
    return [_weak_cents(m.group(1)) for m in _WEAK.finditer(text)]


def weak_sites(text: str) -> list[tuple[int, bool]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for m in _WEAK.finditer(text):
        ls = text.rfind("\n", 0, m.start()) + 1
        out.append((_weak_cents(m.group(1)), bool(_WEAK_MONEY.search(text[ls:m.start()]))))
    return out


def flag_sizes(text: str, spans: list[tuple[int, int]] | None = None) -> list[int]:
    return loose_sizes(text, spans) + [s for s, money in weak_sites(text) if money]


def decode(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def text_sites(raw: bytes) -> list[Site]:
    return sites_in(rejoin(decode(raw).replace("\r\n", "\n").replace("\r", "\n")), "text")


_OFX_NOT_MONEY: Final = frozenset({
    "CURRATE", "FITID", "CORRECTFITID", "SRVRTID", "TRNUID", "ACCTID", "BANKID", "BRANCHID", "BROKERID", "CHECKNUM",
    "REFNUM", "PAYEEID", "SIC", "UNIQUEID", "INTU.BID", "INTU.USERID", "CLIENTUID", "CLTCOOKIE", "SESSCOOKIE",
})
_OFX_TAG_BEFORE: Final = re.compile(r"<([A-Za-z0-9.]+)>[^<>]*$")


def ofx_sites(raw: bytes) -> list[Site]:
    text = rejoin(decode(raw).replace("\r\n", "\n").replace("\r", "\n"))
    out = []
    for s in sites_in(text, "text"):
        m = _OFX_TAG_BEFORE.search(text, max(0, s.start - 200), s.start)
        tag = m.group(1).upper() if m else ""
        if tag in _OFX_NOT_MONEY or tag.startswith("DT"):
            continue
        out.append(s)
    return out


def pdf_sites(raw: bytes) -> list[Site]:
    from pypdf import PdfReader

    out: list[Site] = []
    pdf = PdfReader(io.BytesIO(raw))
    for n, page in enumerate(pdf.pages, start=1):
        plain = sites_in(rejoin(page.extract_text() or ""), f"p{n}")
        try:
            layout = sites_in(rejoin(page.extract_text(extraction_mode="layout") or ""), f"p{n}")
        except Exception:
            layout = []
        minus: dict[tuple[int, ...], int] = {}
        for s in layout:
            if s.sign == "-":
                minus[s.sizes] = minus.get(s.sizes, 0) + 1
        for s in plain:
            if s.sign == "+" and minus.get(s.sizes, 0):
                minus[s.sizes] -= 1
                s.sign = "-"
        out += plain
    return out


_STORY: Final = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")
_SKIP: Final = {"moveFrom", "del", "Fallback"}


def word_paragraphs(xml: bytes) -> list[str]:
    from defusedxml.ElementTree import fromstring

    root = fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    out: list[str] = []

    def walk(el: object, buf: list[str] | None) -> None:
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in _SKIP:
            return
        if tag == "p":
            mine: list[str] = []
            for ch in el:
                walk(ch, mine)
            out.append("".join(mine))
            return
        if tag == "t" and buf is not None:
            buf.append(el.text or "")
        elif tag == "tab" and buf is not None:
            buf.append("\t")
        for ch in el:
            walk(ch, buf)

    walk(root, None)
    return out


def docx_sites(raw: bytes) -> list[Site]:
    out: list[Site] = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in sorted(z.namelist()):
            m = _STORY.match(name)
            if not m:
                continue
            for k, para in enumerate(word_paragraphs(z.read(name)), start=1):
                out += sites_in(para, f"{m.group(1)}:{k}")
    return out


_MONEY_HEAD: Final = re.compile(
    r"\b(amount|amt|debit|credit|balance|total|withdrawal|deposit|payment|charge|fee|price|cost|paid|spent|received|"
    r"expense|income|outflow|inflow|revenue|sales|refund|value|sum|net|gross|betrag|montant|importe|saldo)s?\b", re.I)
_NOT_MONEY_HEAD: Final = re.compile(r"\b(hours?|hrs|units?|qty|quantity|count|days?|miles?|rate|percent|pct|shares?|"
                                    r"phone|tel|fax|zip|postal|account|acct|ref|id|no|num|number|date|posted|dt)\b|%|#", re.I)
_MONEY_FORMAT: Final = re.compile(r"0\.00|[$€£]|\[\$")


@dataclass
class Workbook:
    numbers: list[tuple[str, int, int, float]]
    sites: list[Site]
    money: set[tuple[str, int, int]]
    dates: set[tuple[str, int, int]]


class _Book:
    def __init__(self) -> None:
        self.nums: list[tuple[str, int, int, float]] = []
        self.sites: list[Site] = []
        self.fmts: dict[tuple[str, int, int], str] = {}
        self.texts: list[tuple[str, int, int, str]] = []
        self.dates: set[tuple[str, int, int]] = set()

    def cell(self, v: object, tag: str, r: int, c: int, fmt: str = "") -> None:
        import datetime as dt
        from decimal import Decimal

        if v is None or isinstance(v, bool):
            return
        if isinstance(v, (dt.date, dt.datetime, dt.time)):
            self.nums.append((tag, r, c, 0.0))
            self.dates.add((tag, r, c))
            return
        if isinstance(v, (int, float, Decimal)):
            self.nums.append((tag, r, c, float(v)))
            self.fmts[(tag, r, c)] = fmt or ""
            return
        if isinstance(v, str):
            self.sites += sites_in(v, f"{tag}:{r}:{c}")
            self.texts.append((tag, r, c, v))

    def done(self) -> Workbook:
        heads: dict[tuple[str, int], list[tuple[int, str]]] = {}
        for tag, r, c, t in self.texts:
            if any(ch.isalpha() for ch in t) and not any(ch.isdigit() for ch in t):
                heads.setdefault((tag, c), []).append((r, t))
        money: set[tuple[str, int, int]] = set()
        for tag, r, c, _ in self.nums:
            if (tag, r, c) in self.dates:
                continue
            fmt = self.fmts.get((tag, r, c), "")
            if "%" in re.sub(r'"[^"]*"', "", fmt):
                continue
            above = [t for hr, t in heads.get((tag, c), []) if hr < r]
            head = above[-1] if above else ""
            if _NOT_MONEY_HEAD.search(head) and not _MONEY_HEAD.search(head):
                continue
            if _MONEY_FORMAT.search(fmt) or (_MONEY_HEAD.search(head) and not _NOT_MONEY_HEAD.search(head)):
                money.add((tag, r, c))
        return Workbook(self.nums, self.sites, money, self.dates)


def xlsx_book(raw: bytes) -> Workbook:
    from openpyxl import load_workbook

    book = _Book()
    wb = load_workbook(io.BytesIO(raw), data_only=True)
    for i, ws in enumerate(wb.worksheets, start=1):
        for (r, c), cell in sorted(ws._cells.items()):
            book.cell(cell.value, f"s{i}", r, c, cell.number_format or "")
    return book.done()


def xls_book(raw: bytes) -> Workbook:
    import xlrd

    book = _Book()
    try:
        wb = xlrd.open_workbook(file_contents=raw, formatting_info=True, logfile=io.StringIO(), verbosity=0)
    except xlrd.XLRDError as e:
        from doublecheck.reader.xlscrypt import open_default

        plain = open_default(raw) if "encrypt" in str(e).lower() else None
        if plain is None:
            raise
        wb = xlrd.open_workbook(file_contents=plain, formatting_info=True, logfile=io.StringIO(), verbosity=0)
    for i, sh in enumerate(wb.sheets(), start=1):
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                tag = f"s{i}"
                if cell.ctype == xlrd.XL_CELL_DATE:
                    book.nums.append((tag, r + 1, c + 1, 0.0))
                    book.dates.add((tag, r + 1, c + 1))
                elif cell.ctype == xlrd.XL_CELL_NUMBER:
                    fmt = ""
                    try:
                        fmt = wb.format_map[wb.xf_list[cell.xf_index].format_key].format_str
                    except (IndexError, KeyError, AttributeError):
                        pass
                    book.cell(float(cell.value), tag, r + 1, c + 1, fmt)
                elif cell.ctype == xlrd.XL_CELL_TEXT:
                    book.cell(cell.value, tag, r + 1, c + 1)
    return book.done()


def xlsb_book(raw: bytes) -> Workbook:
    import struct

    from doublecheck.reader.sheets import _records, _rk, _wide

    book = _Book()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = set(z.namelist())
        rels_xml = z.read("xl/_rels/workbook.bin.rels")
        rels: dict[bytes, bytes] = {}
        for m in re.finditer(rb"<Relationship\b[^>]*>", rels_xml):
            el = m.group()
            rid, tgt = re.search(rb'Id="([^"]+)"', el), re.search(rb'Target="([^"]+)"', el)
            if rid and tgt:
                rels[rid.group(1)] = tgt.group(1)
        strings: list[str] = []
        if "xl/sharedStrings.bin" in names:
            strings = [_wide(b, 1)[0] for k, b in _records(z.read("xl/sharedStrings.bin")) if k == 19]
        paths: list[str] = []
        for kind, body in _records(z.read("xl/workbook.bin")):
            if kind == 156:
                rel, _ = _wide(body, 8)
                target = rels.get(rel.encode(), b"").decode()
                paths.append("xl/" + target.lstrip("/").removeprefix("xl/"))
        for i, path in enumerate(paths, start=1):
            r = -1
            tag = f"s{i}"
            for kind, body in _records(z.read(path)):
                if kind == 0:
                    (r,) = struct.unpack_from("<I", body, 0)
                    continue
                if kind not in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 62) or len(body) < 8:
                    continue
                (c,) = struct.unpack_from("<I", body, 0)
                if kind == 2:
                    book.cell(float(_rk(struct.unpack_from("<I", body, 8)[0])), tag, r + 1, c + 1)
                elif kind in (5, 9):
                    book.cell(struct.unpack_from("<d", body, 8)[0], tag, r + 1, c + 1)
                elif kind == 7:
                    (idx,) = struct.unpack_from("<I", body, 8)
                    if idx < len(strings):
                        book.cell(strings[idx], tag, r + 1, c + 1)
                elif kind in (6, 8):
                    book.cell(_wide(body, 8)[0], tag, r + 1, c + 1)
                elif kind == 62:
                    book.cell(_wide(body, 9)[0], tag, r + 1, c + 1)
    return book.done()


__all__ = ["Site", "Workbook", "decode", "docx_sites", "pdf_sites", "rejoin", "sites_in", "text_sites",
           "word_paragraphs", "xls_book", "xlsb_book", "xlsx_book"]
