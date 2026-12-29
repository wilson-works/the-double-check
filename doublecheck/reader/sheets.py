from __future__ import annotations

import datetime as dt
import io
import re
import struct
import zipfile
from collections import Counter
from decimal import Decimal
from typing import Final

from doublecheck.reader import amounts, rawscan, tokens
from doublecheck.reader.limits import check_zip, no_doctype
from doublecheck.reader.model import (DATE_WORDS, NOT_MONEY, not_money, Part, Read, Row, column_passes, money_header, numberish,
                                   amount_heading, refuse, whole_amount)

_MONEY_FMT: Final = re.compile(r"0\.00|[$€£]|\[\$")


def _decimals(fmt: str) -> int:
    first = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", fmt.split(";")[0])
    m = re.search(r"\.(0+)", first)
    return len(m.group(1)) if m else 0


_ERRORS: Final = frozenset({"#REF!", "#DIV/0!", "#N/A", "#VALUE!", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!",
                            "#GETTING_DATA", "#ERR"})


def _percent(fmt: str) -> bool:
    return "%" in re.sub(r'"[^"]*"|\\.', "", fmt or "")


class _Sheet:

    def __init__(self, label: str, tag: str, hidden: bool, notes: Counter[str],
                 flags: list[tuple[str, str, int, int]] | None = None, read: Read | None = None) -> None:
        self.part = Part(label, "sheet", hidden=hidden, tag=tag)
        self.header: dict[int, str] = {}
        self.notes = notes
        self.flags = flags if flags is not None else []
        self.read = read
        self._at = (0, 0)

    def _flag(self, kind: str = "unread_money", toks: list[int] | None = None) -> None:
        self.flags.append((kind, self.part.label, *self._at))
        self.notes["numbers_flagged_not_understood"] += 1
        if self.read is not None:
            self.read.classes["flagged"] += 1
            self.read.tally.extend(toks or [])
            self.read.placed[(self.part.tag, *self._at)] = "flagged"

    def _class(self, name: str) -> None:
        if self.read is not None:
            self.read.classes[name] += 1
            self.read.placed[(self.part.tag, *self._at)] = name

    def row(self, r: int, values: list[tuple[object, str]], hidden: bool, money_fmt_known: bool = True) -> None:
        row = Row(r, [""] * len(values), hidden=hidden)
        texts = [v for v, _ in values if v is not None and not (isinstance(v, str) and not v.strip())]
        if len(texts) >= 2 and all(isinstance(v, str) and amounts.parse(v) is None and not tokens.find(v) and not numberish(v)
                                   for v in texts) and any(any(ch.isalpha() for ch in str(v)) for v in texts):
            self.header = {c: str(v) for c, (v, _) in enumerate(values, start=1) if isinstance(v, str) and v.strip()}
        for c, (v, fmt) in enumerate(values, start=1):
            head = self.header.get(c, "")
            self._at = (r, c)
            if isinstance(v, str) and self.read is not None:
                self.read.raw_texts.append((v, "us"))
            text, cents = self.cell(v, fmt, head, money_fmt_known)
            row.cells[c - 1] = text
            if cents is not None:
                row.amounts[c] = (cents, text if not isinstance(v, str) else v)
                if not isinstance(v, str):
                    row.from_number.add(c)
        self.part.rows.append(row)

    def cell(self, v: object, fmt: str, head: str, money_fmt_known: bool) -> tuple[str, int | None]:
        if v is None:
            return "", None
        if isinstance(v, bool):
            if money_header(head):
                self._flag()
            return ("TRUE" if v else "FALSE"), None
        if isinstance(v, (dt.datetime, dt.date, dt.time)):
            if money_header(head):
                self._flag()
            else:
                self._class("date")
            if isinstance(v, dt.datetime):
                return (v.date().isoformat() if v.time() == dt.time() else v.isoformat(sep=" ")), None
            return v.isoformat(), None
        if isinstance(v, (int, float, Decimal)):
            return self.number(v, fmt, head, money_fmt_known)
        text = str(v)
        t = text.strip()
        if t.upper() in _ERRORS:
            self.flags.append(("error_value", self.part.label, *self._at))
            self.notes["error_values_flagged"] += 1
            return text, None
        if t.startswith("'") and amounts.parse(t[1:]) is not None:
            t = t[1:]
            self.notes["amounts_behind_an_apostrophe"] += 1
        cents = amounts.parse(t)
        if cents is not None and not not_money(head):
            self.notes["amounts_stored_as_text"] += 1
            self._class("amount")
            return amounts.canonical(cents), cents
        whole = None
        if whole is not None:
            self.notes["whole_number_amounts_in_money_columns"] += 1
            self._class("amount")
            return amounts.canonical(whole), whole
        found = rawscan.loose_sizes(text)
        if found or (money_header(head) and numberish(text) and not amounts.sci(text)):
            self._flag(toks=found or rawscan.weak_sizes(text))
        return text, None

    def number(self, v: float | int | Decimal, fmt: str, head: str, money_fmt_known: bool) -> tuple[str, int | None]:
        other_unit = not_money(head)
        date_head = bool(DATE_WORDS.search(head)) and not money_header(head)
        percent = money_fmt_known and _percent(fmt)
        money = (not other_unit and not percent and not date_head
                 and (money_header(head) or (money_fmt_known and bool(_MONEY_FMT.search(fmt or "")))))
        plain = str(int(v)) if float(v).is_integer() and abs(v) < 2**53 else (repr(v) if isinstance(v, float) else str(v))
        if percent:
            self._class("percent")
            return plain, None
        if (money and float(v).is_integer() and not amount_heading(head)
                and not (money_fmt_known and bool(_MONEY_FMT.search(fmt or "")))):
            self._flag()
            self.notes["whole_numbers_under_a_code_or_count_heading_flagged"] += 1
            return plain, None
        if money:
            if abs(v) >= 10**13:
                raise refuse("I13")
            cents, sub_cent = amounts.number_cents(v)
            if sub_cent and not _float_noise(v):
                self._flag()
                self.notes["amounts_with_part_cents_flagged"] += 1
                return plain, None
            if money_fmt_known and fmt and fmt != "General" and amounts.shown_cents(v, _decimals(fmt)) != cents:
                self.notes["amounts_shown_otherwise_stored_value_used"] += 1
            self._class("amount")
            return amounts.canonical(cents), cents
        if date_head:
            if float(v).is_integer() and 20000 <= v <= 80000:
                self.notes["dates_stored_as_serial_numbers"] += 1
                self._class("date")
                return (dt.date(1899, 12, 30) + dt.timedelta(days=int(v))).isoformat(), None
            if money_fmt_known and _MONEY_FMT.search(fmt or ""):
                self._flag()
                return plain, None
        if other_unit:
            self._class("quantity")
            return plain, None
        if float(v).is_integer():
            self._class("identifier_or_whole_number")
            return plain, None
        if money_fmt_known and "#,##0" in (fmt or ""):
            self._flag()
            return plain, None
        self._flag()
        self.notes["numbers_kind_unknown_flagged"] += 1
        return plain, None


def _float_noise(v: float | int | Decimal) -> bool:
    if not isinstance(v, float):
        return False
    return abs(v * 100 - round(v * 100)) < 1e-6


def _finish(read: Read, sheet: _Sheet, hidden_cols: set[int]) -> None:
    part = sheet.part
    width = max((len(r.cells) for r in part.rows), default=0)
    for row in part.rows:
        row.cells += [""] * (width - len(row.cells))
    column_passes(part, width, read.notes, read.flags)
    part.hidden_cols = set(hidden_cols)
    if hidden_cols:
        read.notes["hidden_columns_read"] += len(hidden_cols)
    read.notes["hidden_rows_read"] += sum(1 for r in part.rows if r.hidden)
    if part.hidden:
        read.notes["hidden_sheets_read"] += 1
    read.parts.append(part)


def read_xlsx(raw: bytes) -> Read:
    from openpyxl import load_workbook
    from openpyxl.utils import column_index_from_string
    from openpyxl.worksheet.formula import ArrayFormula

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        check_zip(z)
        names = set(z.namelist())
        for n in names:
            no_doctype(z.read(n))
    read = Read("xlsx")
    if "xl/vbaProject.bin" in names:
        read.notes["macros_present_never_run"] += 1
        read.kind = "xlsm"
    if any(n.startswith("xl/externalLinks/") for n in names):
        read.notes["external_links_never_followed"] += 1
    if any(n.startswith("xl/comments") for n in names):
        read.notes["cell_comments_not_carried"] += 1
    try:
        values = load_workbook(io.BytesIO(raw), data_only=True)
        formulas = load_workbook(io.BytesIO(raw), data_only=False)
    except Exception:
        raise refuse("I9") from None
    cells = 0
    for i, (ws, wf) in enumerate(zip(values.worksheets, formulas.worksheets), start=1):
        sheet = _Sheet(ws.title, f"s{i}", ws.sheet_state != "visible", read.notes, read.flags, read)
        hidden_cols: set[int] = set()
        for key, dim in ws.column_dimensions.items():
            if dim.hidden:
                lo = dim.min or column_index_from_string(key)
                hi = dim.max or lo
                hidden_cols.update(range(lo, hi + 1))
        merged = list(ws.merged_cells.ranges)
        if merged:
            read.notes["merged_ranges_value_kept_once"] += len(merged)
        held = [k for k, cell in ws._cells.items() if cell.value is not None]
        held += [k for k, cell in wf._cells.items() if cell.value is not None]
        max_row = max((r for r, _ in held), default=0)
        max_col = max((c for _, c in held), default=0)
        cells += max_row * max_col
        if cells > 5_000_000:
            raise refuse("I5")
        for r in range(1, max_row + 1):
            vals: list[tuple[object, str]] = []
            for c in range(1, max_col + 1):
                cv = ws.cell(row=r, column=c)
                fv = wf.cell(row=r, column=c).value
                formula = isinstance(fv, ArrayFormula) or (isinstance(fv, str) and fv.startswith("="))
                if formula and cv.value is None:
                    raise refuse("I4")
                if formula:
                    read.notes["formula_cells_saved_value_used"] += 1
                vals.append((cv.value, cv.number_format or ""))
            hidden = bool(ws.row_dimensions[r].hidden) if r in ws.row_dimensions else False
            sheet.row(r, vals, hidden)
        _finish(read, sheet, hidden_cols)
    return read


def read_xls(raw: bytes) -> Read:
    try:
        import xlrd
    except ImportError:
        raise refuse("I8") from None
    from doublecheck.reader.xlscrypt import open_default

    opened = False
    try:
        book = xlrd.open_workbook(file_contents=raw, formatting_info=True, logfile=io.StringIO(), verbosity=0)
    except xlrd.XLRDError as e:
        if "encrypt" not in str(e).lower():
            raise refuse("I9") from None
        plain = open_default(raw)
        if plain is None:
            raise refuse("I3") from None
        try:
            book = xlrd.open_workbook(file_contents=plain, formatting_info=True, logfile=io.StringIO(), verbosity=0)
        except Exception:
            raise refuse("I9") from None
        opened = True
    except Exception:
        raise refuse("I9") from None
    read = Read("xls")
    if opened:
        read.notes["write_protected_opened_with_excels_built_in_password"] += 1
    for i, sh in enumerate(book.sheets(), start=1):
        sheet = _Sheet(sh.name, f"s{i}", sh.visibility != 0, read.notes, read.flags, read)
        hidden_cols = {c for c, info in sh.colinfo_map.items() if info.hidden}
        if sh.merged_cells:
            read.notes["merged_ranges_value_kept_once"] += len(sh.merged_cells)
        for r in range(sh.nrows):
            vals: list[tuple[object, str]] = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                fmt = ""
                try:
                    fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str
                except (IndexError, KeyError, AttributeError):
                    pass
                if cell.ctype == xlrd.XL_CELL_DATE:
                    v: object = xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    v = None
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    v = bool(cell.value)
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    v = xlrd.error_text_from_code.get(cell.value, "#ERR")
                else:
                    v = cell.value
                vals.append((v, fmt))
            info = sh.rowinfo_map.get(r)
            sheet.row(r + 1, vals, bool(info and info.hidden))
        _finish(read, sheet, {c + 1 for c in hidden_cols})
    return read


def _records(data: bytes):
    i, n = 0, len(data)
    while i < n:
        t = data[i]
        i += 1
        kind = t & 0x7F
        if t & 0x80:
            if i >= n:
                raise refuse("I9")
            kind |= (data[i] & 0x7F) << 7
            i += 1
        size = 0
        for shift in (0, 7, 14, 21):
            if i >= n:
                raise refuse("I9")
            b = data[i]
            i += 1
            size |= (b & 0x7F) << shift
            if not b & 0x80:
                break
        if i + size > n:
            raise refuse("I9")
        yield kind, data[i:i + size]
        i += size


def _wide(body: bytes, at: int) -> tuple[str, int]:
    (cch,) = struct.unpack_from("<I", body, at)
    if cch == 0xFFFFFFFF:
        return "", at + 4
    end = at + 4 + 2 * cch
    if end > len(body):
        raise refuse("I9")
    return body[at + 4:end].decode("utf-16-le", errors="strict"), end


def _rk(v: int) -> float | int | Decimal:
    x100, is_int = v & 1, v & 2
    if is_int:
        num: float | int = struct.unpack("<i", struct.pack("<I", v))[0] >> 2
    else:
        num = struct.unpack("<d", struct.pack("<Q", (v & 0xFFFFFFFC) << 32))[0]
    if x100:
        if isinstance(num, int):
            return Decimal(num) / 100
        return Decimal(repr(num)) / 100
    return num


_BUILTIN: Final = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 5: '"$"#,##0_);("$"#,##0)',
    6: '"$"#,##0_);[Red]("$"#,##0)', 7: '"$"#,##0.00_);("$"#,##0.00)', 8: '"$"#,##0.00_);[Red]("$"#,##0.00)',
    9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??", 14: "mm-dd-yy", 15: "d-mmm-yy", 16: "d-mmm",
    17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss", 22: "m/d/yy h:mm",
    37: "#,##0 ;(#,##0)", 38: "#,##0 ;[Red](#,##0)", 39: "#,##0.00;(#,##0.00)", 40: "#,##0.00;[Red](#,##0.00)",
    44: r'_("$"* #,##0.00_);_("$"* \(#,##0.00\);_("$"* "-"??_);_(@_)', 45: "mm:ss", 46: "[h]:mm:ss",
    47: "mmss.0", 48: "##0.0E+0", 49: "@",
}


def date_format(fmt: str) -> bool:
    bare = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", fmt.split(";")[0]).lower()
    return bool(re.search(r"[dy]|m(?!.*[hs])", bare)) and not re.search(r"[0#]", bare) and bare != "general"


def _xlsb_styles(data: bytes) -> list[str]:
    custom: dict[int, str] = {}
    xfs: list[str] = []
    in_cell_xfs = False
    for kind, body in _records(data):
        if kind == 44:
            (ifmt,) = struct.unpack_from("<H", body, 0)
            custom[ifmt] = _wide(body, 2)[0]
        elif kind == 617:
            in_cell_xfs = True
        elif kind == 618:
            in_cell_xfs = False
        elif kind == 47 and in_cell_xfs:
            (ifmt,) = struct.unpack_from("<H", body, 2)
            xfs.append(custom.get(ifmt, _BUILTIN.get(ifmt, "")))
    return xfs


def read_xlsb(raw: bytes) -> Read:
    import xml.etree.ElementTree as ET

    from defusedxml import DefusedXmlException
    from defusedxml.ElementTree import fromstring

    read = Read("xlsb")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            check_zip(z)
            names = set(z.namelist())
            for n in names:
                if not n.endswith(".bin"):
                    no_doctype(z.read(n))
            rels_xml = z.read("xl/_rels/workbook.bin.rels")
            no_doctype(rels_xml)
            try:
                rel_els = list(fromstring(rels_xml, forbid_dtd=True))
            except DefusedXmlException:
                raise refuse("I6") from None
            rels = {el.get("Id"): el.get("Target", "") for el in rel_els}
            styles_at = next((el.get("Target", "") for el in rel_els if el.get("Type", "").endswith("/styles")), None)
            xfs: list[str] | None = None
            if styles_at is not None:
                xfs = _xlsb_styles(z.read("xl/" + styles_at.lstrip("/").removeprefix("xl/")))
            else:
                read.notes["xlsb_has_no_styles_money_by_header"] += 1
            strings: list[str] = []
            if "xl/sharedStrings.bin" in names:
                for kind, body in _records(z.read("xl/sharedStrings.bin")):
                    if kind == 19:
                        strings.append(_wide(body, 1)[0])
            sheets: list[tuple[str, bool, str]] = []
            for kind, body in _records(z.read("xl/workbook.bin")):
                if kind == 156:
                    state, _ = struct.unpack_from("<II", body, 0)
                    rel, at = _wide(body, 8)
                    name, _ = _wide(body, at)
                    sheets.append((name, state != 0, "xl/" + rels.get(rel, "").lstrip("/").removeprefix("xl/")))
            if "xl/vbaProject.bin" in names:
                read.notes["macros_present_never_run"] += 1
            for i, (name, hidden, path) in enumerate(sheets, start=1):
                sheet = _Sheet(name, f"s{i}", hidden, read.notes, read.flags, read)
                rows: dict[int, dict[int, tuple[object, str]]] = {}
                hidden_rows: set[int] = set()
                r = -1
                for kind, body in _records(z.read(path)):
                    if kind == 0:
                        (r,) = struct.unpack_from("<I", body, 0)
                        if len(body) >= 12 and body[11] & 0x10:
                            hidden_rows.add(r)
                        continue
                    if kind not in (2, 5, 6, 7, 8, 9, 10, 11, 4, 3, 62):
                        continue
                    c, style = struct.unpack_from("<II", body, 0)
                    xf = style & 0xFFFFFF
                    fmt = ""
                    if xfs is not None:
                        if xf >= len(xfs):
                            raise refuse("I9")
                        fmt = xfs[xf]
                    v: object
                    if kind == 2:
                        v = _rk(struct.unpack_from("<I", body, 8)[0])
                    elif kind in (5, 9):
                        v = struct.unpack_from("<d", body, 8)[0]
                    elif kind == 7:
                        (idx,) = struct.unpack_from("<I", body, 8)
                        if idx >= len(strings):
                            raise refuse("I9")
                        v = strings[idx]
                    elif kind in (6, 8):
                        v = _wide(body, 8)[0]
                    elif kind == 62:
                        v = _wide(body, 9)[0]
                    elif kind in (4, 10):
                        v = bool(body[8])
                    else:
                        v = "#ERR"
                    if kind in (8, 9, 10, 11):
                        read.notes["formula_cells_saved_value_used"] += 1
                    if r < 0:
                        raise refuse("I9")
                    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) and fmt and date_format(fmt):
                        if not 0 <= float(v) < 2_958_466:
                            raise refuse("I9")
                        v = dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))
                        read.notes["dates_read_by_format"] += 1
                    rows.setdefault(r, {})[c] = (v, fmt)
                width = max((max(cs) + 1 for cs in rows.values() if cs), default=0)
                for rr in sorted(rows):
                    vals = [rows[rr].get(c, (None, "")) for c in range(width)]
                    sheet.row(rr + 1, vals, rr in hidden_rows, money_fmt_known=xfs is not None)
                _finish(read, sheet, set())
    except (KeyError, struct.error, UnicodeDecodeError, zipfile.BadZipFile, ET.ParseError):
        raise refuse("I9") from None
    return read


__all__ = ["read_xls", "read_xlsb", "read_xlsx"]
