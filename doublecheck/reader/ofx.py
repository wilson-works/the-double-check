from __future__ import annotations

import re
from collections import Counter
from typing import Final

from doublecheck.reader import amounts, tokens
from doublecheck.reader.model import Part, Read, Refusal, Row, refuse

_TRN: Final = re.compile(r"<STMTTRN>(.*?)</STMTTRN>", re.IGNORECASE | re.DOTALL)
_LEAF: Final = re.compile(r"<([A-Z0-9.]+)>([^<\r\n]*)", re.IGNORECASE)
_BAL: Final = re.compile(r"<(LEDGERBAL|AVAILBAL)>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_NUM: Final = re.compile(r"^([+-]?)(\d+)(?:[.,](\d+))?$")
_INVEST: Final = re.compile(r"<(?:INVSTMTRS|INVSTMTMSGSRSV1|INVPOSLIST|INVTRANLIST)>", re.IGNORECASE)
_FIELDS: Final = ("TRNTYPE", "DTPOSTED", "TRNAMT", "FITID", "CHECKNUM", "NAME", "MEMO")


def ofx_cents(text: str) -> tuple[int, str] | None:
    eu = re.match(r"^([-+]?)(\d{1,3}(?:\.\d{3})+),(\d{2})$", text.strip())
    if eu:
        cents = int(eu[2].replace(".", "")) * 100 + int(eu[3])
        return (-cents if eu[1] == "-" else cents), text.strip()
    m = _NUM.match(text.strip())
    if not m:
        return None
    frac = m[3] or ""
    if "," in text and len(frac) == 3:
        raise Refusal("I15", "An amount in this bank download can be read two ways (a thousands comma or a decimal "
                             "comma), so its figures cannot be told without guessing; download it again as OFX with "
                             "a decimal point, or as CSV.")
    if len(frac) == 3:
        raise refuse("I10")
    if len(frac) > 2:
        if frac[2:].strip("0"):
            raise refuse("I10")
        frac = frac[:2]
    cents = int(m[2]) * 100 + int((frac + "00")[:2])
    return (-cents if m[1] == "-" else cents), text.strip()


def _date(text: str) -> str:
    t = text.strip()
    if re.match(r"^\d{8}", t):
        return f"{t[0:4]}-{t[4:6]}-{t[6:8]}"
    return t


def _leaves(block: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tag, value in _LEAF.findall(block):
        out.setdefault(tag.upper(), value.strip())
    return out


_STMT: Final = re.compile(r"<(CCSTMTRS|STMTRS)>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_ACCT: Final = re.compile(r"<(?:BANKACCTFROM|CCACCTFROM)>(.*?)</(?:BANKACCTFROM|CCACCTFROM)>", re.I | re.DOTALL)


def _amount(text: str, row: Row, out_col: int, got: Read, label: str) -> None:
    try:
        amt = ofx_cents(text)
    except Refusal as r:
        if r.code != "I10":
            raise
        got.flags.append(("unread_money", label, row.at, out_col))
        got.tally.extend(v for _, _, v in tokens.find(text))
        got.notes["amounts_with_part_cents_flagged"] += 1
        return
    if amt is None:
        raise refuse("I9")
    row.amounts[1] = amt
    row.out_cols[1] = out_col
    row.cells[out_col - 1] = amounts.canonical(amt[0])
    if "." not in amt[1] and "," not in amt[1]:
        got.notes["whole_dollar_amounts"] += 1


def _words(text: str, row: Row, col: int, got: Read, label: str) -> None:
    found = [v for _, _, v in tokens.find(text)]
    got.raw_texts.append((text, "us"))
    if found:
        got.flags.append(("unread_money", label, row.at, col))
        got.tally.extend(found)


def read_ofx(text: str) -> Read:
    if "<OFX>" not in text.upper():
        raise refuse("I9")
    if _INVEST.search(text):
        raise refuse("I16")
    notes: Counter[str] = Counter()
    got = Read("ofx", notes=notes)
    blocks = [(m.group(2)) for m in _STMT.finditer(text)] or [text]
    for k, block in enumerate(blocks, start=1):
        sfx = "" if k == 1 else str(k)
        acct_m = _ACCT.search(block)
        acct = _leaves(acct_m.group(1)).get("ACCTID", "") if acct_m else ""
        trn = Part(f"trn{sfx}", "trn", tag=f"trn{sfx}")
        trn.rows.append(Row(0, ["type", "posted", "amount", "fitid", "check", "name", "memo", "account"]))
        for i, m in enumerate(_TRN.finditer(block), start=1):
            leaf = _leaves(m.group(1))
            cells = [leaf.get(f, "") for f in _FIELDS] + [acct]
            cells[1] = _date(cells[1])
            row = Row(i, cells)
            if cells[2]:
                got.raw_texts.append((cells[2], "us"))
                _amount(cells[2], row, 3, got, trn.label)
            _words(cells[5], row, 6, got, trn.label)
            _words(cells[6], row, 7, got, trn.label)
            trn.rows.append(row)
        got.parts.append(trn)
        notes["transactions"] += len(trn.rows) - 1
        bal = Part(f"bal{sfx}", "bal", tag=f"bal{sfx}")
        bal.rows.append(Row(0, ["balance", "as_of", "amount", "account"]))
        for i, m in enumerate(_BAL.finditer(block), start=1):
            leaf = _leaves(m.group(2))
            row = Row(i, [m.group(1).lower(), _date(leaf.get("DTASOF", "")), "", acct])
            if leaf.get("BALAMT"):
                got.raw_texts.append((leaf["BALAMT"], "us"))
                _amount(leaf["BALAMT"], row, 3, got, bal.label)
            bal.rows.append(row)
        if len(bal.rows) > 1:
            got.parts.append(bal)
    if len(blocks) > 1:
        notes["accounts"] = len(blocks)
    got.detected = {"shape": "ofx-sgml" if "OFXHEADER:" in text[:200].upper().replace(" ", "") else "ofx-xml"}
    if re.search(r"<INTU\.BID>", text, re.IGNORECASE):
        got.detected["shape"] += "-intuit"
    return got


__all__ = ["ofx_cents", "read_ofx"]
