from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Final

from doublecheck.reader.privacy.identity import fold
from doublecheck.reader.privacy.name_lists import lists
from doublecheck.reader.privacy.words import (
    _ACCOUNT, _ANY_TOKEN, _SHOP_WORDS, _STATE_WORDS, _STOP, BANK_SHORT, BUSINESS, COMMON, FORM_PHRASE,
)


@lru_cache(maxsize=1)
def merchant_lists() -> tuple[frozenset[str], re.Pattern[str]]:
    words: set[str] = set()
    people_named: list[str] = []
    section = "merchants"
    for line in (Path(__file__).with_name("names") / "merchants.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line == "[named like people]":
            section = "people"
            continue
        words |= set(re.findall(r"[a-z]+", fold(line)))
        people_named.append(r"\W*".join("'?".join(map(re.escape, w)) for w in re.findall(r"[a-z0-9]+", fold(line))))
        _ = section
    pat = re.compile(r"(?<![a-z0-9'-])(?:" + "|".join(sorted(people_named, key=len, reverse=True)) + r")(?![a-z0-9'-])")
    return frozenset(words), pat


def _known_word(w: str) -> bool:
    from doublecheck.reader.privacy.name_lists import english

    eng = english()
    if w in eng or w in COMMON or w in BUSINESS or w in _SHOP_WORDS or w in _STOP or w in _ACCOUNT \
            or w in BANK_SHORT or w in _STATE_WORDS or w in merchant_lists()[0]:
        return True
    for suf in ("s", "es", "ed", "ing", "er", "ers", "ly", "y"):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and w[: -len(suf)] in eng:
            return True
    return False


def is_unknown(raw: str) -> bool:
    if len(raw) < 3 or not raw[:1].isupper() or not re.fullmatch(r"[A-Za-z][A-Za-z'\-]*", raw):
        return False
    if "-" in raw:
        parts = [p for p in raw.split("-") if p]
        return any(is_unknown(p[:1].upper() + p[1:]) for p in parts if len(p) >= 3)
    w = fold(raw).replace("'", "")
    if len(w) < 4 or not re.search(r"[aeiouy]", w):
        return False
    firsts, lasts = lists()
    if w in firsts or w in lasts:
        return False
    return not _known_word(w) and not (w.endswith("s") and _known_word(w[:-1]))


def proper_only(w: str) -> bool:
    from doublecheck.reader.privacy.name_lists import english

    if len(w) < 4 or not w.isalpha() or w not in english():
        return False
    if w in _STATE_WORDS or w in merchant_lists()[0] or w in COMMON or w in BUSINESS or w in _SHOP_WORDS \
            or w in _STOP or w in _ACCOUNT or w in BANK_SHORT:
        return False
    return not _from_lower(w, 2)


_SUFFIXES: Final = ("ings", "ing", "ers", "er", "est", "ed", "es", "s", "d", "r", "st", "ly", "y", "ness", "ment",
                    "ments", "ations", "ation", "ions", "ion", "able", "ible", "ably", "ful", "less", "ish", "ism",
                    "ist", "ists", "ity", "ities", "ive", "al", "ally", "ian", "ians", "an", "ans", "ese", "ite", "ites")


def _from_lower(w: str, depth: int) -> bool:
    lower = _lower_words()
    if w in lower:
        return True
    if depth == 0:
        return False
    for s in _SUFFIXES:
        if not w.endswith(s) or len(w) - len(s) < 3:
            continue
        b = w[: -len(s)]
        tries = {b, b + "e", b[:-1] + "y" if b.endswith("i") else b, b[:-1] if len(b) > 3 and b[-1] == b[-2] else b}
        if any(_from_lower(t, depth - 1) for t in tries):
            return True
    return False


def _lower_words() -> frozenset[str]:
    from doublecheck.reader.privacy.name_lists import name_words_lists

    return name_words_lists()[1]


def unknown_runs(text: str, own: frozenset[str] = frozenset()) -> list[tuple[int, int]]:
    firsts, lasts = lists()
    toks = [(m.start(), m.end(), m.group().rstrip(".")) for m in re.finditer(r"[A-Za-z][A-Za-z'\-]*\.?", text)]
    if any(_ANY_TOKEN.search(text[a:b]) for a, b, _ in toks):
        return []

    def gap_ok(i: int) -> bool:
        return re.fullmatch(r"[ \t]*,?[ \t]*", text[toks[i][1]:toks[i + 1][0]]) is not None

    def namey(i: int) -> bool:
        raw = toks[i][2]
        w = fold(raw).replace("'", "")
        unknown = is_unknown(raw) and w.replace("-", "") not in own
        listed = (w in firsts or w in lasts) and w not in COMMON and w not in BUSINESS and w not in _SHOP_WORDS
        return unknown or (raw[:1].isupper() and listed and w not in own)

    def initial(i: int) -> bool:
        return 0 <= i < len(toks) and len(toks[i][2]) == 1 and toks[i][2].isupper()

    out: list[tuple[int, int]] = []
    i = 0
    while i < len(toks):
        if not namey(i):
            i += 1
            continue
        j = i
        while j + 1 < len(toks) and j - i < 3 and gap_ok(j) and (namey(j + 1) or initial(j + 1)):
            j += 1
        while j > i and initial(j) and j - i >= 1 and not namey(j - 1):
            j -= 1
        start = i - 1 if i > 0 and initial(i - 1) and gap_ok(i - 1) else i
        unknown_in = any(is_unknown(toks[k][2]) and fold(toks[k][2]).replace("'", "").replace("-", "") not in own
                         for k in range(i, j + 1))
        words = sum(1 for k in range(start, j + 1) if not initial(k))
        biz = j + 1 < len(toks) and fold(toks[j + 1][2]) in BUSINESS and gap_ok(j)
        if unknown_in and not biz and (words >= 2 or (words == 1 and (start < i or initial(j)))):
            out.append((toks[start][0], toks[j][1]))
        i = j + 1
    return out


def form_phrase_spans(view: str) -> list[tuple[int, int]]:
    firsts = lists()[0]
    out = []
    for m in FORM_PHRASE.finditer(fold(view)):
        run = []
        for t in reversed(view[:m.start()].split()):
            if not re.fullmatch(r"[A-Z][A-Za-z'\-]*", t):
                break
            run.append(t)
        if any(fold(t).replace("'", "") in firsts or is_unknown(t) for t in run):
            continue
        out.append(m.span())
    return out
