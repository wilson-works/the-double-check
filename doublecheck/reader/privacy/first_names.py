from __future__ import annotations

import re
from collections.abc import Callable
from typing import Final

from doublecheck.reader.privacy.identity import fold
from doublecheck.reader.privacy.letters import latin_view
from doublecheck.reader.privacy.name_lists import lists
from doublecheck.reader.privacy.people import People
from doublecheck.reader.privacy.unknown import form_phrase_spans, merchant_lists
from doublecheck.reader.privacy.words import (
    _ACCOUNT, _ANY_TOKEN, _NOT_NAME, _SHOP_WORDS, _STATE_WORDS, _STOP, BANK_SHORT, BUSINESS, COMMON,
)

_NEVER: Final = COMMON | _NOT_NAME | _ACCOUNT | _STOP | _STATE_WORDS | BANK_SHORT | frozenset(
    "many else soon long manual season lien min".split())
_LABEL: Final = re.compile(r"bill\s*(?:(?:to|from|no|number|date|of|for)\b|[#:])|(?:spring|summer|autumn|winter)\s+(?:of\s+)?\d{4}")
_BILL: Final = re.compile(r"bill\s*(?:\W*\d|$)")
_WORD: Final = re.compile(r"(?<![A-Za-z0-9@$.\-'])[A-Za-z][A-Za-z\-]*(?:'[A-Za-z]+)?")
_SHOP: Final = (BUSINESS | _SHOP_WORDS | frozenset("street st road rd avenue ave lane ln drive court ct boulevard blvd village".split())
                ) - frozenset("cash credit pay payment payments payroll fee fees".split())
_MONEY_TO: Final = re.compile(
    r"(?<![a-z])(?:(?:paid|pay|pays|payment|payout|owe|owes|owed|lent|loaned|reimbursed|refunded|tipped)(?:\s+(?:to|by|back))?"
    r"|(?:tips?|wages?|bonus)(?:\s+(?:share|out|split))?(?:\s+(?:to|for|from))?)\s*[:#\-]?\s*$")
_AND: Final = re.compile(r"\s*(?:,|&|/|\+|and\b)\s*(?:and\b\s*)?$")
_AMOUNT: Final = re.compile(r"\$\s?\d|(?<![\d.])\d[\d,]*\.\d{2}(?!\d)")
_BESIDE: Final = frozenset("and hr hrs hour hours h x jan feb mar apr may jun jul aug sep sept oct nov dec january february march "
                           "april june july august september october november december mon tue wed thu fri sat sun".split())


_OPENS: Final = re.compile(r"(?:^|[.!?:;*\u2022\-]|\d)[\s\"'(]*$")
_DOES: Final = re.compile(
    r"[ \t]+(?:and [a-z]+ (?:are|were|have)|[a-z]{2,}ed|is|was|has|had|will|can|could|would|should|did|does|who|said|says|came|comes|took|takes|"
    r"gave|gives|got|went|goes|left|brought|bought|made|makes|sold|paid|pays|put|ran|runs|told|knows|knew|kept|sent|wrote|owes|"
    r"lent|found|met|let|lets|helps|works|wants|needs|signs|calls|brings)(?![a-z])")


def _names(cell: str, people: People) -> list[tuple[int, int, str]]:
    view = latin_view(cell)
    folded = fold(view)
    taken = [m.span() for m in _ANY_TOKEN.finditer(cell)] + [m.span() for m in merchant_lists()[1].finditer(folded)]
    taken += form_phrase_spans(view)
    if people.known is not None:
        taken += [m.span() for m in people.known.finditer(folded)]
    words = [(m.start(), m.start() + len(re.sub(r"'.*$", "", m.group())), m.group()) for m in _WORD.finditer(view)]
    firsts, out = lists()[0], []
    for k, (a, b, raw) in enumerate(words):
        w = folded[a:b]
        if len(w) < 3 or not raw[:1].isupper() or w not in firsts or w in _NEVER or w in people.own:
            continue
        if any(a < y and x < b for x, y in taken) or _LABEL.match(folded, a) or (
                _BILL.match(folded, a) and not _MONEY_TO.search(folded[:a])):
            continue
        i = j = k
        while i and words[i - 1][2][:1].isupper() and re.fullmatch(r"[ \t&]{1,3}", view[words[i - 1][1]:words[i][0]]):
            i -= 1
        while j + 1 < len(words) and words[j + 1][2][:1].isupper() and re.fullmatch(r"(?:'s)?[ \t&]{1,3}", view[words[j][1]:words[j + 1][0]]):
            j += 1
        if any(fold(words[n][2]) in _SHOP for n in range(i, j + 1) if n != k):
            continue
        out.append((a, b, w))
    return out


def _asks(cell: str, a: int, b: int, w: str) -> bool:
    capitals = not re.search(r"[a-z]", cell)
    if not capitals and (not ordinary(w) or not _OPENS.search(cell[:a])):
        return True
    after = fold(latin_view(cell[b:]))
    return after.startswith("'s") or _DOES.match(after) is not None or not re.match(r"[ \t]+[a-z]", after) and (
        not capitals or not re.search(r"[A-Z]{2}", cell[:a]))


def paid(line: str, people: People, seam: str) -> list[tuple[int, int, str]]:
    out, at = [], 0
    left = {fold(x) for x in re.findall(r"[A-Za-z]{2,}", _ANY_TOKEN.sub(" ", latin_view(line)))}
    alone = bool(_AMOUNT.search(line)) and not _ANY_TOKEN.search(line)
    for cell in line.split(seam):
        names, last = _names(cell, people), -1
        folded = fold(latin_view(cell))
        row = alone and names and left - _BESIDE <= {w for _, _, w in names}
        for a, b, w in names:
            before = folded[:a]
            if row or _MONEY_TO.search(before) or (last >= 0 and _AND.fullmatch(folded[last:a])):
                rest = re.match(r"[ \t]{1,3}([A-Z][A-Za-z]+)", cell[b:])
                if row or not rest or fold(rest.group(1)) in _NEVER:
                    out.append((at + a, at + b, w))
                    last = b
        at += len(cell) + 1
    return out


def named(line: str, people: People, seam: str) -> list[tuple[int, int, str]]:
    return _each(line, people, seam, lambda *_: True)


def maybe(line: str, people: People, seam: str) -> list[tuple[int, int, str]]:
    return _each(line, people, seam, _asks)


def _each(line: str, people: People, seam: str, want: Callable[[str, int, int, str], bool]) -> list[tuple[int, int, str]]:
    out, at = [], 0
    for cell in line.split(seam):
        out += [(at + a, at + b, w) for a, b, w in _names(cell, people) if want(cell, a, b, w)]
        at += len(cell) + 1
    return out


def ordinary(word: str) -> bool:
    from doublecheck.reader.privacy.name_lists import name_words_lists

    return word in name_words_lists()[1]


__all__ = ["maybe", "named", "ordinary", "paid"]
