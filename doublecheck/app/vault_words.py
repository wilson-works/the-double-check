from __future__ import annotations

import re
import time
import os
from datetime import datetime
from pathlib import Path
from typing import Any

SHA = re.compile(r"^[0-9a-f]{64}$")
DOC_KINDS = {"bank-statement": "Bank statement", "credit-card-statement": "Credit card statement",
             "loan-statement": "Loan statement", "mortgage-statement": "Mortgage statement",
             "payroll-report": "Payroll report", "sales-report": "Sales or processor report",
             "w-2": "W-2", "1099-nec": "1099-NEC", "1099-misc": "1099-MISC", "1099-int": "1099-INT",
             "1099-div": "1099-DIV", "1099-b": "1099-B", "1099-k": "1099-K", "1099": "1099, another kind",
             "1098": "1098", "k-1": "K-1", "tax-notice": "Tax notice or letter",
             "trial-balance": "Trial balance", "profit-and-loss": "Profit and loss", "balance-sheet": "Balance sheet",
             "general-ledger": "General ledger", "invoice": "Invoice", "receipt": "Receipt",
             "bill": "Bill to pay", "letter": "Letter", "contract": "Contract or agreement", "form": "Form or application",
             "id-document": "ID document"}
KIND_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CLIENT_CODE = re.compile(r"^[A-Z0-9]{1,8}$")
NOTE_KINDS = {"missed": "Missed something", "wrong_mask": "Masked the wrong thing",
              "page_doubled_or_missing": "Page doubled or missing",
              "sent_without_need": "Page sent to a person without need", "other": "Other"}
NOTE_MAX = 2000
LEARN_LISTS = ("mask", "keep", "notes")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def kind_slug(words: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", str(words).lower())).strip("-")[:40].strip("-")


def _box(box: Any) -> list[float] | None:
    ok = isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)
    if not ok or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
        return None
    return [round(float(v), 5) for v in box]


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def picture_of(page: dict[str, Any]) -> int:
    if page.get("flagged"):
        return int(page.get("picture") or 0)
    if page.get("pic"):
        return int(page["pic"])
    return 0 if page.get("scanned") else int(page.get("n") or 0)

class VaultRefused(Exception):
    ...


class VaultNotOpened(VaultRefused):
    ...


ID_KINDS = frozenset({"SSN", "ITIN", "EIN", "ACCOUNT", "CARD", "ROUTING"})
_ID_LABEL = re.compile(r"^\[?(?:SSN|ITIN|EIN|TIN|ACCT|ACCOUNT|CARD|ROUTING|NUM|ID)(?![A-Z])", re.IGNORECASE)


def two_decimals(value: str) -> str:
    whole, _, cents = value.partition(".")
    return f"{whole}.{(cents + '00')[:2]}"


def is_id(kind: Any, label: Any = "") -> bool:
    return str(kind or "").upper() in ID_KINDS or bool(_ID_LABEL.match(str(label or "")))


TAUGHT_WORDS = {"taught": "Taught to Double Check.", "no_kind": "Not taught: set the kind of document first.",
                "held_back": "Not taught: this file is held back to score Double Check, so it never teaches.",
                "no_words": "Not taught: Double Check could not find the words under it.", "box": "", "off": "",
                "id_stays_hidden": "Double Check always hides ID numbers, so this one can't be taught to stay readable."}


SWAP_WAIT_S = 1.0


def read_file(path: Path) -> str:
    waited = 0.0
    while True:
        try:
            return Path(path).read_text(encoding="utf-8")
        except PermissionError:
            if waited >= SWAP_WAIT_S:
                raise
            time.sleep(0.02)
            waited += 0.02


def replace_file(tmp: str, path: Path) -> None:
    waited = 0.0
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if waited >= SWAP_WAIT_S:
                raise
            time.sleep(0.02)
            waited += 0.02
