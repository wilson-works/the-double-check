from __future__ import annotations

import re
from typing import Final

from doublecheck.reader.privacy.identity import fold
from doublecheck.reader.privacy.letters import _OTHER, _SCRIPT_RUN
from doublecheck.reader.privacy.name_lists import lists
from doublecheck.reader.privacy.unknown import _known_word
from doublecheck.reader.privacy.words import (
    _FIRST_NOT, _NOT_NAME, _STATE_WORDS, _SUFFIX, _TITLES, BANK_SHORT, PARTICLES,
)


def _plural_surname(raw: str, own: frozenset[str]) -> bool:
    from doublecheck.reader.privacy.name_lists import name_words_lists

    w = fold(raw.rstrip(".")).replace("'", "")
    lower = name_words_lists()[1]
    return (w not in own and len(w) >= 5 and w.endswith("s") and w[:-1] in lists()[1] and w not in lower
            and w[:-1] not in lower)


def _script_runs(view: str, text: str, own: frozenset[str], unknown: bool) -> list[tuple[int, int]]:
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[A-Za-z][A-Za-z'\-]*\.?", view)]
    out: list[tuple[int, int]] = []
    for m in _SCRIPT_RUN.finditer(view):
        a, b = m.span()
        if sum(1 for k in range(a, b) if view[k] == _OTHER and text[k] != _OTHER) < 2:
            continue
        left = [t for t in toks if t[1] <= a]
        for _ in range(2):
            if left and re.fullmatch(r"[ \t]*", view[left[-1][1]:a]) and (
                    _is_initial(left[-1][2]) or _name_word(left[-1][2], False, own, unknown)):
                a = left.pop()[0]
            else:
                break
        right = [t for t in toks if t[0] >= b]
        for _ in range(2):
            if right and re.fullmatch(r"[ \t]*", view[b:right[0][0]]) and (
                    _is_initial(right[0][2]) or _name_word(right[0][2], False, own, unknown)):
                b = right.pop(0)[1]
            else:
                break
        out.append((a, b))
    return out


def _is_initial(raw: str) -> bool:
    r = raw.rstrip(".")
    return (len(r) == 1 and r.isalpha() and r.isupper()) or (
        len(r) == 2 and r.isalpha() and r.isupper() and not re.search(r"[AEIOUY]", r)
        and r.lower() not in _STATE_WORDS and r.lower() not in BANK_SHORT)


def _name_word(raw: str, prose: bool, own: frozenset[str] = frozenset(), unknown: bool = True) -> bool:
    r = raw.rstrip(".")
    w = (fold(r).removesuffix("'s") if unknown else fold(r)).replace("'", "")
    if len(w) < 2 or w in _NOT_NAME or w in _STATE_WORDS or w in BANK_SHORT or w.replace("-", "") in own:
        return False
    firsts, lasts = lists()
    parts = [x for x in w.split("-") if x]
    from doublecheck.reader.privacy.name_lists import name_words_lists

    strong, lower = name_words_lists()

    def listed_part(x: str) -> bool:
        if not (x in firsts or x in lasts):
            return False
        if x in lower or (x.endswith("s") and x[:-1] in lower):
            return x in strong or (x in firsts and x not in _FIRST_NOT)
        return True

    listed = any(listed_part(x) for x in parts)
    if prose and r[:1].islower():
        from doublecheck.reader.privacy.name_lists import english

        return listed or (len(w) >= 4 and w not in english() and re.search(r"[aeiouy]", w) is not None)
    if not r[:1].isupper():
        return False
    return listed or (unknown and len(w) >= 3 and not _known_word(w.replace("-", ""))
                      and re.search(r"[aeiouy]", w) is not None)


def name_phrases(text: str, own: frozenset[str] = frozenset(), unknown: bool = True) -> list[tuple[int, int]]:
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[A-Za-z][A-Za-z'\-]*\.?", text)]
    prose = len(re.findall(r"(?<![A-Za-z])[a-z]{3,}", text)) >= 2
    out: list[tuple[int, int]] = []

    def gap(i: int) -> bool:
        return re.fullmatch(r"[ \t.]*[,*]?[ \t]*", text[toks[i][1]:toks[i + 1][0]]) is not None

    def kind(i: int) -> str:
        raw = toks[i][2]
        w = fold(raw.rstrip(".")).replace("'", "")
        if w in _TITLES:
            return "T"
        if w in _SUFFIX and i > 0:
            return "S"
        if w in PARTICLES and i + 1 < len(toks) and gap(i) and kind_simple(i + 1) in ("N", "P"):
            return "P"
        return kind_simple(i)

    def mate(k: int, i: int) -> bool:
        if not 0 <= k < len(toks):
            return False
        lo, hi = min(k, i), max(k, i)
        if not re.fullmatch(r"[ \t]+", text[toks[lo][1]:toks[hi][0]]):
            return False
        step = -1 if k < i else 1
        if (fold(toks[k][2].rstrip(".")) in _SUFFIX and 0 <= k + step < len(toks)
                and re.fullmatch(r"[ \t]+", text[toks[min(k, k + step)][1]:toks[max(k, k + step)][0]])):
            k += step
        raw_k = toks[k][2].rstrip(".")
        if len(raw_k) < 2 or not raw_k[:1].isupper() or not (_name_word(raw_k, prose, own, unknown)
                                                              or _plural_surname(raw_k, own)):
            return False
        return k < i or i == 0 or re.search(r"[^ \t]", text[toks[i - 1][1]:toks[i][0]]) is not None

    def abbrev(i: int) -> bool:
        if not 0 <= i < len(toks) or len(toks[i][2].rstrip(".")) != 1:
            return False
        return any(0 <= k < len(toks) and len(toks[k][2].rstrip(".")) == 1
                   and re.fullmatch(r" ?[/_;] ?", text[toks[min(i, k)][1]:toks[max(i, k)][0]]) is not None
                   for k in (i - 1, i + 1))

    def kind_simple(i: int) -> str:
        raw = toks[i][2]
        w = fold(raw.rstrip(".")).replace("'", "")
        if w in PARTICLES and len(w) <= 3 and i + 1 < len(toks):
            return "P"
        if abbrev(i):
            return "X"
        if raw in ("A", "I") and not (i > 0 and re.search(r"[*,]", text[toks[i - 1][1]:toks[i][0]])) \
                and not (not prose and (mate(i - 1, i) or mate(i + 1, i))):
            return "X"
        if _is_initial(raw):
            return "I"
        if _name_word(raw, prose, own, unknown):
            return "N"
        w2 = fold(raw.rstrip(".")).replace("'", "")
        by_initial = (i > 0 and _is_initial(toks[i - 1][2]) and gap(i - 1) and not abbrev(i - 1)) or (
            i + 1 < len(toks) and _is_initial(toks[i + 1][2]) and gap(i) and not abbrev(i + 1))
        if by_initial and (w2 in lists()[1] or _plural_surname(raw, own)) and w2 not in _NOT_NAME and w2 not in own and raw[:1].isupper():
            return "N"
        return "X"

    kinds = [kind(i) for i in range(len(toks))]
    i = 0
    while i < len(toks):
        if kinds[i] == "X" or kinds[i] == "S":
            i += 1
            continue
        j = i
        while j + 1 < len(toks) and gap(j) and kinds[j + 1] != "X" and j - i < 6:
            j += 1
        while j > i and kinds[j] in ("P", "T"):
            j -= 1
        n = sum(1 for k in range(i, j + 1) if kinds[k] == "N")
        has_i = any(kinds[k] == "I" for k in range(i, j + 1))
        has_t = any(kinds[k] == "T" for k in range(i, j + 1))
        nxt = fold(toks[j + 1][2]).rstrip(".") if j + 1 < len(toks) else ""
        biz = False
        _ = nxt
        listed_any = sum(1 for k in range(i, j + 1) if kinds[k] != "I" and fold(toks[k][2]).rstrip(".").replace("'", "")
                         in lists()[1] and fold(toks[k][2]).rstrip(".") not in _NOT_NAME)
        if (n >= 2 or (n >= 1 and (has_i or has_t)) or (has_i and listed_any >= 1)) and not biz:
            out.append((toks[i][0], toks[j][1]))
        i = j + 1
    return out


_SLASH_PAIR: Final = re.compile(r"(?<![A-Za-z'])([A-Za-z][A-Za-z'\-]+) ?/ ?([A-Za-z]{2,})(?![A-Za-z])")


def slash_pairs(view: str, own: frozenset[str] = frozenset(), unknown: bool = True) -> list[tuple[int, int]]:
    out = []
    for m in _SLASH_PAIR.finditer(view):
        first = m.group(1)
        if first[:1].isupper() and (_name_word(first, False, own, unknown) or _plural_surname(first, own)):
            out.append(m.span())
    return out
