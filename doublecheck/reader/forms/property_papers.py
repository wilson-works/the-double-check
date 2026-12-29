from __future__ import annotations

import os
import re
from typing import Final

PROPERTY_HEADS: Final[dict[str, re.Pattern[str]]] = {
    "SETTLEMENT": re.compile(r"^\s*(?:a\.\s*)?(?:(?:final\s+)?settlement\s+statement|closing\s+disclosure|closing\s+statement"
                             r"|hud\s*-?\s*1)\b", re.I),
    "TAX-BILL": re.compile(r"^\s*(?:\d{4}\s+)?(?:real\s+estate|real\s+property|property|ad\s+valorem)\s+tax\s+(?:bill|statement|notice)\b"
                           r"|^\s*notice\s+of\s+(?:assessed|appraised)\s+value\b|^\s*assessor'?s?\s+(?:record|notice|valuation)\b", re.I),
    "APPRAISAL": re.compile(r"^\s*(?:uniform\s+residential\s+)?appraisal\s+report\b", re.I),
    "INVOICE": re.compile(r"^\s*invoice\b", re.I),
}
PROPERTY_LABELS: Final[dict[str, tuple[tuple[str, str, str], ...]]] = {
    "SETTLEMENT": (
        ("price", "Contract sales price", r"(?:contract\s+)?sales?\s+price(?:\s+of\s+(?:the\s+)?property)?|purchase\s+price"),
        ("deposit", "Deposit or earnest money", r"deposit|earnest\s+money"),
        ("closing", "Total closing costs", r"total\s+(?:closing\s+costs|settlement\s+charges)"),
        ("title", "Owner's title insurance", r"owner'?s\s+title\s+(?:insurance|policy)"),
        ("record", "Recording fees", r"recording\s+fees?"),
        ("transfer", "Transfer taxes", r"(?:transfer|stamp)\s+tax(?:es)?"),
        ("survey", "Survey fee", r"survey(?:\s+fee)?"),
        ("taxes", "Property taxes", r"(?:county|city|town|property|real\s+estate)\s+taxes"),
    ),
    "TAX-BILL": (
        ("land", "Land value", r"(?:assessed\s+|appraised\s+|market\s+)?land(?:\s+value)?"),
        ("improve", "Improvements value", r"(?:assessed\s+|appraised\s+|market\s+)?(?:improvements?|buildings?|structures?)(?:\s+value)?"),
        ("total", "Total value", r"total\s+(?:(?:assessed|appraised|market|taxable)\s+)?value"),
        ("tax", "Total tax", r"total\s+tax(?:es)?(?:\s+due)?|amount\s+due"),
    ),
    "APPRAISAL": (
        ("site", "Site value", r"(?:opinion\s+of\s+)?(?:site|land)\s+value"),
        ("value", "Appraised value", r"indicated\s+value\s+by\s+(?:the\s+)?sales\s+comparison\s+approach|appraised\s+value"
                                     r"|opinion\s+of\s+(?:market\s+)?value|market\s+value"),
        ("costnew", "Cost new of the improvements", r"(?:total\s+)?(?:estimate\s+of\s+)?cost[-\s]new"),
    ),
    "INVOICE": (
        ("subtotal", "Subtotal", r"sub-?\s?total"),
        ("tax", "Sales tax", r"sales\s+tax"),
        ("total", "Invoice total", r"(?:invoice\s+)?total(?:\s+due)?|amount\s+due|balance\s+due"),
    ),
}
_PROP_COMPILED: Final = {form: [(box, label, re.compile(rf"(?:{words})(?![A-Za-z])", re.I)) for box, label, words in rows]
                         for form, rows in PROPERTY_LABELS.items()}
_PROP_PREFIX: Final = re.compile(r"\s*(?:\d{1,4}[a-z]?[.:)]?\s+)?", re.I)
PURPOSE_FORMS: Final = {"cost-seg": frozenset(PROPERTY_LABELS)}
PURPOSE_SETTING: Final = "DOUBLE_CHECK_READ_PURPOSE"


def property_read() -> bool:
    return os.environ.get(PURPOSE_SETTING, "") == "cost-seg"


def _property_on(line: str, nxt: str | None, form: str) -> list[tuple[str, str, str, int | None]]:
    at = _PROP_PREFIX.match(line).end()
    for box, label, words in _PROP_COMPILED[form]:
        m = words.match(line, at)
        if not m:
            continue
        from doublecheck.reader.forms.boxes import _money

        here = _money(line[m.end():])
        if here is None:
            return []
        if not here and nxt is not None and not re.search(r"[A-Za-z]", nxt):
            here = _money(nxt) or []
        if not here:
            return []
        return [(form, box, label, here[0] if len(set(here)) == 1 else None)]
    return []
