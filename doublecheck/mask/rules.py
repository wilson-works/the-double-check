from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from typing import Final

from doublecheck.mask.printed import public_spans

TYPES: Final = ("SSN", "ITIN", "EIN", "COID", "ROUTING", "CARD", "ACCT", "LOAN", "NUM")
NO_DIGITS: Final = frozenset({"SSN", "ITIN", "EIN", "COID"})
LABEL_MIN: Final = 5
NUM_MIN: Final = 7

_MARK: Final = r"(?:[^\w\s\0]|_)"
_GAP: Final = rf"\s{{0,12}}+(?:{_MARK}\s{{0,12}}+){{0,3}}+"
_RUN: Final = re.compile(rf"\d(?:{_GAP}\d)*")
_WIDE_RUN: Final = re.compile(rf"\d(?:(?:(?:[^\w\n\0]|_)++|{_GAP})\d)*")
_NEAR_LEFT: Final = re.compile(rf"\d{_GAP}$")
_NEAR_RIGHT: Final = re.compile(rf"{_GAP}\d")
_DASH: Final = r"[-\u2010-\u2015\u2212]"
_DROP: Final = frozenset({"Cf", "Mn", "Me"})
_FILLERS: Final = frozenset("\u115f\u1160\u3164\uffa0")
_CLICKS: Final = frozenset("\u01c0\u01c1\u01c2\u01c3")
_CONTROL: Final = re.compile(r"[\x00-\x08\x0e-\x1b\x7f]")

_MONEY: Final = re.compile(
    r"(?<![\d.,])(?<!\d" + _MARK + r")"
    r"(?:(?:\d{1,2},\d{3},\d{3}|\d{1,3},\d{3})(?:\.\d{2})?|\d{1,8}\.\d{2})(?!\d|[.,]\d)"
)
_AMOUNT: Final = re.compile(_MONEY.pattern.replace(r"(?<!\d" + _MARK + r")", "", 1))
_Y4: Final = r"(?:19|20)\d{2}"
_MM: Final = r"(?:0?[1-9]|1[0-2])"
_DD: Final = r"(?:0?[1-9]|[12]\d|3[01])"
_MONTH_NAME: Final = (r"(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
                      r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE: Final = re.compile(
    rf"(?<!\d)(?<!\d[-/.])(?:{_Y4}([-/]){_MM}\1{_DD}|{_MM}([-/]){_DD}\2(?:{_Y4}|\d{{2}})|{_MM}/{_DD}"
    rf"|(?<![A-Za-z]){_MONTH_NAME}\.?[ \t]{{1,3}}{_DD}(?:st|nd|rd|th)?,?[ \t]{{1,3}}{_Y4}"
    rf"|{_DD}(?:st|nd|rd|th)?[ \t]{{1,3}}{_MONTH_NAME}\.?,?[ \t]{{1,3}}{_Y4})"
    r"(?!\d|[-/.]\d)"
)
PHONE: Final = re.compile(
    r"(?<!\d)(?<!\d[-.])(?:\+?1[-. ]?)?"
    r"(?:\([2-9]\d{2}\) ?[2-9]\d{2}-\d{4}|[2-9]\d{2}-[2-9]\d{2}-\d{4}|[2-9]\d{2}\.[2-9]\d{2}\.\d{4})"
    r"(?!\d|[-.]\d)"
)
MASK_TOKEN: Final = re.compile(r"\[(?:" + "|".join(TYPES) + r")-\d{0,4}\]")
_SCAN_MASK: Final = re.compile(r"\[ID-(?:\d{4}|HIDDEN)\]")
_LINE_BREAK: Final = re.compile(r"[^\S\n]*\n[^\S\n]*")
_LINE_RUN: Final = re.compile(r"\d(?:[^\S\n]{0,12}(?:[^\w\s\0]|_)?[^\S\n]{0,12}\d)*")

_SEP: Final = rf"(?:\s|{_MARK})++"
_SSN: Final = re.compile(rf"(?<!\d)(\d{{3}}){_SEP}(\d{{2}}){_SEP}\d{{4}}(?!\d)")
_EIN: Final = re.compile(rf"(?<!\d)\d{{2}}{_SEP}\d{{7}}(?!\d)")
_SSN_HEAD: Final = re.compile(rf"(?<!\d)\d{{3}}{_SEP}\d{{2}}{_SEP}$")
_EIN_HEAD: Final = re.compile(rf"(?<!\d)\d{{2}}{_SEP}$")
_CENTS_HEAD_SSN: Final = re.compile(r"\d{3}\.\d{2}\s+[-\u2212+($]?\s?")
_SIGN_AFTER_CENTS: Final = re.compile(r"\d\.\d{2}\s+[-\u2212+($]\s?$")
_CENTS_END: Final = re.compile(r"\.\d{2}$")
_SHORT_THEN_SIGN: Final = re.compile(r"(?<![\d.,])(?<!\d" + _MARK + r")\d{1,6}\s+[-\u2212+($]\s?$")
_SIGN_BEFORE_AMOUNT: Final = re.compile(
    r"\s+[-\u2212+($]\s?(?:\d{1,3}(?:,\d{3})+|\d{1,8})\.\d{2}(?!\d|[.,]\d)")
_DOLLAR_NEXT: Final = re.compile(r"\s+\$[ \t]?\d")
_BRACKETED: Final = re.compile(r"[(\[{]\s?(?:(?:\d{1,3}(?:,\d{3})+|\d{1,8})\.\d{2})\s?[)\]}]")
_STUCK_LEFT: Final = re.compile(rf"\d\s*+(?:{_MARK}\s*+)++$")
_STUCK_RIGHT: Final = re.compile(rf"\s*+(?:{_MARK}\s*+)++\d")
_REACH: Final = 512
_ITIN_MIDDLE: Final = frozenset([*range(50, 66), *range(70, 89), *range(90, 93), *range(94, 100)])

_LABELS: Final = (
    ("COID", r"co\.?\s?id(?![a-z])|company\s?id"),
    ("ROUTING", r"routing|aba(?![a-z])|rtn(?![a-z])|transit"),
    ("ITIN", r"itin(?![a-z])"),
    ("SSN", r"ssn(?![a-z])|ss\s?#|soc(?:ial)?\.?\s?sec"),
    ("EIN", r"f?ein(?![a-z])|tin(?![a-z])|tax\s?id|tax\s?payer\s?id|employer\s?id|federal\s?id"),
    ("CARD", r"card|visa|mastercard|amex(?![a-z])|discover"),
    ("LOAN", r"loan|mortgage"),
    (
        "ACCT",
        r"account|acct|acc(?![a-z])|acc(?=(?:number|num|nbr|no|id)(?![a-z]))|a/c(?![a-z])|member|dfi(?![a-z])"
        r"|iban(?![a-z])"
        r"|checking|savings|share(?![a-z])|chk(?![a-z])",
    ),
)
_LABEL: Final = re.compile(
    r"(?<![a-z])(?:" + "|".join(f"(?P<{t}>{p})" for t, p in _LABELS) + r")", re.I
)
_NUMBER_HEADER: Final = re.compile(
    r"(?<![a-z])(?:acct|a/c|member|dfi|iban|(?:bank|loan|mortgage|checking|savings)\s*account|"
    r"(?:account|acc|loan|mortgage)\s*(?:number|num|nbr|no|#|id))",
    re.I,
)
_WINDOW: Final = 40
_HEADER_MAX: Final = 40

_ABA_PREFIX: Final = frozenset([*range(0, 13), *range(21, 33), *range(61, 73), 80])


def normalize(text: str) -> str:
    s = unicodedata.normalize("NFKC", text)
    if s.isascii():
        return _CONTROL.sub("", s)
    out = []
    for c in s:
        if c.isdecimal():
            out.append(str(unicodedata.decimal(c)))
        elif c in _FILLERS or unicodedata.category(c) in _DROP or (unicodedata.category(c) == "Cc" and not c.isspace()):
            continue
        elif unicodedata.category(c) == "Lm" or c in _CLICKS:
            out.append("'")
        else:
            out.append(c)
    return "".join(out)


def aba_ok(d: str) -> bool:
    if len(d) != 9 or int(d[:2]) not in _ABA_PREFIX:
        return False
    n = [int(c) for c in d]
    return (3 * (n[0] + n[3] + n[6]) + 7 * (n[1] + n[4] + n[7]) + n[2] + n[5] + n[8]) % 10 == 0


def luhn_ok(d: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(d)):
        n = int(c)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _alone(s: str, a: int, b: int) -> bool:
    return not (_NEAR_LEFT.search(s[max(0, a - 64) : a]) or _NEAR_RIGHT.match(s, b, b + 64))


def _left(s: str, a: int) -> bool:
    return bool(_NEAR_LEFT.search(s[max(0, a - 64) : a]))


def _money(s: str, a: int, b: int) -> bool:
    left = _STUCK_LEFT.search(s, max(0, a - _REACH), a)
    if left and _SIGN_AFTER_CENTS.search(s, max(0, a - 16), a):
        left = None
    if left and _CENTS_END.search(s, a, b) and _SHORT_THEN_SIGN.search(s, max(0, a - 16), a):
        left = None
    right = _STUCK_RIGHT.match(s, b, b + _REACH)
    if right and _CENTS_END.search(s, a, b) and _SIGN_BEFORE_AMOUNT.match(s, b):
        right = None
    if right and a > 0 and _BRACKETED.match(s, a - 1, b + 1):
        right = None
    if right and _DOLLAR_NEXT.match(s, b):
        right = None
    if left or right:
        return False
    lead = len(_digits(s[a:b].split(".")[0]))
    ssn, ein = _SSN_HEAD.search(s, max(0, a - _REACH), a), _EIN_HEAD.search(s, max(0, a - _REACH), a)
    if ssn and _CENTS_HEAD_SSN.fullmatch(s, ssn.start(), a):
        ssn = None
    joined = (ssn and lead == 4 and _left(s, ssn.start())) or (ein and lead == 7 and _left(s, ein.start()))
    return not ((lead > 4 and ssn) or (lead > 7 and ein) or joined)


def joined_amounts(text: str) -> int:
    s = normalize(text)
    if sum(c.isdecimal() for c in s) < LABEL_MIN:
        return 0
    masked = bytearray(len(s))
    for a, b, _ in _spans(s, None):
        masked[a:b] = b"\x01" * (b - a)
    return sum(1 for m in _AMOUNT.finditer(s) if masked.find(1, *m.span()) != -1)


def walls(s: str, *, phones: bool = True, seams: list[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    found = [m.span() for m in MASK_TOKEN.finditer(s)] + [m.span() for m in _SCAN_MASK.finditer(s)]
    near = _blank(s, found + (seams or [])) if found or seams else s
    money = list(_MONEY.finditer(s))
    dates = list(_DATE.finditer(s))
    money_near = _blank(near, [d.span() for d in dates]) if dates else near
    found += [m.span() for m in money if _money(money_near, *m.span())]
    dated = _blank(near, [m.span() for m in _AMOUNT.finditer(s)])
    found += [m.span() for m in dates if not _date_stuck(dated, *m.span())]
    sep = _blank(s, seams) if seams else s
    if phones:
        found += [m.span() for m in PHONE.finditer(s) if _alone(sep, *m.span())]
    found += [(a, b) for a, b in public_spans(s) if _alone(sep, a, b)]
    if seams:
        ends = [a for a, _ in seams[1:]] + [len(s)]
        found += [(a, b) for (a, b), end in zip(seams, ends) if _SIGNED_CELL.fullmatch(s, b, end)]
    return found


_SIGNED_CELL: Final = re.compile(
    rf"\s*(?:{_DASH}|[+(])?\s*\$?\s*(?:{_DASH}\s*)?(?:\d{{1,3}}(?:,\d{{3}})+(?:\.\d{{2}})?|\d+\.\d{{2}})\)?\s*"
)
_DATE_MARK: Final = r"(?:(?![,;|])[^\w\s\0]|_)"
_DATE_LEFT: Final = re.compile(rf"\d{_DATE_MARK}{{1,3}}$")
_DATE_RIGHT: Final = re.compile(rf"{_DATE_MARK}{{1,3}}\d")


def _date_stuck(s: str, a: int, b: int) -> bool:
    return bool(_DATE_LEFT.search(s, max(0, a - 4), a) or _DATE_RIGHT.match(s, b))


def _blank(s: str, spans: list[tuple[int, int]]) -> str:
    chars = list(s)
    for a, b in spans:
        chars[a:b] = "\0" * (b - a)
    return "".join(chars)


def _digits(s: str) -> str:
    return "".join(c for c in s if c.isdecimal())


def _tail(kind: str, digits: str) -> str:
    return "" if kind in NO_DIGITS or kind.endswith("*") else digits[-4:]


def _runs(s: str, least: int, run: re.Pattern[str] = _RUN) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in run.finditer(s) if len(_digits(m.group())) >= least]


def header_type(cell: str) -> str | None:
    if not cell or len(cell) > _HEADER_MAX or any(c.isdecimal() for c in cell):
        return None
    text = re.sub(r"[_.\-]", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", cell))
    m = _LABEL.search(text)
    if not m:
        return None
    if m.lastgroup in ("ACCT", "LOAN") and not _NUMBER_HEADER.search(text):
        return None
    return m.lastgroup


def _spans(s: str, col_type: str | None) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    taken = bytearray(len(s))

    def claim(a: int, b: int, kind: str) -> None:
        if taken.find(1, a, b) == -1:
            spans.append((a, b, kind))
            taken[a:b] = b"\x01" * (b - a)

    bare = _blank(s, walls(s, phones=False))
    soft = _runs(bare, LABEL_MIN)
    shapes: list[tuple[int, int, str]] = []
    for m in _SSN.finditer(s):
        if _alone(bare, *m.span()):
            itin = m.group(1)[0] == "9" and int(m.group(2)) in _ITIN_MIDDLE
            shapes.append((m.start(), m.end(), "ITIN" if itin else "SSN"))
    for m in _EIN.finditer(s):
        if _alone(bare, *m.span()):
            shapes.append((m.start(), m.end(), "EIN"))

    def head_of(a: int, b: int) -> tuple[int, int]:
        return next(((x, y) for x, y, _ in shapes if x <= a and b <= y), (a, b))

    labels = list(_LABEL.finditer(s))
    i = 0
    for k, lm in enumerate(labels):
        end = lm.end()
        limit = min(end + _WINDOW, labels[k + 1].start() if k + 1 < len(labels) else len(s))
        while i < len(soft) and soft[i][0] < end:
            i += 1
        j = i
        while j < len(soft) and soft[j][0] < limit:
            a, b = soft[j]
            if s.count("\n", end, a) <= 1:
                claim(*head_of(a, b), lm.lastgroup or "ACCT")
            j += 1
    if col_type:
        for a, b in soft:
            claim(*head_of(a, b), col_type)
    for a, b, kind in shapes:
        claim(a, b, kind)
    hard = _blank(s, walls(s) + [(a, b) for a, b, _ in spans])
    for a, b in _runs(hard, NUM_MIN):
        d = _digits(s[a:b])
        claim(a, b, _kind_of(d))
    return _whole(s, sorted(spans))


def _whole(s: str, spans: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    if not spans:
        return spans
    covered = bytearray(len(s))
    for a, b, _ in spans:
        covered[a:b] = b"\x01" * (b - a)
    grown: list[tuple[int, int, str]] = []
    absorbed: set[int] = set()
    p = 0
    for a, b in _runs(_blank(s, walls(s)), 1, _WIDE_RUN):
        while p < len(spans) and spans[p][1] <= a:
            p += 1
        hit = []
        q = p
        while q < len(spans) and spans[q][0] < b:
            hit.append(q)
            q += 1
        if hit and (len(hit) > 1 or any(s[i].isdecimal() and not covered[i] for i in range(a, b))):
            grown.append((min(a, spans[hit[0]][0]), max(b, spans[hit[-1]][1]), spans[hit[0]][2]))
            absorbed.update(hit)
    return _coalesce([sp for q, sp in enumerate(spans) if q not in absorbed] + grown)


def _coalesce(spans: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for a, b, kind in sorted(spans):
        if out and a < out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]), out[-1][2])
        else:
            out.append((a, b, kind))
    return out


def mask_text(text: str, col_type: str | None = None) -> tuple[str, Counter[str]]:
    parts, counts = mask_parts([text], "", [col_type])
    return parts[0], counts


_IN_NUMBER: Final = r"[-./_\u2010-\u2015\u2212]"
_LETTER_RUN_LEFT: Final = re.compile(rf"\d{_IN_NUMBER}*$")
_LETTER_RUN_RIGHT: Final = re.compile(rf"{_IN_NUMBER}*\d")
_LETTER_RUN_LEFT_SP: Final = re.compile(rf"\d(?:[^\S\n]|{_IN_NUMBER})*$")
_LETTER_RUN_RIGHT_SP: Final = re.compile(rf"(?:[^\S\n]|{_IN_NUMBER})*\d")


def _shadow(part: str) -> str:
    from doublecheck.mask.ocr_text import _LOOKALIKE, fold

    folded = fold(part)
    if len(folded) != len(part):
        return part
    full = "".join(f if o in _LOOKALIKE else o for o, f in zip(part, folded))
    if full == part:
        return part
    out = list(full)
    x = 0
    while x < len(part):
        if part[x] == full[x]:
            x += 1
            continue
        y = x
        while y < len(part) and part[y] != full[y]:
            y += 1
        if not _run_ok(full, x, y):
            out[x:y] = part[x:y]
        x = y
    for m in (*MASK_TOKEN.finditer(part), *_SCAN_MASK.finditer(part)):
        out[m.start() : m.end()] = part[m.start() : m.end()]
    return "".join(out)


def _run_ok(shadow: str, x: int, y: int) -> bool:
    lo, hi = x, y
    while lo > 0 and _WORD_CHAR.match(shadow[lo - 1]):
        lo -= 1
    while hi < len(shadow) and _WORD_CHAR.match(shadow[hi]):
        hi += 1
    if (lo > 0 and shadow[lo - 1].isalpha()) or (hi < len(shadow) and shadow[hi].isalpha()):
        return False
    near_l, near_r = shadow[max(0, x - 16) : x], shadow[y : y + 16]
    touch = _LETTER_RUN_LEFT.search(near_l) or _LETTER_RUN_RIGHT.match(near_r)
    between = _LETTER_RUN_LEFT_SP.search(near_l) and _LETTER_RUN_RIGHT_SP.match(near_r)
    return bool(touch or between)


_FIXED_KINDS: Final = frozenset(["SSN", "EIN", "ITIN"])
_WORD_CHAR: Final = re.compile(rf"[\d]|{_IN_NUMBER}")
_CENTS_IN: Final = re.compile(r"\d[.,]\d{2}(?!\d)")


def _number_shaped(part: str, shadow: str, a: int, b: int, kind: str = "NUM") -> bool:
    fixed = kind in _FIXED_KINDS
    if not fixed and _CENTS_IN.search(shadow, a, b):
        return False
    x = a
    while x < b:
        if part[x] == shadow[x]:
            x += 1
            continue
        y = x
        while y < b and part[y] != shadow[y]:
            y += 1
        if not _run_ok(shadow, x, y):
            return False
        left = x > 0 and part[x - 1].isdecimal()
        right = y < len(part) and part[y].isdecimal()
        if not (left or right) and not fixed:
            return False
        if kind == "NUM" and not ((left and right) or (x == a and right) or (y == b and left)):
            return False
        x = y
    return True


def _folded_spans(part: str, col_type: str | None) -> tuple[list[tuple[int, int, str]], str]:
    shadow = _shadow(part)
    if shadow == part:
        return [], part
    found = [
        (a, b, k)
        for a, b, k in _spans(shadow, col_type)
        if any(part[i] != shadow[i] for i in range(a, b))
        and sum(c.isdecimal() for c in part[a:b]) >= LABEL_MIN
        and _number_shaped(part, shadow, a, b, k)
    ]
    return found, shadow


def mask_parts(
    parts: list[str],
    joiner: str,
    col_types: list[str | None] | None = None,
    *,
    whole_across: bool = False,
) -> tuple[list[str], Counter[str]]:
    norm = [normalize(p) for p in parts]
    starts: list[int] = []
    spans: list[tuple[int, int, str]] = []
    shade: dict[tuple[int, int], str] = {}
    pos = 0
    for i, part in enumerate(norm):
        starts.append(pos)
        if sum(c.isdecimal() for c in part) >= LABEL_MIN:
            col = col_types[i] if col_types else None
            own = [(pos + a, pos + b, k) for a, b, k in _spans(part, col)]
            extra, shadow = _folded_spans(part, col)
            for a, b, k in extra:
                lo_, hi_ = a, b
                for sa, sb, _ in own:
                    if sa - pos < b and a < sb - pos:
                        lo_, hi_ = min(lo_, sa - pos), max(hi_, sb - pos)
                own = [sp for sp in own if not (sp[0] - pos < hi_ and lo_ < sp[1] - pos)]
                own.append((pos + lo_, pos + hi_, k))
                shade[(pos + lo_, pos + hi_)] = _digits(shadow[lo_:hi_])
            spans += own
        blank = None
        for m in _SCAN_MASK.finditer(part):
            br = _LINE_BREAK.match(part, m.end())
            if br:
                blank = _blank(part, walls(part)) if blank is None else blank
                run = _LINE_RUN.match(blank, br.end())
                if run and len(_digits(run.group())) >= 4:
                    a, b = pos + run.start(), pos + run.end()
                    b = max([b, *(sp[1] for sp in spans if sp[0] < b and a < sp[1])])
                    spans = [sp for sp in spans if sp[1] <= a or b <= sp[0]] + [(a, b, "NUM*")]
        pos += len(part) + len(joiner)
    cross: list[tuple[int, int, bool]] = []
    if len(norm) > 1:
        joined = joiner.join(norm)
        covered = bytearray(len(joined))
        for a, b, _ in spans:
            covered[a:b] = b"\x01" * (b - a)
        seams = None if joiner.isspace() else [(st - len(joiner), st) for st in starts[1:]]
        for a, b in _runs(_blank(joined, walls(joined, seams=seams)), 1):
            first, last = bisect_right(starts, a) - 1, bisect_right(starts, b - 1) - 1
            if first == last:
                continue
            hit = [sp for sp in spans if sp[0] < b and a < sp[1]]
            digits = [i for i in range(a, b) if joined[i].isdecimal()]
            showing = any(not covered[i] for i in digits)
            if (showing and (len(digits) >= NUM_MIN or hit)) or (whole_across and len(digits) >= NUM_MIN):
                spans = [sp for sp in spans if sp not in hit]
                x0, x1 = min([a, *(sp[0] for sp in hit)]), max([b, *(sp[1] for sp in hit)])
                labelled = any(k not in NO_DIGITS and k != "NUM" and not k.endswith("*") for _, _, k in hit)
                bare = not labelled and not _tail(_kind_of(joined[x0:x1]), "x")
                hide = bare or any(k in NO_DIGITS for _, _, k in hit)
                cross.append((x0, x1, hide))
    counts: Counter[str] = Counter(kind.rstrip("*") for _, _, kind in spans)
    counts["NUM"] += len(cross)
    counts += Counter()
    out = []
    for i, part in enumerate(norm):
        lo, hi = starts[i], starts[i] + len(part)
        edits = [
            (a - lo, b - lo, f"[{k.rstrip('*')}-{_tail(k, shade.get((a, b)) or _digits(part[a - lo : b - lo]))}]")
            for a, b, k in spans
            if lo <= a < hi
        ]
        for a, b, hide in cross:
            x, y = max(a, lo), min(b, hi)
            if x < y:
                tail = _digits(part[x - lo : y - lo])[-4:] if b <= hi and not hide else ""
                edits.append((x - lo, y - lo, f"[NUM-{tail}]"))
        pieces, at = [], 0
        for x, y, token in sorted(edits):
            pieces += [part[at:x], token]
            at = y
        out.append("".join(pieces) + part[at:])
    return out, counts


def mask_rows(rows: list[list[str]]) -> tuple[list[list[str]], Counter[str]]:
    cols: dict[int, str] = {}
    counts: Counter[str] = Counter()
    out: list[list[str]] = []
    for row in rows:
        cells, n = mask_parts(row, ", ", [cols.get(c) for c in range(len(row))])
        out.append(cells)
        counts.update(n)
        for c, cell in enumerate(row):
            kind = header_type(cell)
            if kind:
                cols[c] = kind
    for c, chain in _wraps(out):
        cells, n = _mask_across([out[r][c] for r in chain])
        for r, cell in zip(chain, cells):
            out[r][c] = cell
        counts.update(n)
    return out, counts


_IS_MARK: Final = re.compile(_MARK)
_LETTER: Final = re.compile(r"[^\W\d_]")
_WIDE_ACROSS: Final = re.compile(rf"\d(?:(?:\s|{_MARK})*+\d)*+")
_HEAD: Final = re.compile(rf"(?:\s|(?!\[){_MARK})*+(?:\d|{MASK_TOKEN.pattern})")
_ID_MASK_END: Final = re.compile(r"\[(?:" + "|".join(sorted(NO_DIGITS)) + rf")-\](?:\s|{_MARK})*$")


def _past(s: str, i: int, step: int) -> tuple[int, bool]:
    mark = False
    while 0 <= i < len(s) and s[i] != "\0" and (s[i].isspace() or _IS_MARK.fullmatch(s[i])):
        mark = mark or not s[i].isspace()
        i += step
    return i, mark


def _wraps(rows: list[list[str]]) -> list[tuple[int, list[int]]]:
    found: list[tuple[int, list[int]]] = []
    for c in range(max((len(r) for r in rows), default=0)):
        chain: list[int] = []
        for r in range(len(rows) - 1):
            if c < len(rows[r]) and c < len(rows[r + 1]) and _joins(rows[r][c], rows[r + 1][c]):
                chain = chain or [r]
                chain.append(r + 1)
            elif chain:
                found.append((c, chain))
                chain = []
        if chain:
            found.append((c, chain))
    return found


def _joins(above: str, below: str) -> bool:
    a, b = above.rstrip(), below.lstrip()
    end, _ = _past(a, len(a) - 1, -1)
    ends = (0 <= end and a[end].isdecimal()) or bool(_ID_MASK_END.search(a))
    if not ends or _SIGNED_CELL.fullmatch(a) or not _HEAD.match(b):
        return False
    j, seams, _ = _joined([above, below])
    blank = _blank(j, walls(j, seams=seams))
    masks = [m.span() for m in MASK_TOKEN.finditer(j)]
    cut = seams[0][0]
    p, mark_a = _past(blank, cut - 1, -1)
    q, _ = _past(blank, cut + 1, 1)
    kinds = [_shown(blank, masks, p), _shown(blank, masks, q)]
    if kinds[0] == "digit" and kinds[1] is None and mark_a and _AMOUNT.match(j, max(q, 0)):
        return True
    if None in kinds or kinds == ["mask", "mask"]:
        return False
    return bool(
        mark_a or (below[:1].isspace() and _LETTER.search(blank, 0, cut))
        or any(m.start() < cut < m.end() for pat in (_SSN, _EIN) for m in pat.finditer(blank))
    )


def _shown(blank: str, masks: list[tuple[int, int]], i: int) -> str | None:
    if not 0 <= i < len(blank):
        return None
    if blank[i].isdecimal():
        return "digit"
    return "mask" if any(a <= i < b for a, b in masks) else None


def _joined(cells: list[str]) -> tuple[str, list[tuple[int, int]], list[tuple[int, int, int]]]:
    kept, where, at = [], [], 0
    for k, cell in enumerate(cells):
        lo = len(cell) - len(cell.lstrip()) if k else 0
        hi = len(cell.rstrip()) if k < len(cells) - 1 else len(cell)
        hi = max(hi, lo)
        kept.append(cell[lo:hi])
        where.append((at, lo, hi))
        at += hi - lo + 1
    return "\n".join(kept), [(w[0] - 1, w[0]) for w in where[1:]], where


def _kind_of(run: str) -> str:
    m = _SSN.fullmatch(run)
    if m:
        return "ITIN" if m.group(1)[0] == "9" and int(m.group(2)) in _ITIN_MIDDLE else "SSN"
    if _EIN.fullmatch(run):
        return "EIN"
    d = _digits(run)
    kind = "ROUTING" if aba_ok(d) else "CARD" if 12 <= len(d) <= 19 and luhn_ok(d) else "NUM"
    return kind + "*" if len(d) == 9 else kind


def _mask_across(cells: list[str]) -> tuple[list[str], Counter[str]]:
    j, seams, where = _joined(cells)
    blank = _blank(j, walls(j, seams=seams))
    masks = [m.span() for m in MASK_TOKEN.finditer(j)]
    cuts = [a for a, _ in seams]
    runs = _runs(blank, 1)
    claims: list[tuple[int, int, str, str | None]] = []
    emptied: list[tuple[int, int, str]] = []
    folded: Counter[str] = Counter()
    for a, b in runs:
        if any(a < c < b for c in cuts) and len(_digits(j[a:b])) >= NUM_MIN:
            claims.append((a, b, _kind_of(j[a:b]), None))
    taken = {(a, b) for a, b, _, _ in claims}
    for c in cuts:
        p, mark_a = _past(blank, c - 1, -1)
        q, _ = _past(blank, c + 1, 1)
        left, right = _shown(blank, masks, p), _shown(blank, masks, q)
        if left == "mask" and right == "digit":
            run = next((r for r in runs if r[0] == q), None)
            mask = next(m for m in masks if m[0] <= p < m[1])
            if run and run not in taken:
                kind = j[mask[0] + 1 : j.index("-", mask[0])]
                claims.append((*run, kind, _tail(kind, _digits(j[mask[0] : mask[1]]) + _digits(j[slice(*run)]))))
                if (*mask, kind) not in emptied:
                    emptied.append((*mask, kind))
                folded[kind] += 1
                taken.add(run)
        elif left == "digit":
            run = next((r for r in runs if r[1] == p + 1), None)
            if not run or run in taken:
                continue
            if right == "mask":
                mask = next(m for m in masks if m[0] <= q < m[1])
                kind = j[mask[0] + 1 : j.index("-", mask[0])]
                claims.append((*run, kind, ""))
                folded[kind] += 1
                taken.add(run)
            elif mark_a and q < len(j) and j[q].isdecimal():
                amount = _AMOUNT.match(j, q)
                whole = _digits(amount.group().split(".")[0]) if amount else ""
                if amount and len(_digits(j[slice(*run)])) + len(whole) >= NUM_MIN:
                    claims.append((*run, "NUM", ""))
                    taken.add(run)
    if not claims:
        return cells, Counter()
    edits: list[list[tuple[int, int, str]]] = [[] for _ in cells]
    for a, b, kind, keep in claims:
        for k, (st, lo, hi) in enumerate(where):
            x, y = max(a, st), min(b, st + hi - lo)
            digits = [i for i in range(x, y) if j[i].isdecimal()]
            if not digits:
                continue
            last = b <= st + hi - lo
            tail = ("" if not last else _tail(kind, _digits(j[x:y])) if keep is None else keep)
            edits[k].append((digits[0] - st + lo, digits[-1] + 1 - st + lo, f"[{kind.rstrip('*')}-{tail}]"))
    for a, b, kind in emptied:
        for k, (st, lo, hi) in enumerate(where):
            if st <= a < st + hi - lo:
                edits[k].append((a - st + lo, b - st + lo, f"[{kind}-]"))
    out = []
    for cell, ed in zip(cells, edits):
        for x, y, token in sorted(ed, reverse=True):
            cell = cell[:x] + token + cell[y:]
        out.append(cell)
    return out, Counter(kind.rstrip("*") for _, _, kind, _ in claims) - folded


_RESCAN_JOIN: Final = re.compile(rf"(?<=\d)(?:\s|{_MARK})+(?=\d)")
_CONFUSABLE: Final = re.compile(r"(?:(?<=\d)|(?<=\d[-. ]))[OoIlSB](?=[-. ]?\d)")
_CONFUSED: Final = str.maketrans("OoIlSB", "001158")


def rescan(text: str, *, seams: list[tuple[int, int]] | None = None, normalized: bool = False) -> int:
    t = text if normalized else normalize(text)
    if len(t) != len(text):
        seams = None
    read = [m.start() for m in _CONFUSABLE.finditer(t)]
    t = _CONFUSABLE.sub(lambda m: m.group().translate(_CONFUSED), t)
    bars = walls(t, seams=seams)
    if seams and read:
        guessed = bytearray(len(t))
        for i in read:
            guessed[i] = 1
        bars += [(a, b) for a, b in seams if _guessed_run(t, guessed, a, -1) or _guessed_run(t, guessed, b, 1)]
    masks = [m.span() for m in MASK_TOKEN.finditer(t)]
    t = _blank(t, bars)
    touching = _touching(t, masks, seams)
    t = _RESCAN_JOIN.sub("", t)
    return len(re.findall(r"\d{7,}", t)) + touching


_TOUCH_LEFT: Final = re.compile(r"\d(?:[^\w\n\0]|_)*$")
_TOUCH_RIGHT: Final = re.compile(r"(?:[^\w\n\0]|_)*\d")


def _touching(t: str, masks: list[tuple[int, int]], seams: list[tuple[int, int]] | None) -> int:
    if not masks:
        return 0
    if seams:
        chars = list(t)
        for a, b in seams:
            chars[a:b] = "\n" * (b - a)
        t = "".join(chars)
    return sum(
        1
        for a, b in masks
        if _TOUCH_LEFT.search(t, max(0, a - _REACH), a) or _TOUCH_RIGHT.match(t, _past_cents(t, b), b + _REACH)
    )


_KEPT_CENTS: Final = re.compile(r"\.\d{2}(?!\d)")


def _past_cents(t: str, b: int) -> int:
    m = _KEPT_CENTS.match(t, b)
    return m.end() if m else b


def _guessed_run(t: str, guessed: bytearray, at: int, step: int) -> bool:
    i = at - 1 if step < 0 else at
    while 0 <= i < len(t) and t[i].isdecimal():
        if guessed[i]:
            return True
        i += step
    return False


def rescan_rows(rows: list[list[str]]) -> int:
    total = 0
    normal = []
    for row in rows:
        cells = [normalize(cell) for cell in row]
        normal.append(cells)
        seams, at = [], 0
        for cell in cells[:-1]:
            at += len(cell)
            seams.append((at, at + 2))
            at += 2
        total += rescan(", ".join(cells), seams=seams, normalized=True)
    for c, chain in _wraps(normal):
        total += _rescan_across([normal[r][c] for r in chain])
    if _statement_lines(normal):
        total += _rescan_line_breaks([row[0] if row else "" for row in normal])
    return total


_PULLED: Final = re.compile(r"@[a-z]{1,3}(?![a-z])")
_POSITION: Final = re.compile(r"f\d+(?: [a-z]+\d*)* r\d+(?: hidden)?")
_WIDE_TAIL: Final = re.compile(rf"\d(?:(?:\s|{_MARK})*+\d)*+\Z")


def _statement_lines(rows: list[list[str]]) -> bool:
    return bool(rows) and all(row and _POSITION.fullmatch(row[-1].strip()) for row in rows) and any(
        len(row) > 1 and _PULLED.search(row[0]) for row in rows
    )


def _rescan_line_breaks(lines: list[str]) -> int:
    found = 0
    tails = []
    for line in lines:
        blank = _blank(line, walls(line))
        end, _ = _past(blank, len(blank) - 1, -1)
        start, _ = _past(blank, 0, 1)
        head = _WIDE_ACROSS.match(blank, start) if start < len(blank) else None
        tail = _WIDE_TAIL.search(blank[: end + 1]) if 0 <= end else None
        tails.append((head.group() if head else "", tail.group() if tail else ""))
    for (_, above), (below, _) in zip(tails, tails[1:]):
        if above and below and len(_digits(above)) + len(_digits(below)) >= NUM_MIN:
            found += 1
    return found


def _rescan_across(cells: list[str]) -> int:
    j, seams, _ = _joined(cells)
    blank = _blank(j, walls(j, seams=seams))
    masks = [m.span() for m in MASK_TOKEN.finditer(j)]
    cuts = [a for a, _ in seams]
    found = sum(
        1
        for m in _WIDE_ACROSS.finditer(blank)
        if any(m.start() < c < m.end() for c in cuts) and len(_digits(m.group())) >= NUM_MIN
    )
    for c in cuts:
        sides = {_shown(blank, masks, _past(blank, c - 1, -1)[0]), _shown(blank, masks, _past(blank, c + 1, 1)[0])}
        found += sides == {"mask", "digit"}
    return found


_CENTS_HEAD: Final = re.compile(r"\d{1,3}(?:,\d{3})?|\d,\d{3},\d{3}|\d{1,7}")


def kept_as_written(span: str) -> bool:
    s = span.strip().strip("()").removeprefix("-").removesuffix("-").removeprefix("$")
    if _DATE.fullmatch(s):
        return True
    head, dot, cents = s.rpartition(".")
    return bool(dot and len(cents) == 2 and cents.isdigit() and _CENTS_HEAD.fullmatch(head) and _MONEY.fullmatch(s))


__all__ = [
    "MASK_TOKEN",
    "TYPES",
    "aba_ok",
    "header_type",
    "joined_amounts",
    "kept_as_written",
    "luhn_ok",
    "mask_parts",
    "mask_rows",
    "mask_text",
    "normalize",
    "rescan",
    "rescan_rows",
    "walls",
]
