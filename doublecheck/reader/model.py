from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Final

from doublecheck.reader import amounts, rawscan, tokens

AMOUNT_WORDS: Final = re.compile(
    r"\b(amount|amt|debit|debits|credit|credits|balance|total|totals|withdrawals?|deposits?|payments?|charges?|fees?|"
    r"price|cost|sum|net|gross|value|paid|due|money|spent|received|betrag|montant|importe|saldo|expenses?|spend|spending|"
    r"income|outflows?|inflows?|revenue|sales|refunds?)\b",
    re.IGNORECASE,
)
NOT_MONEY: Final = re.compile(
    r"\b(hours?|hrs|units|unit(?!\s*(?:price|cost|rate|amount|value))|qty|quantity|count|days?|miles?|mileage|pct|percent|rate|shares?|weight|kg|lbs?)\b|%",
    re.IGNORECASE,
)
_NUMBERISH: Final = re.compile(r"^[-+−(]?\s*[$€£]?\s*[-−]?\s*[\d.,\s]*\d[\d.,]*\s*\)?\s*(-|CR|DR)?$", re.I)


ID_HEAD: Final = re.compile(
    r"(?<!\w)(phone|tel|telephone|fax|mobile|zip|zip\s*code|postcode|postal|account|acct|ref|reference|id|ssn|ein|tin|"
    r"check\s*(?:no|num|number|#)|cheque\s*(?:no|num|number)|invoice\s*(?:no|num|number|#))(?!\w)", re.IGNORECASE)


def _spaced(head: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", head)


def not_money(head: str) -> bool:
    head = _spaced(head)
    return bool(NOT_MONEY.search(head)) or (bool(ID_HEAD.search(head)) and not AMOUNT_WORDS.search(head))


def money_header(text: str) -> bool:
    text = _spaced(text)
    return bool(AMOUNT_WORDS.search(text)) and not NOT_MONEY.search(text)


_AMOUNT_CORE: Final = frozenset({
    "amount", "amounts", "amt", "debit", "debits", "credit", "credits", "balance", "bal", "total", "totals", "payment",
    "payments", "deposit", "deposits", "withdrawal", "withdrawals", "charge", "charges", "fee", "fees", "tax", "taxes",
    "betrag", "montant", "importe", "saldo", "soll", "haben", "debe", "haber", "debito", "credito", "sum", "summe",
    "sales", "revenue", "income", "expense", "expenses", "cost", "costs", "price", "refund", "refunds", "outflow",
    "outflows", "inflow", "inflows", "spend", "spent",
})
_AMOUNT_MOD: Final = frozenset({
    "net", "gross", "transaction", "original", "running", "ending", "opening", "closing", "beginning", "available",
    "current", "ledger", "cleared", "transfer", "money", "in", "out", "paid", "received", "usd", "eur", "gbp", "cad",
    "chf", "aud", "the", "of", "and", "or", "local", "base", "home", "en", "eur", "euro", "dollar", "dollars",
})


def amount_heading(head: str) -> bool:
    words = re.findall(r"[a-z]+", _spaced(head).lower())
    return bool(words) and any(w in _AMOUNT_CORE for w in words) and all(
        w in _AMOUNT_CORE or w in _AMOUNT_MOD for w in words)


_MONEYISH: Final = re.compile(
    r"\b(withdrawn|lodged|lodgements?|bedrag|paid|received|spent|money|credited|debited|ingresos?|egresos?|cargos?|"
    r"abonos?|einnahmen?|ausgaben?|entr[ée]es?|sorties?|uitgaven?|ontvangsten?|af|bij|in|out)\b", re.IGNORECASE)

_ROW_DATE: Final = re.compile(
    r"^(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ]\d{1,2}:\d{2}.*)?|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[-/ ]"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[-/ ]\d{2,4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct"
    r"|nov|dec)[a-z]*\.? \d{1,2},? \d{4})$", re.IGNORECASE)

COUNT_LABEL: Final = re.compile(
    r"^\s*(?:quantity|qty|count|number(?:\s+of\b.*)?|no\.?\s+of\b.*|hours?|units?|days?|minutes?|gallons?|miles?|"
    r"items?|pieces?|employees?|headcount|transactions?)\s*:?\s*$", re.IGNORECASE)

_WHOLE_US: Final = re.compile(r"^[-+−(]?\s*[$€£]?\s*[-−]?\s*(?:\d{1,3}(?:,\d{3})+|\d+)\s*\)?\s*(?:-|CR|DR)?$", re.I)
_WHOLE_PLAIN: Final = re.compile(r"^[-+−(]?\s*[$€£]?\s*[-−]?\s*\d+\s*\)?\s*(?:-|CR|DR)?$", re.I)


def whole_amount(text: str, proof: str | None = None) -> int | None:
    t = text.strip()
    if _WHOLE_PLAIN.match(t):
        return amounts.parse(t, whole=True)
    if proof == "." and _WHOLE_US.match(t):
        return amounts.parse(t, whole=True)
    return None


def decimal_mark(text: str) -> str | None:
    m = re.search(r"\d([.,])\d{2}\s*\)?\s*(?:-|CR|DR)?\s*(?:[A-Z]{3})?\s*$", text.strip(), re.I)
    if not m or amounts.parse(text.strip()) is None:
        return None
    return m.group(1)


def file_decimal_proof(text: str) -> str | None:
    us = len(tokens._US_THOUS.findall(text))
    eu = len(tokens._EU_THOUS.findall(text))
    if us and not eu:
        return "."
    if eu and not us:
        return ","
    return None


def numberish(text: str) -> bool:
    return bool(text.strip()) and bool(_NUMBERISH.match(text.strip()))
DATE_WORDS: Final = re.compile(r"\b(date|posted|dt|day)\b", re.IGNORECASE)


class Refusal(Exception):

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code = code
        self.why = why


SENTENCES: Final = {
    "I1": "This kind of file is not one the reader knows; send it as CSV, Excel, PDF, Word, text or a bank download.",
    "I2": "The file's text could not be read without guessing its encoding; export it again as UTF-8 CSV.",
    "I3": "The file is locked with a password or encrypted; send it again without the password.",
    "I4": "A formula in this workbook has no saved value; open it in Excel, let it calculate, save it and send it again.",
    "I5": "The file is over a size limit, unpacks too far, or holds a path outside its own folder; it was not opened.",
    "I6": "The file holds content the reader never runs or follows (a document type declaration, scripts or attachments).",
    "I7": "This is a web page saved under a spreadsheet's name; export it again from the bank as CSV or Excel.",
    "I8": "The reader for this kind of file is not installed on this machine.",
    "I9": "The file is damaged or is not what its contents claim to be, so it could not be read.",
    "I10": "An amount in this file has more than two decimals, so it is not whole cents; nothing was rounded.",
    "I11": "The file took longer than the reader's time limit to read, so it was stopped and nothing of it was used.",
    "I12": "Some numbers in this file read either as one amount or as two separate cells, so its columns cannot be told "
           "apart without guessing; export it again as Excel, or send it to the program's engineer.",
    "I13": "An amount in this workbook has more digits than a spreadsheet number holds exactly; nothing was rounded.",
    "I14": "Some numbers in this file could not be matched to what the reader read, so none of the file was used; send "
           "the file to the program's engineer.",
    "I15": "This file can be read as a table in two different ways, so its columns cannot be told apart without "
           "guessing; export it again with one delimiter.",
    "I16": "This download is from an investment account (holdings, trades, units and prices), which the reader does not "
           "take; send that account's statement as PDF or CSV.",
}


def refuse(code: str) -> Refusal:
    return Refusal(code, SENTENCES[code])


@dataclass
class Row:
    at: int
    cells: list[str]
    amounts: dict[int, tuple[int, str]] = field(default_factory=dict)
    out_cols: dict[int, int] = field(default_factory=dict)
    hidden: bool = False
    from_number: set[int] = field(default_factory=set)
    signed_by: set[int] = field(default_factory=set)


@dataclass
class Part:
    label: str
    kind: str
    rows: list[Row] = field(default_factory=list)
    hidden: bool = False
    tag: str = ""
    hidden_cols: set[int] = field(default_factory=set)


@dataclass
class Read:
    kind: str
    parts: list[Part] = field(default_factory=list)
    flags: list[tuple[str, str, int, int]] = field(default_factory=list)
    notes: Counter[str] = field(default_factory=Counter)
    detected: dict[str, str] = field(default_factory=dict)
    scan_pages: list[tuple[int, bytes, int | None, int]] = field(default_factory=list)
    members: list[tuple[str, bytes]] = field(default_factory=list)
    statements: list[dict[str, object]] = field(default_factory=list)
    raw_texts: list[tuple[str, str]] = field(default_factory=list)
    tally: list[int] = field(default_factory=list)
    classes: Counter[str] = field(default_factory=Counter)
    placed: dict[tuple[str, int, int], str] = field(default_factory=dict)


_SIGN_HEAD: Final = re.compile(r"^\s*(sign|\+/-|-/\+|dr/cr|cr/dr|d/c|c/d|db/cr|debit/credit|credit/debit)\s*$", re.I)
_SIGN_CELL: Final = {"-": -1, "+": 1, "DR": -1, "CR": 1, "D": -1, "C": 1, "DB": -1}
_SIGN_WORD_HEAD: Final = re.compile(r"^\s*(transaction type|details|debit or credit|credit or debit|"
                                    r"(?:dr/cr|cr/dr|debit/credit|credit/debit|credit debit|debit credit)[ _]indicator)\s*$",
                                    re.I)
_SIGN_WORD: Final = {"DEBIT": -1, "CREDIT": 1, "DR": -1, "CR": 1}


def _is_header(rec: list[str]) -> bool:
    cells = [c for c in rec if c.strip()]
    return len(cells) >= 2 and any(any(ch.isalpha() for ch in c) for c in cells) and all(
        amounts.parse(c) is None and not tokens.find(c) and not numberish(c) and not _DATEISH.search(c)
        for c in cells)


_DATEISH: Final = re.compile(r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}\b")


def _flag(flags: list[tuple[str, str, int, int]], tally: list[int] | None, notes: Counter[str], kind: str,
          label: str, row: int, col: int, toks: list[int]) -> None:
    flags.extend((kind, label, row, col) for _ in range(max(1, len(toks))))
    notes["numbers_flagged_not_understood"] += 1
    if tally is not None:
        tally.extend(toks)


def grid_part(label: str, kind: str, tag: str, records: list[list[str]], *, hidden_rows: set[int] | None = None,
              notes: Counter[str] | None = None, flags: list[tuple[str, str, int, int]] | None = None,
              tally: list[int] | None = None, dec: str = "us") -> Part:
    notes = notes if notes is not None else Counter()
    flags = flags if flags is not None else []
    part = Part(label, kind, tag=tag)
    width = max((len(r) for r in records), default=0)
    two_dec: Counter[tuple[int, int]] = Counter()
    marks: dict[tuple[int, int], set[str]] = {}
    filled: Counter[tuple[int, int]] = Counter()
    not_sign_word: set[tuple[int, int]] = set()
    two_row: set[int] = set()
    seg = 0
    prev_head = False
    for rec in records:
        if _is_header(rec):
            seg += 1
            if prev_head:
                two_row.add(seg)
            prev_head = True
            continue
        if any(x.strip() for x in rec):
            prev_head = False
        for c, text in enumerate(rec, start=1):
            if text.strip() and text.strip().upper() not in _SIGN_WORD:
                not_sign_word.add((seg, c))
            if text.strip():
                filled[(seg, c)] += 1
            if amounts.parse(text.strip()) is not None:
                two_dec[(seg, c)] += 1
                mark = decimal_mark(text)
                if mark:
                    marks.setdefault((seg, c), set()).add(mark)
    file_proof = file_decimal_proof("\n".join(",".join(r) for r in records))

    def proof_of(key: tuple[int, int]) -> str | None:
        seen = marks.get(key, set())
        col = next(iter(seen)) if len(seen) == 1 else None
        if len(seen) > 1 or (col and file_proof and col != file_proof):
            return None
        return col or file_proof
    header: dict[int, str] = {}
    seg = 0
    for i, rec in enumerate(records, start=1):
        row = Row(i, list(rec), hidden=bool(hidden_rows and i in hidden_rows))
        if _is_header(rec):
            header = {c: t for c, t in enumerate(rec, start=1) if t.strip()}
            seg += 1
            part.rows.append(row)
            continue
        for c, text in enumerate(rec, start=1):
            money_col = money_header(header.get(c, ""))
            t = text.strip()
            if t.startswith("'") and amounts.parse(t[1:]) is not None:
                t = t[1:]
                notes["amounts_behind_an_apostrophe"] += 1
            cents = amounts.parse(t)
            if cents is not None and not not_money(header.get(c, "")):
                row.amounts[c] = (cents, text)
                row.cells[c - 1] = amounts.canonical(cents)
                continue
            others = filled[(seg, c)] - 1
            proved = (amount_heading(header.get(c, "")) and not not_money(header.get(c, "")) and seg not in two_row
                      and any(_ROW_DATE.match(x.strip()) for x in rec)
                      and others > 0 and 2 * two_dec[(seg, c)] > others
                      and not any(COUNT_LABEL.match(x) for x in rec))
            whole = whole_amount(t, proof_of((seg, c))) if proved else None
            if whole is not None:
                row.amounts[c] = (whole, text)
                row.cells[c - 1] = amounts.canonical(whole)
                notes["whole_number_amounts_in_money_columns"] += 1
                continue
            found = rawscan.flag_sizes(text)
            in_amount_col = ((two_dec[(seg, c)] > 0 or amount_heading(header.get(c, ""))
                              or bool(_MONEYISH.search(_spaced(header.get(c, "")))))
                             and not not_money(header.get(c, "")))
            if found or ((money_col or in_amount_col) and numberish(text) and not amounts.sci(text)):
                _flag(flags, tally, notes, "unread_money", label, i, c, found or rawscan.weak_sizes(text))
        _signs(row, header, label, flags, tally, notes,
               word_ok={c for c in header if (seg, c) not in not_sign_word})
        part.rows.append(row)
    column_passes(part, width, notes, flags)
    return part


def _signs(row: Row, header: dict[int, str], label: str, flags: list[tuple[str, str, int, int]],
           tally: list[int] | None, notes: Counter[str], word_ok: set[int] | None = None) -> None:
    sign_cols = [c for c, h in header.items() if _SIGN_HEAD.match(h)]
    for sc in sign_cols:
        mark = row.cells[sc - 1].strip().upper() if sc <= len(row.cells) else ""
        if mark not in _SIGN_CELL:
            continue
        left = [c for c in sorted(row.amounts) if c < sc and not _BALANCE_HEAD.search(header.get(c, ""))]
        if not left:
            right = [c for c in sorted(row.amounts) if c > sc and not _BALANCE_HEAD.search(header.get(c, ""))]
            left = right if len(right) == 1 else []
        if not left:
            continue
        c = left[-1]
        cents, printed = row.amounts[c]
        if cents < 0:
            del row.amounts[c]
            _flag(flags, tally, notes, "unread_money", label, row.at, c, [abs(cents)])
            notes["sign_column_conflicts_flagged"] += 1
            continue
        cents *= _SIGN_CELL[mark]
        if cents < 0:
            row.signed_by.add(c)
        row.amounts[c] = (cents, printed)
        row.cells[c - 1] = amounts.canonical(cents)
        notes["signs_applied_from_a_sign_column"] += 1
    word_cols = [] if sign_cols else [c for c, h in header.items() if _SIGN_WORD_HEAD.match(h)
                                      and (word_ok is None or c in word_ok)]
    for sc in word_cols[:1]:
        mark = row.cells[sc - 1].strip().upper() if sc <= len(row.cells) else ""
        if mark not in _SIGN_WORD:
            continue
        own = [c for c in sorted(row.amounts) if not _BALANCE_HEAD.search(header.get(c, ""))]
        if len(own) != 1:
            continue
        c = own[0]
        cents, printed = row.amounts[c]
        if cents < 0 and _SIGN_WORD[mark] < 0:
            notes["signs_agreeing_with_a_debit_credit_column"] += 1
            continue
        if cents < 0:
            del row.amounts[c]
            _flag(flags, tally, notes, "unread_money", label, row.at, c, [abs(cents)])
            notes["sign_column_conflicts_flagged"] += 1
            continue
        cents *= _SIGN_WORD[mark]
        if cents < 0:
            row.signed_by.add(c)
        row.amounts[c] = (cents, printed)
        row.cells[c - 1] = amounts.canonical(cents)
        notes["signs_applied_from_a_debit_credit_column"] += 1
    if sign_cols or word_cols:
        return
    loose_marks = [k for k, x in enumerate(row.cells, start=1)
                   if k not in row.amounts and x.strip().rstrip(".").upper() in ("DR", "CR")]
    if loose_marks:
        for c in [c for c in sorted(row.amounts) if not _BALANCE_HEAD.search(header.get(c, ""))]:
            cents, printed = row.amounts.pop(c)
            row.cells[c - 1] = printed
            _flag(flags, tally, notes, "unread_money", label, row.at, c, [abs(cents)])
            notes["signs_in_another_cell_flagged"] += 1
        return
    for c in sorted(row.amounts):
        nxt = row.cells[c].strip().upper() if c < len(row.cells) else ""
        if nxt in _SIGN_CELL and not header.get(c + 1):
            cents, printed = row.amounts.pop(c)
            row.cells[c - 1] = printed
            _flag(flags, tally, notes, "unread_money", label, row.at, c, [abs(cents)])
            notes["signs_in_the_next_cell_flagged"] += 1


_BALANCE_HEAD: Final = re.compile(r"\b(balance|bal|saldo)\b", re.I)


def column_passes(part: Part, width: int, notes: Counter[str], flags: list[tuple[str, str, int, int]]) -> None:
    for c in range(1, width + 1):
        texts = [(row, row.cells[c - 1].strip()) for row in part.rows if c <= len(row.cells) and c not in row.amounts]
        for row, t in texts:
            if amounts.sci(t):
                flags.append(("sci", part.label, row.at, c))
        ids = [(row, t) for row, t in texts if t.isdigit()]
        if len(ids) >= 5:
            longest = max(len(t) for _, t in ids)
            if longest >= 5:
                for row, t in ids:
                    if len(t) < longest:
                        flags.append(("lead0", part.label, row.at, c))
        dates = [(row, amounts.slash_date(t)) for row, t in texts]
        dates = [(row, d) for row, d in dates if d is not None]
        if not dates:
            continue
        first_big = any(d[0] > 12 for _, d in dates)
        second_big = any(d[1] > 12 for _, d in dates)
        if first_big and not second_big:
            for row, (dd, mm, _, yy) in dates:
                year = yy if len(yy) == 4 else None
                if year is None or not 1 <= mm <= 12:
                    continue
                row.cells[c - 1] = f"{year}-{mm:02d}-{dd:02d}"
                notes["dates_day_first_written_iso"] += 1
            notes["date_columns_day_first"] += 1
        elif not first_big and not second_big:
            notes["date_columns_day_month_ambiguous_left_as_printed"] += 1
        elif first_big and second_big:
            notes["date_columns_mixed_left_as_printed"] += 1


def lines_part(label: str, tag: str, lines: list[str], notes: Counter[str],
               flags: list[tuple[str, str, int, int]] | None = None, tally: list[int] | None = None,
               dec: str = "us", hidden_lines: set[int] | None = None) -> Part:
    part = Part(label, "lines", tag=tag)
    for i, line in enumerate(lines, start=1):
        found = amounts.in_text(line, [], dec)
        if hidden_lines and i in hidden_lines and found:
            notes["hidden_figures_flagged"] += len(found)
            found = []
        spans = [(a, b) for a, b, _, _ in found]
        loose = rawscan.flag_sizes(line, spans)
        if loose:
            notes["numbers_flagged_not_understood"] += len(loose)
            if flags is not None:
                flags.extend(("unread_money", label, i, 0) for _ in loose)
            if tally is not None:
                tally.extend(loose)
        text = line
        row = Row(i, [], hidden=bool(hidden_lines and i in hidden_lines))
        for j, (a, b, printed, cents) in reversed(list(enumerate(found, start=1))):
            mark = re.search(r"\s?(?:CR|DR)$", printed, re.I)
            lead = re.match(r"(?:CR|DR)", printed, re.I)
            text = (text[:a] + (lead.group() if lead else "") + "@" + _letters(j) + (mark.group().strip() if mark else "")
                    + text[b:])
        row.cells = [text] + [amounts.canonical(c) for _, _, _, c in found]
        for j, (_, _, printed, cents) in enumerate(found, start=1):
            row.amounts[j] = (cents, printed)
            row.out_cols[j] = j + 1
        part.rows.append(row)
        notes["lines"] += 1
    return part


def _letters(n: int) -> str:
    out = ""
    while n > 0:
        n, rest = divmod(n - 1, 26)
        out = chr(ord("a") + rest) + out
    return out


letters = _letters

__all__ = ["AMOUNT_WORDS", "DATE_WORDS", "Part", "Read", "Refusal", "Row", "SENTENCES", "column_passes",
           "grid_part", "letters", "lines_part", "refuse"]
