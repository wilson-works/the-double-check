from __future__ import annotations

import re
from typing import Final

from doublecheck.mask.rules import _MONEY

Lines = list[list[tuple[str, float]]]


def _digit(word: str) -> bool:
    return any(c.isdigit() for c in word)


def _number_word(word: str) -> bool:
    return _digit(word) or _digit(_WHOLLY.sub(_wholly, word)) or _glued_runs(word) or _head_tail(word, 0)


_LOOKALIKE: Final = "OoDQIl|!SBZGiszbgqT"
_DIGIT_OF: Final = str.maketrans(_LOOKALIKE, "0000111158261526997")
_TOUCHING: Final = re.compile(
    rf"(?<=\d)[{re.escape(_LOOKALIKE)}]+(?![A-Za-z])|(?<![A-Za-z])[{re.escape(_LOOKALIKE)}]+(?=\d)"
)


_SEP: Final = r"(?:[^\w\n]|_)+"
_GROUP: Final = re.compile(
    rf"(?<=\d)({_SEP})([{re.escape(_LOOKALIKE)}]+)(?![A-Za-z0-9])"
    rf"|(?<![A-Za-z0-9])([{re.escape(_LOOKALIKE)}]+)(?={_SEP}\d)"
)


_SLASH: Final = re.compile(r"(?<=\d)/+|/+(?=\d)")
_DATE_WORD: Final = re.compile(r"\(?(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/(?:\d{2}|\d{4}))?[).,:;]?")


def _seven(word: re.Match[str]) -> str:
    w = word.group()
    return w if _DATE_WORD.fullmatch(w) else _SLASH.sub(lambda m: "7" * len(m.group()), w)


def fold(text: str) -> str:
    text = _WHOLLY.sub(_wholly, text)
    text = re.sub(r"\S+", _seven, _letters(text))
    return _letters(text)


_JOIN: Final = r"(?:[^\w\s|!]|_)+"
_WHOLLY: Final = re.compile(
    rf"(?<!\w)[{re.escape(_LOOKALIKE)}]+(?:{_JOIN}[{re.escape(_LOOKALIKE)}]+)+(?!\w)"
)


_RUNS: Final = re.compile(rf"[{re.escape(_LOOKALIKE)}]+(?:{_JOIN}[{re.escape(_LOOKALIKE)}]+)+")


def _glued_runs(word: str) -> bool:
    for m in _RUNS.finditer(word):
        before = m.start() > 0 and bool(re.match(r"\w", word[m.start() - 1]))
        after = m.end() < len(word) and bool(re.match(r"\w", word[m.end()]))
        if (before or after) and _ndigits(m.group().translate(_DIGIT_OF)) >= 5:
            return True
    return False


def _wholly(m: re.Match[str]) -> str:
    folded = m.group().translate(_DIGIT_OF)
    return folded if _ndigits(folded) >= 5 else m.group()


def _word_at(text: str, at: int) -> str:
    lo = max(text.rfind(c, 0, at) for c in " \t\n") + 1
    ends = [i for i in (text.find(c, at) for c in " \t\n") if i != -1]
    return text[lo : min(ends) if ends else len(text)]


def _group(m: re.Match[str]) -> str:
    text = m.string
    if m.group(2) is not None:
        sep, run, head, at = m.group(1), m.group(2), m.group(1), m.start() - 1
    else:
        sep = re.match(_SEP, text[m.end() :]).group()
        run, head, at = m.group(3), "", m.end() + len(sep)
    word = _word_at(text, at)
    if any(c.isspace() for c in sep) and (
        _DATE_WORD.fullmatch(word) or _MONEY.fullmatch(word.strip(_AMOUNT_EDGE))
    ):
        return m.group()
    return head + run.translate(_DIGIT_OF)


def _letters(text: str) -> str:
    while True:
        folded = _GROUP.sub(_group, _TOUCHING.sub(lambda m: m.group().translate(_DIGIT_OF), text))
        if folded == text:
            return text
        text = folded


_LETTER_SPLIT: Final = re.compile(r"\d[^\W\d_]+\d")
_LETTER_SPLIT_MARKS: Final = re.compile(r"\d[^\w\s]*[^\W\d_]+[^\w\s]*\d")
_GLUED: Final = re.compile(r"\d[^\W\d_]|[^\W\d_]\d")
_TAIL_LETTERS: Final = re.compile(rf"\d[^\w\s]+[{re.escape(_LOOKALIKE)}][^\W\d_]*[^\w\s]*$")
_TAIL_WORD: Final = re.compile(r"\d[^\w\s]+([^\W\d_]+)[^\w\s]*$")
_STUCK_LEFT: Final = re.compile(rf"(?<=[^\W\d_])([{re.escape(_LOOKALIKE)}]{{2,}})((?:[^\w\s]+\d+)+)")
_STUCK_RIGHT: Final = re.compile(rf"\d[^\w\s]+([{re.escape(_LOOKALIKE)}]{{2,}})([^\W\d_]*)")


_ANYCASE: Final = re.escape("".join(sorted(set(_LOOKALIKE + _LOOKALIKE.swapcase()))))
_HEAD_TAIL: Final = re.compile(
    rf"(?:\d(?P<mark>(?:[^\w\s]|_)*)|[{_ANYCASE}]{{2,}}(?:[^\w\s]|_)+)(?![{re.escape(_LOOKALIKE)}])[^\W\d_]"
    rf"(?P<tail>[{_ANYCASE}]+)(?P<glue>[^\W\d_]?)"
)


def _head_tail(word: str, n: int) -> bool:
    for m in _HEAD_TAIL.finditer(word):
        k = len(m.group("tail"))
        if m.group("mark") == "" and k < 3:
            continue
        if (not m.group("glue") or k >= 3) and n + k >= _GLUED_MIN:
            return True
    return False


def _keeps_glue(run: str) -> bool:
    m = re.match(rf"(?![{re.escape(_LOOKALIKE)}])[^\W\d_]([{_ANYCASE}]+)", run)
    return bool(m) and len(m.group(1)) >= 3


def _cased(word: str) -> bool:
    return word.islower() or word.isupper() or word.istitle()


def _mixed_tail(word: str) -> bool:
    m = _TAIL_WORD.search(word)
    return bool(m) and sum(c in _LOOKALIKE for c in m.group(1)) >= 2 and not _cased(m.group(1))


def _stuck(word: str, n: int) -> bool:
    for m in _STUCK_LEFT.finditer(word):
        groups = re.findall(r"\d+", m.group(2))
        amount = _MONEY.fullmatch(m.group(2).strip(_AMOUNT_EDGE))
        if len(groups) >= 2 and not amount and n + len(m.group(1)) >= _GLUED_MIN:
            return True
    for m in _STUCK_RIGHT.finditer(word):
        if not _cased(m.group(1) + m.group(2)) and n + len(m.group(1)) >= _GLUED_MIN:
            return True
    return False
_LETTER: Final = re.compile(r"[^\W\d_]")
_MARK_DIGIT: Final = re.compile(r"\d&|&\d")
_GLUED_MIN: Final = 5
_BETWEEN_MIN: Final = 7
_BESIDE_MIN: Final = 9


def _ndigits(word: str) -> int:
    return sum(c.isdigit() for c in word)


_AMOUNT_EDGE: Final = "()[]{}<>.,;:$+-−–—"
_EDGE_LETTERS: Final = re.compile(r"[^\W\d_]+[\W_]+$|^[\W_]+[^\W\d_]+")


def _group_word(word: str) -> bool:
    bare = word.strip(_AMOUNT_EDGE)
    return _digit(word) and not _LETTER.search(word) and not _DATE_WORD.fullmatch(word) and not _MONEY.fullmatch(bare)


def _lone(word: str) -> bool:
    core = re.sub(r"[\W_]", "", word)
    return not _digit(word) and (core == "" or (len(core) <= 3 and core.isalpha()))


def _run(words: list[str], i: int, step: int) -> int:
    n, j = 0, i + step
    while 0 <= j < len(words) and _group_word(words[j]):
        n, j = n + _ndigits(words[j]), j + step
    return n


def split_number(text: str) -> bool:
    for line in text.split("\n"):
        words = line.split()
        for i, w in enumerate(words):
            n = _ndigits(w)
            if _LETTER_SPLIT.search(w) or (n >= _GLUED_MIN and _LETTER_SPLIT_MARKS.search(w)):
                return True
            if n >= _GLUED_MIN and (
                _GLUED.search(w) or _MARK_DIGIT.search(w) or _TAIL_LETTERS.search(w) or _mixed_tail(w)
            ):
                return True
            if _stuck(w, n) or _glued_runs(w) or _head_tail(w, n):
                return True
            left, right = _run(words, i, -1), _run(words, i, 1)
            if (left or right) and (_DATE_WORD.fullmatch(w) or w in ("/", "&")) and left + right >= _GLUED_MIN:
                return True
            if (left or right) and _digit(w) and _LETTER.search(w):
                near = _GLUED.search(w) or _EDGE_LETTERS.search(w)
                if left + right + n >= (_BETWEEN_MIN if near else _BESIDE_MIN):
                    return True
            if left and _lone(w) and (i == 0 or not _lone(words[i - 1])):
                j = i
                while j < len(words) and _lone(words[j]):
                    j += 1
                lettered = any(_LETTER.search(x) for x in words[i:j])
                if lettered and left + _run(words, j - 1, 1) >= _BETWEEN_MIN and _run(words, j - 1, 1):
                    return True
    return False


_TAIL: Final = re.compile(r"(?m)(\d)([^\W\d_]{2,})(?=\s|$)")
_HEAD: Final = re.compile(r"(?m)(?:^|(?<=\s))([^\W\d_]{2,})(\d)")


_WHOLE: Final = re.compile(r"(?:^|[^\d-])(?:\d{3}-\d{2}-\d{4}|\d{2}-\d{7})$")


def _word(run: str) -> bool:
    return run.isascii() and any(c not in _LOOKALIKE for c in run)


def _tail(m: re.Match[str]) -> str:
    run = m.group(2)
    if not _word(run) or _keeps_glue(run):
        return m.group()
    if run[0] in _LOOKALIKE:
        word = _word_at(m.string, m.start(1))
        if not _WHOLE.search(word[: len(word) - len(run)]):
            return m.group()
    return f"{m.group(1)} {run}"


def _head(m: re.Match[str]) -> str:
    run = m.group(1)
    if not _word(run):
        return m.group()
    k = len(run)
    while run[k - 1] in _LOOKALIKE:
        k -= 1
    rest = _word_at(m.string, m.end(1))[len(run) :]
    if k < len(run) and not _MONEY.fullmatch(rest.strip("()[]{}<>.,;:")):
        return f"{run[:k]} {run[k:].translate(_DIGIT_OF)}{m.group(2)}"
    return f"{run} {m.group(2)}"


def unglue(text: str) -> str:
    return _HEAD.sub(_head, _TAIL.sub(_tail, text))


def text_of(lines: Lines) -> str:
    return unglue(fold("\n".join(" ".join(w for w, _ in line) for line in lines)))
