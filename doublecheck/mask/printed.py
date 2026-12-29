from __future__ import annotations

import re
from typing import Final

_FREE: Final = r"(?:800|833|844|855|866|877|888)"
TOLL_FREE: Final = re.compile(
    rf"(?<![\d\w])(?:\+?1([-. ]){_FREE}\1\d{{3}}\1\d{{4}}|(?:\+?1[-. ]?)?\({_FREE}\) ?\d{{3}}[-. ]\d{{4}})(?![\d\w]|[-.]\d)"
)
_STATES: Final = (
    "AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|"
    "PR|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY"
)
ZIP: Final = re.compile(rf"[A-Za-z]\.?,[ \t]{{1,3}}(?:{_STATES})[ \t]{{1,3}}(\d{{5}}(?:-\d{{4}})?)(?![\d-])")
PO_BOX: Final = re.compile(r"(?<![A-Za-z])(?:p\.?[ \t]?o\.?\s{0,3}box|post\s{1,3}office\s{1,3}box)[ \t]{1,3}#?[ \t]?(\d{1,6})(?!\d)",
                           re.IGNORECASE)
NMLS: Final = re.compile(r"(?<![A-Za-z])nmls(?:[ \t]?(?:id|#|no\.?|number))?[ \t]?[:#]?[ \t]?(\d{3,8})(?!\d)", re.IGNORECASE)


def public_spans(s: str) -> list[tuple[int, int]]:
    found = [m.span() for m in TOLL_FREE.finditer(s)]
    for pattern in (ZIP, PO_BOX, NMLS):
        found += [m.span(1) for m in pattern.finditer(s)]
    return found


__all__ = ["NMLS", "PO_BOX", "TOLL_FREE", "ZIP", "public_spans"]
