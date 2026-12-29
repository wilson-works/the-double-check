from __future__ import annotations

import csv
import io
import re
from collections import Counter
from typing import Final

from doublecheck.reader import tokens
from doublecheck.reader.model import Read, grid_part, lines_part, refuse

_DELIMS: Final = ((",", "comma"), (";", "semicolon"), ("\t", "tab"), ("|", "pipe"))
_NOT_HEADING: Final = re.compile(r"\d{3}|\d\s*[.,/:'-]\s*\d|(?<![A-Za-z\d])(?<![A-Za-z] )\d")
_HTML: Final = re.compile(r"^\s*(?:<!doctype\s+html|<html|<head|<body|<table|<\?xml[^>]*>\s*<html)", re.IGNORECASE)
_OFX: Final = re.compile(r"^\s*(?:OFXHEADER\s*:|<\?xml[^>]*>\s*<\?OFX|<OFX>)", re.IGNORECASE)


def decode(raw: bytes) -> tuple[str, str]:
    if raw.endswith(b"\x00") and b"\x00" not in raw.rstrip(b"\x00") and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raw = raw.rstrip(b"\x00")
    if raw.startswith(b"\xef\xbb\xbf"):
        if not _ok(raw[3:], "utf-8"):
            raise refuse("I2")
        text, enc = raw[3:].decode("utf-8"), "utf-8-bom"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        if not _ok(raw, "utf-16"):
            raise refuse("I2")
        text, enc = raw.decode("utf-16"), "utf-16"
    elif b"\x00" in raw:
        head = raw[:4096]
        if head.count(b"\x00") > len(head) // 4:
            raise refuse("I2")
        raise refuse("I9")
    elif _ok(raw, "utf-8"):
        text, enc = raw.decode("utf-8"), "utf-8"
    elif _ok(raw, "cp1252"):
        text, enc = raw.decode("cp1252"), "windows-1252"
    else:
        raise refuse("I2")
    if "�" in text or "\x00" in text:
        raise refuse("I2")
    return text, enc


def _ok(raw: bytes, enc: str) -> bool:
    try:
        raw.decode(enc, errors="strict")
        return True
    except UnicodeDecodeError:
        return False


def line_end(text: str) -> str:
    crlf = text.count("\r\n")
    cr = text.count("\r") - crlf
    lf = text.count("\n") - crlf
    kinds = [k for k, n in (("crlf", crlf), ("cr", cr), ("lf", lf)) if n]
    return kinds[0] if len(kinds) == 1 else ("none" if not kinds else "mixed")


def sniff(text: str) -> str:
    head = text[:2048]
    if _HTML.match(head):
        return "html"
    if _OFX.match(head):
        return "ofx"
    return "text"


def _records(text: str, delim: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))


_TAIL: Final = re.compile(r"(?:^|\s)(\d{1,3})$")
_HEAD: Final = re.compile(r"^(\d{3}(?:,\d{3})*\.\d{2})(?=\s)")


def _splits_amount(rec: list[str]) -> bool:
    for a, b in zip(rec, rec[1:]):
        ta, hb = _TAIL.search(a), _HEAD.match(b)
        if ta and hb and b.strip() != hb.group(1):
            return True
    return False


_TAIL_WORDS: Final = re.compile(r"\S\s+[-+(−$]{0,3}\s?\d{1,3}$")
_WHOLE_TAIL: Final = re.compile(r"^\d{3}(?:,\d{3})*\.\d{2}\)?-?(?:\s?(?:CR|DR))?$", re.IGNORECASE)
_IN_NUMBER: Final = re.compile(r"\d,\d")


def _splits_at_end(rec: list[str]) -> bool:
    return any(_TAIL_WORDS.search(a) and _WHOLE_TAIL.match(b.strip()) for a, b in zip(rec, rec[1:]))


def _commas_in_numbers(text: str) -> bool:
    sample = re.sub(r'"[^"]*"', '""', text[:200_000])
    commas = sample.count(",")
    return commas > 0 and len(_IN_NUMBER.findall(sample)) >= 0.9 * commas


_CUT_A: Final = re.compile(r"^[-+(−]?\s*\$?\s*-?\s*\d{1,3}$")
_CUT_B: Final = re.compile(r"^\d{3}(?:,\d{3})*(?:\.\d{2})?\)?-?(?:\s?(?:CR|DR))?(?:\s.*)?$", re.I)
_CUT_EU_A: Final = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_CUT_EU_B: Final = re.compile(r"^\d{2}$")
_WIDE_GAP: Final = re.compile(r"\S {2,}\S")


def _cut(rec: list[str]) -> bool:
    for a, b in zip(rec, rec[1:]):
        a, b = a.strip(), b.strip()
        if (_CUT_A.match(a) and _CUT_B.match(b)) or (_CUT_EU_A.match(a) and _CUT_EU_B.match(b)):
            return True
    return False


def _report_shaped(text: str) -> bool:
    lines = [ln for ln in re.split(r"\r\n|\r|\n", text[:200_000]) if ln.strip()]
    return bool(lines) and sum(1 for ln in lines if _WIDE_GAP.search(ln)) >= 0.5 * len(lines)


def _reference_width(records: list[list[str]]) -> int:
    for r in records[:50]:
        cells = [c for c in r if c.strip()]
        if len(r) >= 2 and cells and all(any(ch.isalpha() for ch in c) for c in cells):
            return len(r)
    widths = Counter(len(r) for r in records if len(r) > 1)
    return widths.most_common(1)[0][0] if widths else 0


def pick_delimiter(text: str) -> tuple[str, str] | None:
    best: tuple[int, int, str, str] | None = None
    sample = text[:200_000]
    for order, (d, word) in enumerate(_DELIMS):
        try:
            recs = [r for r in _records(sample, d)[:300] if r]
        except csv.Error:
            continue
        if not recs:
            continue
        widths = Counter(len(r) for r in recs if len(r) > 1)
        if not widths:
            continue
        if d == "," and (any(_splits_amount(r) for r in recs)
                         or (_commas_in_numbers(sample) and any(_splits_at_end(r) for r in recs))):
            continue
        width, count = widths.most_common(1)[0]
        if count < 0.6 * len(recs):
            continue
        score = width * count
        if best is None or score > best[0]:
            best = (score, -order, d, word)
    return None if best is None else (best[2], best[3])


def _strip_trailing(rec: list[str], width: int) -> list[str]:
    return rec[:-1] if len(rec) == width + 1 and not rec[-1].strip() else rec


def _cuts(text: str, delim: str, dec: str) -> int:
    cut = 0
    for line in re.split(r"\r\n|\r|\n", text[:200_000]):
        if not line or line.count('"') % 2:
            continue
        found = tokens.find(line, dec)
        if not found:
            continue
        try:
            cells = next(csv.reader([line], delimiter=delim))
        except (csv.Error, StopIteration):
            continue
        for a, b, _ in found:
            piece = line[a:b]
            if delim == "," and re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{2}", piece):
                continue
            if delim in piece and not any(piece in c for c in cells):
                cut += 1
                break
    return cut


def _wider_cut(text: str) -> bool:
    try:
        records = [r for r in _records(text[:200_000], ",")[:500] if r]
    except csv.Error:
        return False
    ref = _reference_width(records)
    return any(len(r) > ref and _cut(r) for r in records)


def _comma_header(text: str) -> bool:
    for line in re.split(r"\r\n|\r|\n", text[:20_000])[:30]:
        try:
            cells = [c.strip() for c in next(csv.reader([line]))]
        except (csv.Error, StopIteration):
            continue
        words = [c for c in cells if c]
        if len(words) >= 2 and all(any(ch.isalpha() for ch in c) and not any(ch.isdigit() for ch in c) for c in words):
            return True
    return False


def _money_cut(records: list[list[str]]) -> bool:
    from doublecheck.reader.model import money_header

    header: dict[int, str] = {}
    for rec in records:
        if len([c for c in rec if c.strip()]) >= 2 and all(not any(ch.isdigit() for ch in c) for c in rec):
            header = dict(enumerate(rec))
            continue
        for i in range(len(rec) - 1):
            if money_header(header.get(i, "")) and _CUT_A.match(rec[i].strip()) and _CUT_B.match(rec[i + 1].strip()):
                return True
    return False


def _shape(text: str, delim: str) -> tuple[int, float, float] | None:
    try:
        recs = [r for r in _records(text[:200_000], delim)[:500] if r and any(c.strip() for c in r)]
    except csv.Error:
        return None
    multi = [r for r in recs if len(r) > 1]
    if not multi:
        return None
    width = Counter(len(r) for r in multi).most_common(1)[0][0]
    narrow = Counter(len(r) for r in multi if len(r) < width)
    if narrow and narrow.most_common(1)[0][1] >= 0.3 * len(multi):
        width = narrow.most_common(1)[0][0]
    lens = [len(_strip_trailing(r, width)) if len(r) == width + 1 else len(r) for r in multi]
    at, i = 0, 0
    while i < len(lens):
        j = i
        while j < len(lens) and lens[j] == lens[i]:
            j += 1
        if j - i >= 3 or lens[i] == width:
            at += j - i
        i = j
    first = next(i for i, r in enumerate(recs) if len(r) > 1)
    return width, at / len(multi), len(multi) / (len(recs) - first)


def prove_delimiter(text: str, dec: str) -> tuple[str, str] | None | str:
    proved: list[tuple[str, str, float]] = []
    comma_cuts = False
    for d, word in _DELIMS:
        if d == "," and _commas_in_numbers(text) and not _comma_header(text):
            comma_cuts = True
            continue
        shape = _shape(text, d)
        if d == "," and shape is not None and _wider_cut(text):
            comma_cuts = True
            continue
        if shape is None or shape[0] < 2 or shape[1] < 0.9 or shape[2] < 0.5:
            continue
        if _cuts(text, d, dec):
            comma_cuts = comma_cuts or d == ","
            continue
        proved.append((d, word, shape[2]))
    if proved:
        best = max(c for _, _, c in proved)
        proved = [x for x in proved if x[2] >= best - 0.2]
    if len(proved) > 1:
        for line in re.split(r"\r\n|\r|\n", text[:20_000])[:30]:
            if not line.strip() or _NOT_HEADING.search(line):
                continue
            splits = [x for x in proved if len([c for c in next(csv.reader([line], delimiter=x[0]), []) if c.strip()]) > 1]
            if splits:
                proved = splits
                break
    if len(proved) == 1:
        return proved[0][0], proved[0][1]
    if len(proved) > 1:
        return "two"
    return "cut" if comma_cuts else None


def read_text(raw: bytes) -> Read:
    text, enc = decode(raw)
    kind = sniff(text)
    if kind == "html":
        raise refuse("I7")
    if kind == "ofx":
        from doublecheck.reader.ofx import read_ofx

        got = read_ofx(text)
        got.detected["encoding"] = enc
        return got
    dec = tokens.style(text)
    picked = prove_delimiter(text, dec)
    notes: Counter[str] = Counter()
    if picked == "two":
        raise refuse("I15")
    if picked == "cut" and not _report_shaped(text) and not _commas_in_numbers(text):
        raise refuse("I12")
    if picked is None or picked == "cut":
        lines = re.split(r"\r\n|\r|\n", text)
        if lines and lines[-1] == "":
            lines.pop()
        got = Read("text", notes=notes)
        got.parts.append(lines_part("", "", lines, notes, got.flags, got.tally, dec))
        got.raw_texts.append((text, dec))
        got.detected = {"encoding": enc, "line_end": line_end(text), "shape": "lines", "decimal": dec}
        return got
    delim, word = picked
    try:
        records = _records(text, delim)
    except csv.Error:
        raise refuse("I9") from None
    if delim == "," and (_money_cut(records) or any(len(r) > _reference_width(records) and _cut(r)
                                                     for r in records)):
        raise refuse("I12")
    got = Read("csv", notes=notes)
    got.parts.append(grid_part("", "grid", "", records, notes=notes, flags=got.flags, tally=got.tally, dec=dec))
    if delim == ",":
        got.raw_texts.extend((c, dec) for r in records for c in r)
    else:
        got.raw_texts.append((text, dec))
    widths = Counter(len(r) for r in records if r)
    if len(widths) > 1:
        notes["ragged_rows"] = sum(n for w, n in widths.items() if w != widths.most_common(1)[0][0])
    notes["blank_rows"] = sum(1 for r in records if not r or not any(c.strip() for c in r))
    got.detected = {"encoding": enc, "delimiter": word, "line_end": line_end(text), "shape": "csv", "decimal": dec}
    return got


__all__ = ["decode", "line_end", "prove_delimiter", "read_text", "sniff"]
