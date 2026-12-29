from __future__ import annotations

import csv
import hashlib
import io
import random
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Final

from doublecheck.ocrtrial.amounts import fmt

W: Final = 2550
H: Final = 3300
PITCH: Final = 75
KINDS: Final = ("statement", "brokerage", "packet", "taxform", "ledger", "depreciation", "payroll", "handwritten")
FLOORS: Final = {"statement": 2100, **{k: 300 for k in KINDS if k != "statement"}}
_BANKS: Final = ("Qxford Savings Bank", "Brindleford Credit Union", "Zelmira Trust Co.", "Ostavel Card Services")
_PEOPLE: Final = ("Jordan Quillfeather", "Marlo Vintrenne", "Casey Orbwick", "Rennet Halloway", "Tamsin Druvel")
_FIRMS: Final = ("Qx Lantern Works LLC", "Pellisandro Tile Co.", "Brackwater Feed & Seed", "Ulvane Courier Inc.")
_DESC: Final = ("DEPOSIT", "CHECK", "POS PURCHASE", "ACH CREDIT", "ONLINE TRANSFER", "SERVICE FEE", "ATM WITHDRAWAL",
                "CARD PAYMENT", "WIRE IN", "UTILITY PAYMENT")


@dataclass
class Field:
    fid: str
    doc: str
    page: str
    kind: str
    ftype: str
    row: str
    printed: str
    value: int | None
    box: tuple[int, int, int, int]
    account: str = ""
    role: str = ""
    seq: int = 0
    repeat: int = 0
    hand: int = 0


@dataclass
class Page:
    pid: str
    doc: str
    kind: str
    file_idx: int
    printed_no: int
    hand: int = 0
    ink: list[tuple[str, int, int, str, int]] = field(default_factory=list)


@dataclass
class Doc:
    doc: str
    kind: str
    title: str
    pages_expected: int
    file_order: list[int]
    missing: list[int]


@lru_cache(maxsize=8)
def font(size: int):
    from PIL import ImageFont

    return ImageFont.load_default(size=size)


class Sheet:

    def __init__(self, key: "Key", doc: Doc, printed_no: int, hand: int = 0) -> None:
        self.key, self.doc, self.hand = key, doc, hand
        self.page = Page(pid=f"{doc.doc}/n{printed_no:03d}", doc=doc.doc, kind=doc.kind, file_idx=0,
                         printed_no=printed_no, hand=hand)
        self.n = 0

    def text(self, x: int, y: int, s: str, size: int = 42) -> None:
        self.page.ink.append(("text", x, y, s, size))

    def rect(self, x0: int, y0: int, x1: int, y1: int) -> None:
        self.page.ink.append(("rect", x0, y0, f"{x1} {y1}", 0))

    def num(self, right: int, y: int, printed: str, value: int | None, row: str, ftype: str = "amount",
            size: int = 42, **extra: object) -> Field:
        self.n += 1
        fid = f"{self.page.pid}/f{self.n:03d}"
        if ftype == "empty":
            box = (right - 300, y - 10, right, y + round(size * 1.2))
            f = Field(fid, self.doc.doc, self.page.pid, self.doc.kind, "empty", row, "", None, box, hand=self.hand)
        else:
            l, t, r, b = font(size).getbbox(printed)
            x = right - round(font(size).getlength(printed))
            self.text(x, y, printed, size)
            f = Field(fid, self.doc.doc, self.page.pid, self.doc.kind, ftype, row, printed, value,
                      (x + l, y + t, x + r, y + b), hand=self.hand, **extra)
        self.key.fields.append(f)
        return f


@dataclass
class Key:
    seed: int
    docs: list[Doc] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    fields: list[Field] = field(default_factory=list)

    def add_doc(self, doc: Doc, sheets: list[Sheet]) -> None:
        by_no = {s.page.printed_no: s for s in sheets}
        gone = {by_no[n].page.pid for n in doc.missing}
        self.fields = [f for f in self.fields if f.page not in gone]
        for i, n in enumerate(doc.file_order, start=1):
            p = by_no[n].page
            p.file_idx = i
            self.pages.append(p)
        self.docs.append(doc)


def _cents(rng: random.Random, lo: int, hi: int) -> int:
    return rng.randint(lo, hi)


def _statements(k: Key) -> None:
    rng = random.Random(f"{k.seed}:statement")
    for d in range(20):
        card = d % 4 == 3
        style = "paren" if card else "minus"
        two = d == 2
        missing = [2] if d == 6 else []
        order = [2, 1, 3] if d == 8 else [n for n in (1, 2, 3) if n not in missing]
        doc = Doc(f"ST{d + 1:02d}", "statement", "card statement" if card else "bank statement", 3, order, missing)
        bank, person = rng.choice(_BANKS), rng.choice(_PEOPLE)
        base = rng.randint(10**9, 9 * 10**9)
        accts = [str(base)]
        if two:
            pos = rng.randint(3, 9)
            other = (int(accts[0][pos]) + rng.randint(1, 9)) % 10
            accts.append(accts[0][:pos] + str(other) + accts[0][pos + 1 :])
        sheets = [Sheet(k, doc, n) for n in (1, 2, 3)]
        plan = {0: accts[0], 1: accts[0], 2: accts[-1]}
        bal: dict[str, int] = {}
        seq: dict[str, int] = {}
        repeat_row: tuple[str, int] | None = None
        for i, s in enumerate(sheets):
            acct = plan[i]
            s.text(150, 150, f"{bank}    {person}    Statement period 10/01/2025 - 10/31/2025")
            s.text(150, 225, f"Page {i + 1} of 3")
            y = 375
            if acct not in bal:
                s.text(150, y, "Account number")
                s.num(1000, y, f"{acct[:4]}-{acct[4:7]}-{acct[7:]}", None, f"{s.page.pid}/acct", ftype="id")
                y += PITCH
                bal[acct] = _cents(rng, 50_000, 4_000_000) * (-1 if card else 1)
                seq[acct] = 0
                s.text(150, y, "Opening balance")
                s.num(2400, y, fmt(bal[acct], style), bal[acct], f"{s.page.pid}/open", account=acct, role="opening")
                y += PITCH
            s.text(150, y, "Date      Description                                   Amount          Balance")
            y += PITCH
            last = i == 2 or (two and i == 1)
            rows = 26 if last else 32
            for r in range(rows):
                if d == 4 and r % 8 < 4:
                    if repeat_row is None or r % 8 == 0:
                        repeat_row = (rng.choice(_DESC), rng.choice((-1, 1)) * _cents(rng, 100, 99_999))
                    desc, amt = repeat_row
                else:
                    desc, amt = rng.choice(_DESC), rng.choice((-1, 1)) * _cents(rng, 100, 999_999)
                bal[acct] += amt
                seq[acct] += 1
                row = f"{s.page.pid}/r{r:02d}"
                s.text(150, y, f"10/{(r % 28) + 1:02d}    {desc}")
                s.num(1900, y, fmt(amt, style), amt, row, account=acct, role="line", seq=seq[acct])
                s.num(2400, y, fmt(bal[acct], style), bal[acct], row, account=acct, role="balance", seq=seq[acct])
                y += PITCH
            if last:
                y += PITCH // 2
                s.text(150, y, "Ending balance")
                s.num(2400, y, fmt(bal[acct], style), bal[acct], f"{s.page.pid}/end", account=acct, role="ending")
        k.add_doc(doc, sheets)


def _brokerage(k: Key) -> None:
    rng = random.Random(f"{k.seed}:brokerage")
    doc = Doc("BR01", "brokerage", "brokerage year-end statement", 40, list(range(1, 41)), [])
    sheets, grand = [], 0
    for n in range(1, 41):
        s = Sheet(k, doc, n)
        s.text(150, 150, f"Zelmira Brokerage    Year-end statement 2025    {rng.choice(_PEOPLE)}    Page {n} of 40")
        s.text(150, 300, "Symbol      Shares          Price            Market value")
        y, sub = 375, 0
        for r in range(24):
            sym = "".join(rng.choice("BCDFGHJKLMNPQRSTVWXZ") for _ in range(4))
            qty, price = rng.randint(1, 9_999), rng.randint(100, 250_000)
            value = qty * price
            sub += value
            row = f"{s.page.pid}/r{r:02d}"
            s.text(150, y, sym)
            s.num(1000, y, fmt(qty * 100, decimals=False), qty * 100, row)
            s.num(1550, y, fmt(price, dollar=True), price, row)
            s.num(2400, y, fmt(value), value, row)
            y += PITCH
        grand += sub
        s.text(150, y + PITCH // 2, "Page total")
        s.num(2400, y + PITCH // 2, fmt(sub), sub, f"{s.page.pid}/total")
        if n == 40:
            s.text(150, y + 2 * PITCH, "Total market value, all pages")
            s.num(2400, y + 2 * PITCH, fmt(grand), grand, f"{s.page.pid}/grand")
        sheets.append(s)
    k.add_doc(doc, sheets)


def _packet(k: Key) -> None:
    rng = random.Random(f"{k.seed}:packet")
    doc = Doc("PK01", "packet", "100-page packet of invoices", 100, list(range(1, 101)), [])
    sheets = []
    for n in range(1, 101):
        s = Sheet(k, doc, n)
        s.text(150, 150, f"{rng.choice(_FIRMS)}    Invoice {rng.randint(1000, 9999)}    Page {n} of 100")
        s.text(150, 300, "Item                         Qty        Unit price          Amount")
        y, sub = 375, 0
        for r in range(12):
            qty, unit = rng.randint(1, 240), rng.randint(50, 150_000)
            sub += qty * unit
            row = f"{s.page.pid}/r{r:02d}"
            s.text(150, y, rng.choice(("Gravel, ton", "Labor, hour", "Tile, box", "Delivery", "Feed, bag", "Fuel")))
            s.num(1150, y, fmt(qty * 100, decimals=False), qty * 100, row)
            s.num(1700, y, fmt(unit), unit, row)
            s.num(2400, y, fmt(qty * unit), qty * unit, row)
            y += PITCH
        tax = round(sub * 0.0845)
        for label, v in (("Subtotal", sub), ("Sales tax", tax), ("Total due", sub + tax)):
            y += PITCH
            s.text(1500, y, label)
            s.num(2400, y, fmt(v, dollar=True), v, f"{s.page.pid}/{label}")
        sheets.append(s)
    k.add_doc(doc, sheets)


_W2: Final = (("a Employee's social security number", "ssn"), ("b Employer identification number", "ein"),
              ("1 Wages, tips, other compensation", "amt"), ("2 Federal income tax withheld", "amt"),
              ("3 Social security wages", "amt"), ("4 Social security tax withheld", "amt"),
              ("5 Medicare wages and tips", "amt"), ("6 Medicare tax withheld", "amt"),
              ("7 Social security tips", "opt"), ("8 Allocated tips", "opt"), ("10 Dependent care benefits", "opt"),
              ("11 Nonqualified plans", "opt"), ("12a Code D", "amt"), ("12b Code DD", "opt"),
              ("16 State wages, tips, etc.", "amt"), ("17 State income tax", "amt"),
              ("18 Local wages, tips, etc.", "opt"), ("19 Local income tax", "opt"))
_1099: Final = {
    "1099-INT": ("1 Interest income", "2 Early withdrawal penalty", "3 Interest on U.S. Savings Bonds",
                 "4 Federal income tax withheld", "8 Tax-exempt interest", "9 Specified private activity bond"),
    "1099-DIV": ("1a Total ordinary dividends", "1b Qualified dividends", "2a Total capital gain distr.",
                 "3 Nondividend distributions", "4 Federal income tax withheld", "7 Foreign tax paid"),
    "1099-NEC": ("1 Nonemployee compensation", "4 Federal income tax withheld", "5 State tax withheld",
                 "7 State income"),
    "1099-MISC": ("1 Rents", "2 Royalties", "3 Other income", "4 Federal income tax withheld",
                  "6 Medical and health care payments", "10 Gross proceeds paid to an attorney"),
    "1098": ("1 Mortgage interest received", "2 Outstanding mortgage principal", "5 Mortgage insurance premiums",
             "6 Points paid on purchase", "10 Other: real estate tax"),
    "K-1 (1065)": ("1 Ordinary business income (loss)", "2 Net rental real estate income (loss)",
                   "4a Guaranteed payments for services", "5 Interest income", "6a Ordinary dividends",
                   "9a Net long-term capital gain (loss)", "13 Other deductions", "14 Self-employment earnings",
                   "19 Distributions", "21 Foreign taxes paid"),
}


def _fake_ssn(rng: random.Random) -> str:
    return f"{rng.randint(900, 999)}-00-{rng.randint(1000, 9999)}"


def _fake_ein(rng: random.Random) -> str:
    return f"{rng.choice(('07', '08', '09', '17', '18', '19'))}-{rng.randint(1000000, 9999999)}"


def _grid(s: Sheet, rng: random.Random, boxes: list[tuple[str, str]], x0: int, y0: int, scale: float,
          reverse: bool, fixed: dict[str, tuple[str, int | None]] | None = None) -> dict[str, tuple[str, int | None]]:
    bw, bh = round(1100 * scale), round(150 * scale)
    lab, val = round(28 * scale), round(42 * scale)
    order = list(reversed(boxes)) if reverse else boxes
    drawn: dict[str, tuple[str, int | None]] = {}
    for i, (label, kind) in enumerate(order):
        cx, cy = x0 + (i % 2) * (bw + 20), y0 + (i // 2) * (bh + 10)
        s.rect(cx, cy, cx + bw, cy + bh)
        s.text(cx + 10, cy + 8, label, lab)
        row = f"{s.page.pid}/{x0}-{y0}-{i:02d}"
        if fixed is not None:
            printed, v = fixed[label]
        elif kind == "ssn":
            printed, v = _fake_ssn(rng), None
        elif kind == "ein":
            printed, v = _fake_ein(rng), None
        elif kind == "opt" and rng.random() < 0.7:
            printed, v = "", None
        else:
            v = rng.randint(1_000, 25_000_000) * rng.choice((1, 1, 1, -1) if "loss" in label else (1,))
            printed = fmt(v, "paren")
        drawn[label] = (printed, v)
        right, y = cx + bw - 15, cy + bh - val - 25
        if printed == "":
            s.num(right, y, "", None, row, ftype="empty", size=val)
        else:
            s.num(right, y, printed, v, row, ftype="id" if v is None else "amount", size=val)
    return drawn


def _taxforms(k: Key) -> None:
    rng = random.Random(f"{k.seed}:taxform")
    plan: list[tuple[str, int, bool, str]] = []
    plan += [("W-2", 2025, False, "single")] * 3 + [("W-2", 2024, False, "single")] * 2
    plan += [("W-2", 2025, True, "single")] + [("W-2", 2025, False, "fourup")] * 4
    for form in ("1099-INT", "1099-DIV", "1099-NEC"):
        plan += [(form, 2025, False, "single"), (form, 2024, False, "single"), (form, 2025, True, "single")]
    plan += [("1099-MISC", 2025, False, "single"), ("1099-MISC", 2024, False, "single")]
    plan += [("1098", 2025, False, "single"), ("1098", 2024, False, "single"), ("1098", 2025, True, "single")]
    plan += [("K-1 (1065)", 2025, False, "k1")] * 3
    for j, (form, year, corrected, layout) in enumerate(plan):
        pages = 2 if layout == "k1" else 1
        doc = Doc(f"TX{j + 1:02d}", "taxform", f"Form {form} {year}", pages, list(range(1, pages + 1)), [])
        s = Sheet(k, doc, 1)
        head = f"Form {form}    {year}    {'CORRECTED' if corrected else ''}    {rng.choice(_FIRMS)}"
        s.text(150, 150, head)
        s.text(150, 225, f"Recipient: {rng.choice(_PEOPLE)}    Made-up values for a reader trial")
        boxes = list(_W2) if form == "W-2" else [(lab, "amt") for lab in _1099[form]]
        if form != "W-2":
            boxes = [("PAYER'S TIN", "ein"), ("RECIPIENT'S TIN", "ssn"), *boxes]
        if layout == "fourup":
            first = _grid(s, rng, boxes, 150, 330, 0.47, False)
            for q in range(1, 4):
                _grid(s, rng, boxes, 150 + (q % 2) * 1150, 330 + (q // 2) * 1480, 0.47, False, fixed=first)
        else:
            _grid(s, rng, boxes, 150, 330, 1.0, year == 2024)
        sheets = [s]
        if layout == "k1":
            f = Sheet(k, doc, 2)
            f.text(150, 150, f"Schedule K-1 (1065) {year}    Supplemental information (footnotes)    Page 2 of 2")
            y = 300
            for r in range(30):
                v = rng.randint(1_000, 5_000_000) * rng.choice((1, -1))
                f.text(150, y, f"Box {rng.choice(('13', '20', '11', '17'))} code {rng.choice('ABVZ')}: footnote {r + 1}")
                f.num(2400, y, fmt(v, "paren"), v, f"{f.page.pid}/r{r:02d}")
                y += PITCH
            sheets.append(f)
        k.add_doc(doc, sheets)


def _ledger(k: Key) -> None:
    rng = random.Random(f"{k.seed}:ledger")
    doc = Doc("LG01", "ledger", "general ledger detail", 6, list(range(1, 7)), [])
    sheets, bal = [], 1_250_000
    rent, dep = 245_000, 83_333
    for n in range(1, 7):
        s = Sheet(k, doc, n)
        s.text(150, 150, f"Qx Lantern Works LLC    General ledger detail 2025    Page {n} of 6")
        s.text(150, 300, "Date    Account          Memo                  Debit        Credit       Balance")
        y = 375
        for r in range(36):
            row = f"{s.page.pid}/r{r:02d}"
            pick = r % 3
            if pick == 0:
                acct, memo, debit = "Rent", "Monthly rent", rent
            elif pick == 1:
                acct, memo, debit = "Depreciation", "Monthly depreciation", dep
            else:
                acct, memo, debit = "Supplies", "Supplies", rng.randint(500, 300_000) * rng.choice((1, -1))
            bal += debit
            s.text(150, y, f"{(r % 12) + 1:02d}/28  {acct:<16} {memo}")
            if debit >= 0:
                s.num(1650, y, fmt(debit), debit, row, repeat=int(pick < 2))
                s.num(1980, y, "", None, row, ftype="empty")
            else:
                s.num(1650, y, "", None, row, ftype="empty")
                s.num(1980, y, fmt(-debit), -debit, row)
            s.num(2400, y, fmt(bal), bal, row)
            y += PITCH
        sheets.append(s)
    k.add_doc(doc, sheets)


def _depreciation(k: Key) -> None:
    rng = random.Random(f"{k.seed}:depreciation")
    doc = Doc("DP01", "depreciation", "depreciation schedule", 4, [1, 2, 3, 4], [])
    sheets = []
    same = (1_890_000, 7)
    for n in range(1, 5):
        s = Sheet(k, doc, n)
        s.text(150, 150, f"Pellisandro Tile Co.    Depreciation schedule 2025    Page {n} of 4")
        s.text(150, 300, "Asset           Cost          Life   Prior accum.    Current      Accum.        Net book")
        y = 375
        for r in range(28):
            cost, life = same if r % 2 == 0 else (rng.randint(50_000, 9_000_000), rng.choice((5, 7, 15, 39)))
            cur = cost // life
            prior = cur * rng.randint(0, life - 1) if r % 2 else cur * 3
            acc = prior + cur
            row = f"{s.page.pid}/r{r:02d}"
            s.text(150, y, f"Asset {n}{r:02d}")
            rep = int(r % 2 == 0)
            s.num(780, y, fmt(cost), cost, row, repeat=rep)
            s.text(860, y, str(life))
            for right, v in ((1320, prior), (1700, cur), (2050, acc), (2420, cost - acc)):
                s.num(right, y, fmt(v), v, row, repeat=rep)
            y += PITCH
        sheets.append(s)
    k.add_doc(doc, sheets)


def _payroll(k: Key) -> None:
    rng = random.Random(f"{k.seed}:payroll")
    doc = Doc("PR01", "payroll", "payroll register", 6, list(range(1, 7)), [])
    sheets = []
    for n in range(1, 7):
        s = Sheet(k, doc, n)
        s.text(150, 150, f"Brackwater Feed & Seed    Payroll register, period ending 10/31/2025    Page {n} of 6")
        s.text(150, 300, "Employee     Gross        Federal      Soc. sec.    Medicare     State        Net")
        y = 375
        for r in range(32):
            gross = rng.choice((240_000, 240_000, rng.randint(80_000, 900_000)))
            fed, ss, med = round(gross * 0.11), round(gross * 0.062), round(gross * 0.0145)
            st = round(gross * 0.0475)
            row = f"{s.page.pid}/r{r:02d}"
            s.text(150, y, f"E{rng.randint(1000, 9999)}")
            for right, v in ((720, gross), (1050, fed), (1380, ss), (1710, med), (2040, st),
                             (2400, gross - fed - ss - med - st)):
                s.num(right, y, fmt(v), v, row, repeat=int(gross == 240_000))
            y += PITCH
        sheets.append(s)
    k.add_doc(doc, sheets)


def _handwritten(k: Key) -> None:
    rng = random.Random(f"{k.seed}:handwritten")
    for j in range(10):
        doc = Doc(f"HW{j + 1:02d}", "handwritten", "receipt copied by hand", 1, [1], [])
        s = Sheet(k, doc, 1, hand=1)
        s.text(150, 150, f"STAFF COPY SHEET HW{j + 1:02d}: copy every figure by hand, in pen, on plain paper")
        s.text(150, 225, "Left: receipt lines. Right: the printed figure struck through and the corrected figure.")
        y = 375
        for r in range(15):
            row = f"{s.page.pid}/r{r:02d}"
            v, w = rng.randint(100, 99_999), rng.randint(100, 99_999)
            s.text(150, y, f"Receipt line {r + 1}")
            s.num(1000, y, fmt(v), v, row)
            s.text(1300, y, "corrected to")
            s.num(2400, y, fmt(w), w, row)
            y += PITCH * 2
        k.add_doc(doc, [s])


def build(seed: int) -> Key:
    k = Key(seed)
    for make in (_statements, _brokerage, _packet, _taxforms, _ledger, _depreciation, _payroll, _handwritten):
        make(k)
    k.pages.sort(key=lambda p: (p.doc, p.file_idx))
    return k


def _csv(rows: list[list[object]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def tables(k: Key) -> dict[str, bytes]:
    from doublecheck.ocrtrial.degrade import LEVELS, plan

    docs = [["doc", "kind", "title", "pages_expected", "file_order", "missing"]]
    docs += [[d.doc, d.kind, d.title, d.pages_expected, " ".join(map(str, d.file_order)),
              " ".join(map(str, d.missing))] for d in k.docs]
    pages = [["page", "base", "doc", "kind", "file_idx", "printed_no", "variant", "dpi", "width", "height", "seed",
              "effects", "homography", "must_refuse", "reason", "hand", "stamped"]]
    by_page: dict[str, list[Field]] = {}
    for f in k.fields:
        by_page.setdefault(f.page, []).append(f)
    for p in k.pages:
        for v in plan(k.seed, p, by_page.get(p.pid, [])):
            refuse = v.dpi < 300
            reason = "below 300 dpi" if refuse else ""
            pages.append([f"{p.pid}@{v.name}", p.pid, p.doc, p.kind, p.file_idx, p.printed_no, v.name, v.dpi,
                          v.size[0], v.size[1], v.seed, " ".join(v.effects), " ".join(f"{x:.9g}" for x in v.h),
                          int(refuse), reason, p.hand, v.stamped])
    assert {v for v in LEVELS} >= {"d300", "d200", "d150"}
    fields = [["field", "doc", "page", "kind", "ftype", "row", "printed", "value", "x0", "y0", "x1", "y1", "account",
               "role", "seq", "repeat", "hand"]]
    fields += [[f.fid, f.doc, f.page, f.kind, f.ftype, f.row, f.printed, "" if f.value is None else f.value, *f.box,
                f.account, f.role, f.seq, f.repeat, f.hand] for f in k.fields]
    return {"docs.csv": _csv(docs), "pages.csv": _csv(pages), "fields.csv": _csv(fields)}


def hash_tables(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for name in ("docs.csv", "pages.csv", "fields.csv"):
        h.update(f"{name} {hashlib.sha256(files[name]).hexdigest()}\n".encode())
    return h.hexdigest()


def key_hash(key_dir: Path) -> str:
    return hash_tables({n: (Path(key_dir) / n).read_bytes() for n in ("docs.csv", "pages.csv", "fields.csv")})


def write(seed: int, out: Path) -> str:
    out = Path(out)
    if (out / "fields.csv").exists():
        raise FileExistsError("a key is already there; a key is never rewritten")
    out.mkdir(parents=True, exist_ok=True)
    files = tables(build(seed))
    for name, data in files.items():
        (out / name).write_bytes(data)
    (out / "SEED").write_text(f"{seed}\n", encoding="utf-8")
    return hash_tables(files)


def read_rows(key_dir: Path, name: str) -> list[dict[str, str]]:
    with open(Path(key_dir) / name, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def floors(key_dir: Path) -> tuple[bool, list[str]]:
    fields = read_rows(key_dir, "fields.csv")
    pages = read_rows(key_dir, "pages.csv")
    clean = {p["base"] for p in pages if p["variant"] == "clean"}
    lines, ok = [], True
    by_kind: dict[str, int] = {}
    for f in fields:
        if f["ftype"] == "amount":
            by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    for kind in KINDS:
        n, need = by_kind.get(kind, 0), FLOORS[kind]
        good = n >= need
        ok &= good
        lines.append(f"floor {kind}: {n} amount fields (at least {need}) {'PASS' if good else 'FAIL'}")
    scored_pages = [p for p in pages if p["must_refuse"] == "0"]
    per_base: dict[str, int] = {}
    for f in fields:
        if f["ftype"] == "amount":
            per_base[f["page"]] = per_base.get(f["page"], 0) + 1
    scored = sum(per_base.get(p["base"], 0) for p in scored_pages)
    degraded = sum(per_base.get(p["base"], 0) for p in scored_pages if p["variant"] != "clean")
    half = scored > 0 and degraded * 2 >= scored
    ok &= half
    lines.append(f"floor degraded share: {degraded} of {scored} scored amount fields on degraded pages "
                 f"(at least half) {'PASS' if half else 'FAIL'}")
    lines.append(f"pages: {len(clean)} clean pages, {len(pages)} page pictures in all "
                 f"({len(scored_pages)} scored, {len(pages) - len(scored_pages)} must refuse)")
    return ok, lines


__all__ = ["FLOORS", "KINDS", "Doc", "Field", "Key", "Page", "build", "floors", "key_hash", "read_rows", "tables",
           "write"]
