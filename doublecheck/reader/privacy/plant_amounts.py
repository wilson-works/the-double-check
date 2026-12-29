from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.mask.pdfgen import scan_pdf, text_pdf
from doublecheck.reader.privacy.plant_identity import new_client

DOCS: Final = ("w2", "1099-nec", "1099-int", "bank", "k1")
PATHS: Final = ("text", "scan")
COLUMNS: Final = ("code", "file", "sha256", "kind", "where", "item", "form", "written", "doc", "path", "page", "line", "col",
                  "value")
LOOKALIKE: Final = {"5": "S", "2": "Z", "6": "G"}
_UNASSIGNED_EIN: Final = ("00", "07", "08", "09", "17", "18", "19", "28", "29", "49", "69", "70", "78", "79", "89", "96", "97")

SSN_FORMS: Final = ("dash", "spaced", "bare", "dotted", "lookalike-S5", "lookalike-Z2", "lookalike-G6", "lookalike-all")
EIN_FORMS: Final = ("dash", "bare", "spaced", "lookalike-S5")
ACCOUNT_FORMS: Final = ("bare", "spaced", "dashed", "lookalike-Z2-G6")
NAME_FORMS: Final = ("split-lines", "single-line", "last-first", "upper-split")


@dataclass
class Mark:
    item: str
    form: str
    lines: tuple[str, ...]
    value: str
    at: list[tuple[int, int]] = field(default_factory=list)

    @property
    def written(self) -> str:
        return "\n".join(self.lines)


class Page:

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.marks: list[Mark] = []

    def put(self, *parts: str | Mark) -> None:
        text = ""
        for p in parts:
            if isinstance(p, Mark):
                p.at = [(len(self.lines) + 1, len(text))]
                self.marks.append(p)
                text += p.lines[0]
            else:
                text += p
        self.lines.append(text)

    def split(self, prefix: str, mark: Mark) -> None:
        self.put(prefix, mark)
        if len(mark.lines) > 1:
            mark.at.append((len(self.lines) + 1, len(prefix)))
            self.lines.append(" " * len(prefix) + mark.lines[1])

    def amount(self, label: str, cents: int, form: str, width: int = 46) -> None:
        self.put(label.ljust(width), Mark("AMOUNT", f"AMOUNT:{form}", (write_amount(cents, form),), str(cents)))


def write_amount(cents: int, form: str) -> str:
    a = abs(cents)
    dollars, c = divmod(a, 100)
    comma = f"{dollars:,}.{c:02d}"
    forms = {"plain": f"{dollars}.{c:02d}", "comma": comma, "dollar": "$" + comma, "paren": f"({comma})", "minus": "-" + comma,
             "whole": f"{dollars:,}", "paren-whole": f"({dollars:,})", "small": f"{dollars}.{c:02d}"}
    if form in ("paren", "minus", "paren-whole") and cents >= 0:
        raise ValueError("a negative form needs a negative amount")
    if form in ("whole", "paren-whole") and c:
        raise ValueError("a whole-dollar form needs whole dollars")
    if form == "small" and dollars:
        raise ValueError("small is under a dollar")
    return forms[form]


def _cents(rng: random.Random, low: int, high: int, whole: bool = False) -> int:
    n = rng.randint(low, high)
    return n * 100 if whole else n * 100 + rng.randint(0, 99)


def _ssn(rng: random.Random, form: str) -> Mark:
    d = [str(rng.randint(1, 9))] + [str(rng.randint(0, 9)) for _ in range(8)]
    d[3] = d[4] = "0"
    if d[0] == d[1] == d[2] == "6":
        d[2] = "7"
    if form.startswith("lookalike"):
        d[0], d[5], d[8] = "5", "2", "6"
    digits = "".join(d)
    swap = {"lookalike-S5": "5", "lookalike-Z2": "2", "lookalike-G6": "6", "lookalike-all": "526"}.get(form, "")
    written_digits = [LOOKALIKE[c] if c in swap and i in (0, 5, 8) else c for i, c in enumerate(digits)]
    w = "".join(written_digits)
    sep = {"dotted": "."}.get(form, "-")
    text = w if form == "bare" else f"{w[:3]}{' ' if form == 'spaced' else sep}{w[3:5]}{' ' if form == 'spaced' else sep}{w[5:]}"
    return Mark("ID", f"SSN:{form}", (text,), digits)


def _ein(rng: random.Random, form: str) -> Mark:
    d = [c for c in rng.choice(_UNASSIGNED_EIN)] + [str(rng.randint(0, 9)) for _ in range(7)]
    if form.startswith("lookalike"):
        d[3] = "5"
    digits = "".join(d)
    w = "".join(LOOKALIKE["5"] if (form == "lookalike-S5" and i == 3) else c for i, c in enumerate(digits))
    text = {"bare": w, "spaced": f"{w[:2]} {w[2:]}"}.get(form, f"{w[:2]}-{w[2:]}")
    return Mark("ID", f"EIN:{form}", (text,), digits)


def _account(rng: random.Random, form: str) -> Mark:
    n = rng.randint(10, 14)
    d = [str(rng.randint(1, 9))] + [str(rng.randint(0, 9)) for _ in range(n - 1)]
    if form.startswith("lookalike"):
        d[2], d[5] = "2", "6"
    digits = "".join(d)
    w = "".join({2: "Z", 5: "G"}[i] if form.startswith("lookalike") and i in (2, 5) else c for i, c in enumerate(digits))
    groups = [w[i:i + 4] for i in range(0, len(w), 4)]
    text = {"spaced": " ".join(groups), "dashed": "-".join(groups)}.get(form, w)
    return Mark("ID", f"ACCOUNT:{form}", (text,), digits)


def _person(record: dict[str, object], form: str, who: int = 0) -> Mark:
    p = record["people"][who]
    first = f"{p['first']} {p['middle']}" if p.get("middle") else p["first"]
    full = f"{first} {p['last']}"
    lines = {"split-lines": (first, p["last"]), "single-line": (full,), "last-first": (f"{p['last']}, {first}",),
             "upper-split": (first.upper(), p["last"].upper())}[form]
    return Mark("OWNER", f"OWNER:{form}", lines, full)


def _company(record: dict[str, object], split: bool = False) -> Mark:
    name = str(record["legal_name"])
    if split:
        head, _, rest = name.partition(" ")
        return Mark("NAME", "NAME:split-lines", (head, rest), name)
    return Mark("NAME", "NAME:legal", (name,), name)


@dataclass
class Picks:
    ssn: str
    ein: str
    account: str
    name: str
    n: int = 0


def _w2(rng: random.Random, rec: dict[str, object], pk: Picks) -> Page:
    wages = _cents(rng, 21000, 148000)
    fed = wages * rng.randint(9, 17) // 100
    ss = wages * 62 // 1000
    med = wages * 145 // 10000
    pg = Page()
    pg.put("W-2 Wage and Tax Statement 2025        Copy B")
    pg.put("-" * 40)
    pg.put("b Employer identification number   ", _ein(rng, pk.ein))
    pg.split("c Employer's name              ", _company(rec, pk.name.endswith("split") or pk.name == "split-lines"))
    pg.put("-" * 40)
    pg.put("a Employee's social security number  ", _ssn(rng, pk.ssn))
    pg.split("e Employee's name              ", _person(rec, pk.name))
    pg.put("-" * 40)
    pg.amount("1 Wages, tips, other compensation", wages, rng.choice(("comma", "dollar", "plain")))
    pg.amount("2 Federal income tax withheld", fed, "comma")
    pg.amount("3 Social security wages", wages, "comma")
    pg.amount("4 Social security tax withheld", ss, rng.choice(("comma", "plain")))
    pg.amount("5 Medicare wages and tips", wages, "comma")
    pg.amount("6 Medicare tax withheld", med, "comma")
    pg.amount("12a Code D elective deferrals", rng.choice((0, 1200000, 2300000)) + 0, "whole")
    pg.amount("17 State income tax", _cents(rng, 300, 5200), "dollar")
    return pg


def _nec(rng: random.Random, rec: dict[str, object], pk: Picks) -> Page:
    pg = Page()
    pg.put("Form 1099-NEC Nonemployee Compensation 2025")
    pg.put("-" * 40)
    pg.split("PAYER'S name                   ", _company(rec, pk.name.endswith("split") or pk.name == "split-lines"))
    pg.put("PAYER'S TIN                    ", _ein(rng, pk.ein))
    pg.put("-" * 40)
    pg.put("RECIPIENT'S TIN                ", _ssn(rng, pk.ssn))
    pg.split("RECIPIENT'S name               ", _person(rec, pk.name, 1))
    pg.put("Account number                 ", _account(rng, pk.account))
    pg.put("-" * 40)
    pg.amount("1 Nonemployee compensation", _cents(rng, 600, 98000), rng.choice(("comma", "dollar")))
    pg.amount("4 Federal income tax withheld", _cents(rng, 0, 3000), "comma")
    pg.amount("5 State tax withheld", rng.randint(7, 99), "small")
    return pg


def _int(rng: random.Random, rec: dict[str, object], pk: Picks) -> Page:
    pg = Page()
    pg.put("Form 1099-INT Interest Income 2025")
    pg.put("-" * 40)
    pg.split("PAYER'S name                   ", _company(rec, pk.name.endswith("split") or pk.name == "split-lines"))
    pg.put("PAYER'S TIN                    ", _ein(rng, pk.ein))
    pg.put("RECIPIENT'S TIN                ", _ssn(rng, pk.ssn))
    pg.split("RECIPIENT'S name               ", _person(rec, pk.name))
    pg.put("Account number                 ", _account(rng, pk.account))
    pg.put("-" * 40)
    pg.amount("1 Interest income", _cents(rng, 2, 4800), rng.choice(("comma", "plain")))
    pg.amount("2 Early withdrawal penalty", rng.randint(150, 9900), "plain")
    pg.amount("3 Interest on U.S. Savings Bonds", _cents(rng, 10, 900, whole=True), "whole")
    pg.amount("4 Federal income tax withheld", _cents(rng, 1, 400), "comma")
    return pg


def _bank(rng: random.Random, rec: dict[str, object], pk: Picks) -> Page:
    pg = Page()
    pg.put("Business Checking Statement          Page 1 of 1")
    pg.put("Statement period November 1 - November 30, 2026")
    pg.put("-" * 40)
    pg.split("Account holder  ", _person(rec, pk.name))
    pg.put("Account number  ", _account(rng, pk.account))
    pg.put("-" * 40)
    begin = _cents(rng, 1200, 64000)
    pg.amount("Beginning balance", begin, "comma", 30)
    total = begin
    for day, label in ((3, "DEPOSIT"), (6, "CHECK 2201"), (9, "ACH PAYROLL"), (12, "DEPOSIT"), (15, "CARD PURCHASE"),
                       (19, "SERVICE FEE"), (24, "CHECK 2202"), (28, "DEPOSIT")):
        debit = label in ("CHECK 2201", "ACH PAYROLL", "CARD PURCHASE", "SERVICE FEE", "CHECK 2202")
        c = _cents(rng, 3 if label == "SERVICE FEE" else 80, 12 if label == "SERVICE FEE" else 9400)
        if label == "SERVICE FEE" and rng.random() < 0.5:
            c = rng.randint(5, 99)
        signed = -c if debit else c
        total += signed
        form = ("small" if c < 100 else "paren") if debit else rng.choice(("comma", "plain", "dollar"))
        if form == "small":
            form = "paren"
        pg.put(f"11/{day:02d}  ", label.ljust(24), Mark("AMOUNT", f"AMOUNT:{form}", (write_amount(signed, form),), str(signed)))
    pg.put("-" * 40)
    pg.amount("Ending balance", total, "minus" if total < 0 else "comma", 30)
    return pg


def _k1(rng: random.Random, rec: dict[str, object], pk: Picks) -> Page:
    pg = Page()
    pg.put("Schedule K-1 (Form 1065) Partner's Share 2025")
    pg.put("-" * 40)
    pg.put("A Partnership's EIN             ", _ein(rng, pk.ein))
    pg.split("B Partnership's name            ", _company(rec, pk.name.endswith("split") or pk.name == "split-lines"))
    pg.put("E Partner's SSN                ", _ssn(rng, pk.ssn))
    pg.split("F Partner's name                ", _person(rec, pk.name, 1))
    pg.put("-" * 40)
    loss = pk.n % 2 == 0
    ordinary = _cents(rng, 900, 54000, whole=True)
    pg.amount("1 Ordinary business income (loss)", -ordinary if loss else ordinary, "paren-whole" if loss else "whole")
    pg.amount("5 Interest income", _cents(rng, 1, 90), rng.choice(("comma", "plain")))
    pg.amount("13 Other deductions", -_cents(rng, 40, 8800), "paren")
    pg.amount("19A Distributions, cash", _cents(rng, 1000, 30000, whole=True), "whole")
    pg.amount("L Capital account, beginning", _cents(rng, 5000, 90000), "comma")
    pg.amount("L Capital account, ending", -_cents(rng, 40, 4000), "minus")
    return pg


CARRIES: Final = {"w2": ("ssn", "ein"), "1099-nec": ("ssn", "ein", "account"), "1099-int": ("ssn", "ein", "account"),
                  "bank": ("account",), "k1": ("ssn", "ein")}
_BUILD = {"w2": _w2, "1099-nec": _nec, "1099-int": _int, "bank": _bank, "k1": _k1}


def plant_amounts(seed: int, out: Path, clients: int = 2) -> dict[str, object]:
    out = Path(out)
    if (out / "files").exists() and any((out / "files").rglob("*")):
        raise FileExistsError("the plant folder must be absent or empty")
    rng = random.Random(seed)
    rows: list[list[str]] = []
    n = 0
    taken = {"ssn": 0, "ein": 0, "account": 0}
    for code in (f"C{c:02d}" for c in sorted(rng.sample(range(1, 10), clients))):
        c = new_client(rng, code)
        (out / "records").mkdir(parents=True, exist_ok=True)
        (out / "records" / f"{code}.json").write_text(json.dumps(c.record, indent=1), encoding="utf-8")
        for doc in DOCS:
            pick = Picks(SSN_FORMS[taken["ssn"] % len(SSN_FORMS)], EIN_FORMS[taken["ein"] % len(EIN_FORMS)],
                         ACCOUNT_FORMS[taken["account"] % len(ACCOUNT_FORMS)], NAME_FORMS[n % len(NAME_FORMS)], n)
            n += 1
            for kind in CARRIES[doc]:
                taken[kind] += 1
            page = _BUILD[doc](random.Random(rng.random()), c.record, pick)
            body = "\n".join(page.lines)
            for path in PATHS:
                data = text_pdf([body]) if path == "text" else scan_pdf([body])
                name = f"{doc}-2025-{path}.pdf"
                target = out / "files" / code / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                sha = hashlib.sha256(data).hexdigest()
                for m in page.marks:
                    where = "+".join(f"p1:l{ln}:c{col}" for ln, col in m.at)
                    rows.append([code, f"{code}/{name}", sha, f"{doc}-{path}", where, m.item, m.form, m.written, doc, path, "1",
                                 str(m.at[0][0]), str(m.at[0][1]), m.value])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows([list(COLUMNS), *rows])
    (out / "key.csv").write_text(buf.getvalue(), encoding="utf-8", newline="")
    by_item: dict[str, int] = {}
    for r in rows:
        by_item[r[5]] = by_item.get(r[5], 0) + 1
    return {"files": len({r[1] for r in rows}), "plants": len(rows), "by_item": dict(sorted(by_item.items()))}


if __name__ == "__main__":
    print(plant_amounts(int(sys.argv[1]), Path(sys.argv[2])))

__all__ = ["COLUMNS", "DOCS", "plant_amounts", "write_amount"]
