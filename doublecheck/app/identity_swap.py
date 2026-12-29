from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from doublecheck.app.vault_words import CLIENT_CODE

SEAM = "\x1f"
USED, NO_CODE, NO_RECORD, UNUSABLE = "used", "no_code", "no_record", "unusable"
RULE = "identity"
_KIND = {"NAME": "NAME", "OWNER": "NAME", "ADDR": "ADDRESS", "PHONE": "PHONE", "EMAIL": "EMAIL", "WEB": "WEB"}
_MARK = re.compile(r"\[([^\[\]\n]{1,40})\]")
_KIND_MASK = re.compile(r"[A-Z0-9][A-Z0-9_# -]*")
_STAMP = re.compile(r",*\s*f\d+(?:\s+[ps]\d+)?\s+r\d+\s*$")
_COLUMN = re.compile(r"(?<![A-Za-z0-9._%+\-])(?:CR|DR)?@[a-z]{1,2}(?:CR|DR)?(?![A-Za-z0-9.@])")
_SECOND = "-- Second reading, from the page picture --"
_BOX = re.compile(r"\b(?:p\.?\s*o\.?|post\s+office)\s*box\b", re.IGNORECASE)
_BOX_NUMBER = re.compile(_BOX.pattern + r"(?:\W{0,4}\d+)?", re.IGNORECASE)
_WHY = {"last_name": "last name", "first_name": "first name", "brand_or_email": "business name or email",
        "name_words": "business name", "initials": "business initials", "name_cut": "name cut short",
        "brand_cut": "business name cut short", "vowels_dropped": "business name without its vowels",
        "one_letter_off": "a name one letter off", "ocr_near": "a name misread", "spaced_letters": "spaced-out letters",
        "street": "street", "street_short": "street", "city_line": "town and ZIP", "po_box": "P.O. Box",
        "email": "email", "phone": "phone"}

_MASK_FOR = {"street": "ADDRESS", "street_short": "ADDRESS", "city_line": "ADDRESS", "po_box": "ADDRESS", "email": "EMAIL",
             "phone": "PHONE"}

NO_CODE_HINT = ("No client code yet, so the client's own name is not turned into its code. Set the client code; when "
                "the client has an identity record, the file is read again by itself.")


def _hint(state: dict[str, Any]) -> str:
    code, kind = state.get("code"), state.get("state")
    if kind == NO_CODE:
        return NO_CODE_HINT
    if kind == NO_RECORD:
        return f"Client {code} has no identity record in Double Check yet, so its name is masked by kind only."
    if kind == UNUSABLE:
        return f"Client {code}'s identity record can't be used ({state.get('why')}), so its name is masked by kind only."
    return ""


def record_for(vault: Any, meta: dict[str, Any]) -> Path | None:
    code = str(meta.get("client_code") or "")
    if not CLIENT_CODE.match(code):
        return None
    return vault._sub("records", f"{code}.json")


def fingerprint(path: Path | None) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest() if path is not None else None
    except OSError:
        return None


def load_for(record: Path | None, load: Callable[[Path], Any], refused: type[Exception]) -> tuple[Any, dict[str, Any]]:
    if record is None:
        return None, {"code": None, "state": NO_CODE}
    record = Path(record)
    named = record.stem if CLIENT_CODE.match(record.stem) else None
    if not record.is_file():
        return None, {"code": named, "state": NO_RECORD}
    try:
        ident = load(record)
    except refused as why:
        return None, {"code": named, "state": UNUSABLE, "why": str(why)}
    code = str(ident.record.code)
    if named is not None and code != named:
        return None, {"code": named, "state": UNUSABLE, "why": "the record holds another client's code"}
    return ident, {"code": code, "state": USED, "record_sha256": fingerprint(record)}


def add_hint(pages: list[dict[str, Any]], state: dict[str, Any]) -> None:
    said = _hint(state)
    if said and pages:
        pages[0]["hint"] = f"{said} {pages[0]['hint']}" if pages[0].get("hint") else said


def _fields(line: str) -> list[tuple[int, int]]:
    spans, i, n = [], 0, len(line)
    while i <= n:
        if i < n and line[i] == '"':
            j = i + 1
            while j < n and not (line[j] == '"' and (j + 1 >= n or line[j + 1] != '"')):
                j += 2 if line[j] == '"' else 1
            spans.append((i + 1, j))
            i = line.find(",", j)
        else:
            k = line.find(",", i)
            spans.append((i, n if k < 0 else k))
            i = k
        if i < 0:
            break
        i += 1
    return spans


def view(line: str) -> str:
    chars = list(line)
    stamp = _STAMP.search(line)
    end = stamp.start() if stamp else len(line)
    if stamp:
        chars[stamp.start():] = " " * (len(line) - stamp.start())
        inside = [False] * len(line)
        for a, b in _fields(line[:end]):
            inside[a:b] = [True] * (b - a)
        for k in range(end):
            if line[k] == "," and not inside[k]:
                chars[k] = SEAM
    for m in _COLUMN.finditer(line, 0, end):
        chars[m.start():m.end()] = " " * (m.end() - m.start())
    for k in range(end):
        if line[k] == ";":
            chars[k] = SEAM
    return "".join(chars)


def pair_view(line: str) -> str:
    text = view(line)
    stamp = _STAMP.search(line)
    if not stamp:
        return text
    chars = list(text)
    for a, b in _fields(line[:stamp.start()]):
        if a > 0 and line[a - 1] == '"':
            chars[a - 1] = " "
            if b < stamp.start() and line[b] == '"':
                chars[b] = " "
    return "".join(chars)


def is_mask(body: str, ident: Any) -> bool:
    code = re.escape(str(ident.record.code))
    if re.fullmatch(code + r"(?:-(?:OWNER-\d+|ADDR|PHONE|EMAIL|WEB|P\d+|PADDR))?", body):
        return True
    return _KIND_MASK.fullmatch(body) is not None and not ident.record_doubts(body)


def _masks_in(line: str, ident: Any) -> list[tuple[int, int]]:
    return [m.span() for m in _MARK.finditer(line) if is_mask(m.group(1), ident)]


def _readable(line: str, ident: Any) -> str:
    text = view(line)
    for a, b in _masks_in(line, ident):
        text = text[:a] + " " * (b - a) + text[b:]
    return text


def _skip(line: str) -> bool:
    return line == _SECOND or line.startswith("[page ")


def _pair_spans(ident: Any, a: str, b: str, seen: frozenset[str]) -> tuple[list[tuple[int, int, str, str]],
                                                                            list[tuple[int, int, str, str]]]:
    first: list[tuple[int, int, str, str]] = []
    second: list[tuple[int, int, str, str]] = []
    cut = len(a)
    for s, e, tok, kind in ident.matches(a + " " + b, seen):
        if not (s < cut < e - 1):
            continue
        s2, e1 = cut + 1, cut
        while e1 > s and a[e1 - 1].isspace():
            e1 -= 1
        while s2 < e and b[s2 - cut - 1].isspace():
            s2 += 1
        if e1 > s and e > s2 and re.search(r"[A-Za-z]", a[s:e1]) and re.search(r"[A-Za-z]", b[s2 - cut - 1:e - cut - 1]):
            first.append((s, e1, tok, kind))
            second.append((s2 - cut - 1, e - cut - 1, tok, kind))
    return first, second


def _town(ident: Any, line: str) -> tuple[int, int] | None:
    end = len(line)
    while stamp := _STAMP.search(line, 0, end):
        end = stamp.start()
    if end < len(line):
        fields = _fields(line[:end])
        if not fields or any(line[x:y].strip() for x, y in fields[1:]):
            return None
        a, b = fields[0]
    else:
        a, b = 0, len(line)
    text = line[a:b]
    s, e = a + len(text) - len(text.lstrip()), a + len(text.rstrip())
    if e <= s or _MARK.search(line[s:e]) and not re.search(r"\[NUM-", line[s:e]):
        return None
    return (s, e) if ident.town_line(line[s:e]) else None


def _spans(ident: Any, lines: list[str], seen: frozenset[str]) -> list[list[tuple[int, int, str, str]]]:
    views = [view(x) for x in lines]
    found: list[list[tuple[int, int, str, str]]] = [[] for _ in lines]
    for i, line in enumerate(lines):
        if not _skip(line):
            found[i] += ident.matches(views[i], seen)
    for i in range(len(lines) - 1):
        if not (_skip(lines[i]) or _skip(lines[i + 1])):
            one, two = _pair_spans(ident, pair_view(lines[i]), pair_view(lines[i + 1]), seen)
            found[i] += one
            found[i + 1] += two
    for i in range(len(lines) - 1):
        if any(k == "ADDR" for *_, k in found[i]) and not found[i + 1] and not _skip(lines[i + 1]):
            town = _town(ident, lines[i + 1])
            if town:
                found[i + 1].append((town[0], town[1], f"[{ident.record.code}-ADDR]", "ADDR"))
    out = []
    for spans in found:
        spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
        kept, at = [], 0
        for s in spans:
            if s[0] >= at:
                kept.append(s)
                at = s[1]
        out.append(kept)
    return out


def _put(lines: list[str], masks: list[dict[str, Any]], i: int, spans: list[tuple[int, int, str, str]],
         ident: Any) -> int:
    line = lines[i]
    guarded = _masks_in(line, ident)
    spans = [s for s in spans if not any(s[0] < e and a < s[1] and not (s[0] <= a and e <= s[1]) for a, e in guarded)]
    if not spans:
        return 0
    mine = [m for m in masks if m["line"] == i]
    for s, e, *_ in spans:
        for m in [m for m in mine if int(m["start"]) < e and s < int(m["end"])]:
            masks.remove(m)
            mine.remove(m)
    out, at, made = [], 0, []
    shift = 0
    for s, e, tok, kind in spans:
        out.append(line[at:s])
        start = s + shift
        out.append(tok)
        made.append({"line": i, "start": start, "end": start + len(tok), "kind": _KIND[kind], "rule": RULE})
        shift += len(tok) - (e - s)
        at = e
    out.append(line[at:])
    for m in mine:
        old = int(m["start"])
        moved = sum(len(tok) - (e - s) for s, e, tok, _ in spans if e <= old)
        m["start"], m["end"] = old + moved, int(m["end"]) + moved
    lines[i] = "".join(out)
    masks.extend(made)
    masks.sort(key=lambda m: (m["line"], m["start"]))
    return len(made)


def swap_pages(pages: list[dict[str, Any]], ident: Any) -> int:
    if ident is None:
        return 0
    for pg in pages:
        pg["masks"] = [m for m in pg["masks"] if not ((t := _MARK.fullmatch(pg["lines"][m["line"]][m["start"]:m["end"]]))
                                                      and not is_mask(t.group(1), ident))]
    seen: set[str] = set()
    for pg in pages:
        for spans in _spans(ident, pg["lines"], frozenset()):
            seen |= {tok for _, _, tok, kind in spans if kind == "OWNER"}
    made = 0
    for pg in pages:
        for i, spans in enumerate(_spans(ident, pg["lines"], frozenset(seen))):
            if spans:
                made += _put(pg["lines"], pg["masks"], i, spans, ident)
    return made


def doubts(lines: list[str], ident: Any) -> dict[int, list[str]]:
    got: dict[int, list[str]] = {}
    readable = [("" if _skip(x) else _readable(x, ident)) for x in lines]
    for i, text in enumerate(readable):
        why = ident.record_doubts(text) if text.strip() else []
        if why:
            got[i] = why
    for i in range(len(lines) - 1):
        if i in got or i + 1 in got or not readable[i].strip() or not readable[i + 1].strip():
            continue
        why = ident.record_doubts(readable[i] + " " + readable[i + 1])
        if why:
            got[i] = got[i + 1] = why
    for i in range(len(lines) - 1):
        if i not in got and _BOX.search(readable[i]) and "city_line" in got.get(i + 1, []):
            got[i] = ["po_box"]
    return got


def _words(why: list[str]) -> str:
    return ", ".join(dict.fromkeys(_WHY.get(w, "a name") for w in why))


def reason(why: list[str]) -> str:
    return f"May still show the client: {_words(why)}. Mask it, or tick this page's text as checked."


def _mask_for(why: str) -> str:
    return _MASK_FOR.get(why, "NAME")


def _whole(line: str, spans: list[tuple[int, int, str]], ident: Any) -> list[tuple[int, int, list[str]]]:
    masks = _masks_in(line, ident)
    cut: list[tuple[int, int, str]] = []
    for s, e, why in spans:
        at = s
        for a, b in [*masks, (len(line), len(line))]:
            x, y = max(at, s), min(a, e)
            while x < y and not line[x].isalnum():
                x += 1
            while y > x and not line[y - 1].isalnum():
                y -= 1
            if x < y:
                while x > 0 and line[x - 1].isalnum():
                    x -= 1
                while y < len(line) and line[y].isalnum():
                    y += 1
                cut.append((x, y, why))
            at = max(at, b)
    out: list[tuple[int, int, list[str]]] = []
    for s, e, why in sorted(cut):
        if out and (s <= out[-1][1] or (_mask_for(why) == _mask_for(out[-1][2][0])
                                        and re.fullmatch(r"[\s\-'.&]{1,3}", line[out[-1][1]:s]))):
            out[-1] = (out[-1][0], max(out[-1][1], e), [*out[-1][2], why])
        else:
            out.append((s, e, [why]))
    return out


def places(lines: list[str], ident: Any) -> dict[int, tuple[list[str], list[tuple[int, int, list[str]]]]]:
    left = doubts(lines, ident)
    readable = {i: _readable(lines[i], ident) for i in left}
    spans = {i: ident.doubt_spans(readable[i]) for i in left}
    alone = {i for i in left if spans[i]}
    for i in sorted(left):
        if i + 1 in left and i not in alone and i + 1 not in alone:
            cut = len(lines[i])
            for s, e, why in ident.doubt_spans(readable[i] + " " + readable[i + 1]):
                if s < cut < e - 1:
                    spans[i].append((s, cut, why))
                    spans[i + 1].append((0, e - cut - 1, why))
    for i, why in left.items():
        if why == ["po_box"] and not spans[i]:
            spans[i] = [(m.start(), m.end(), "po_box") for m in _BOX_NUMBER.finditer(readable[i])]
    return {i: (why, _whole(lines[i], spans[i], ident)) for i, why in left.items()}


def flag_checks(pages: list[dict[str, Any]], ident: Any) -> int:
    if ident is None:
        return 0
    held = 0
    for pg in pages:
        if pg.get("flagged"):
            continue
        have = {h["line"] for h in pg.get("held", [])}
        for i, why in sorted(doubts(pg["lines"], ident).items()):
            if i not in have:
                pg.setdefault("held", []).append({"line": i, "reason": reason(why), "identity": True})
                held += 1
    return held


def names_as_code(names: list[str], ident: Any) -> tuple[dict[str, list[str]], list[str]]:
    coded: dict[str, list[str]] = {}
    rest: list[str] = []
    for n in names:
        got = ident.matches(n.strip()) if ident is not None and n.strip() else []
        if len(got) == 1 and got[0][0] == 0 and got[0][1] == len(n.strip()):
            coded.setdefault(got[0][2], []).append(n)
        else:
            rest.append(n)
    return coded, rest


def token_kind(token: str) -> str:
    tail = re.search(r"-(ADDR|PHONE|EMAIL|WEB)\]$", token)
    return _KIND[tail.group(1)] if tail else "NAME"


def _by_page(copy: list[str]) -> dict[int, list[int]]:
    pages: dict[int, list[int]] = {}
    n = 0
    for k, line in enumerate(copy):
        m = re.fullmatch(r"\[page (\d+)\]", line)
        if m:
            n = int(m.group(1))
            continue
        pages.setdefault(n, []).append(k)
    return pages


def left_by_page(text: str, ident: Any) -> dict[int, int]:
    copy = text.split("\n")
    return {n: len(d) for n, at in _by_page(copy).items() if (d := doubts([copy[k] for k in at], ident))}


def _state(run: dict[str, Any] | None) -> dict[str, Any]:
    got = (run or {}).get("identity")
    return got if isinstance(got, dict) else {"code": None, "state": NO_CODE}


def checks_left(vault: Any, sha: str, load: Callable[[Path], Any], text: str | None = None) -> list[int]:
    from doublecheck.app.vault import TEXT_CHECKED, TEXT_LEFT_OUT, _shown

    run = vault.run(sha)
    state = _state(run)
    if state.get("state") != USED:
        return []
    try:
        ident = load(record_for(vault, {"client_code": state.get("code")}))
    except ValueError:
        return []
    meta = vault.meta(sha)
    cleared = set(meta.get(TEXT_CHECKED, [])) | set(meta.get(TEXT_LEFT_OUT, []))
    shown = {int(p["n"]): _shown(p, run) for p in run["pages"]}
    left = left_by_page(vault.sent_text(sha) if text is None else text, ident)
    return sorted({shown.get(n, n) for n in left} - cleared)


def words_left(vault: Any, sha: str, load: Callable[[Path], Any]) -> list[dict[str, Any]] | None:
    from doublecheck.app.vault import TEXT_CHECKED, TEXT_LEFT_OUT, _shown

    run = vault.run(sha)
    state = _state(run)
    if state.get("state") != USED:
        return None
    try:
        ident = load(record_for(vault, {"client_code": state.get("code")}))
    except ValueError:
        return None
    meta = vault.meta(sha)
    cleared = set(meta.get(TEXT_CHECKED, [])) | set(meta.get(TEXT_LEFT_OUT, []))
    shown = {int(p["n"]): _shown(p, run) for p in run["pages"]}
    copy = vault.sent_text(sha).split("\n")
    reading: dict[int, tuple[int, int, list[int | None]]] | None = None
    out: list[dict[str, Any]] = []
    for n, at in _by_page(copy).items():
        if shown.get(n, n) in cleared:
            continue
        for i, (why, words) in sorted(places([copy[k] for k in at], ident).items()):
            if reading is None:
                reading = vault.copy_places(sha, copy)
            page, line, back = reading.get(at[i], (n, None, []))
            spots = []
            for s, e, codes in words:
                span = back[s:e]
                if span and None not in span and span[-1] - span[0] == e - s - 1:
                    spots.append({"start": span[0], "end": span[-1] + 1, "why": _words(codes),
                                  "kind": _mask_for(codes[0])})
            out.append({"page": page, "shown": shown.get(n, n), "line": line, "why": _words(why), "words": spots})
    return out


def read_unnamed(run: dict[str, Any]) -> bool:
    state = _state(run)
    return state.get("state") == NO_CODE and not state.get("code")


def send_refusal(vault: Any, sha: str, run: dict[str, Any], client_code: str, copy: str,
                 load: Callable[[Path], Any]) -> str:
    state = _state(run)
    code = str(client_code).upper()
    if state.get("state") == NO_CODE or not state.get("code"):
        return ("This file was read without a client code, so the client's name was not turned into its code and nothing "
                "was sent. Read it again now that the code is set.")
    if state["code"] != code:
        return f"This file was read for client {state['code']}, not {code}, so nothing was sent. Read it again."
    path = record_for(vault, {"client_code": code})
    if state["state"] == NO_RECORD or path is None or not path.is_file():
        return (f"Client {code} has no identity record yet, so its name can't be turned into its code and nothing was "
                "sent. Add the record, then read the file again.")
    if state["state"] == UNUSABLE:
        return f"Client {code}'s identity record can't be used ({state.get('why')}), so nothing was sent."
    if fingerprint(path) != state.get("record_sha256"):
        return "The client's record changed after this file was read, so nothing was sent. Read it again before sending."
    left = checks_left(vault, sha, load, copy)
    if left:
        many = len(left) > 1
        return (f"Page{'s' if many else ''} {', '.join(map(str, left))} may still show the client's name, so nothing was "
                f"sent. Mask those words, or tick that page's text as checked, first.")
    return ""


def record_block(vault: Any, run: dict[str, Any], copy: str, meta: dict[str, Any],
                 load: Callable[[Path], Any]) -> dict[str, Any]:
    from doublecheck.app.vault import TEXT_CHECKED, _shown

    state = _state(run)
    code = str(state.get("code") or "")
    kinds: Counter[str] = Counter()
    if code:
        for m in re.finditer(r"\[" + re.escape(code) + r"(?:-(OWNER|ADDR|PHONE|EMAIL|WEB)(?:-\d+)?)?\]", copy):
            kinds[m.group(1) or "NAME"] += 1
    pages = run.get("pages", [])
    held = sum(1 for p in pages for h in p.get("held", []) if h.get("identity"))
    held_pages = {_shown(p, run) for p in pages if any(h.get("identity") for h in p.get("held", []))}
    left = 0
    if state.get("state") == USED:
        left = sum(left_by_page(copy, load(record_for(vault, {"client_code": code}))).values())
    return {"client_code_used": code if state.get("state") == USED else None,
            "tokens_by_kind": {k: kinds[k] for k in ("NAME", "OWNER", "ADDR", "PHONE", "EMAIL", "WEB")},
            "model_names_as_code": int((run.get("counts") or {}).get("model_names_as_code", 0)),
            "lines_held_for_check": held, "pages_ticked_with_checks": len(held_pages & set(meta.get(TEXT_CHECKED, []))),
            "left_at_send": left}


__all__ = ["NO_CODE", "NO_RECORD", "RULE", "SEAM", "UNUSABLE", "USED", "add_hint", "checks_left", "doubts", "flag_checks",
           "load_for", "names_as_code", "places", "read_unnamed", "record_block", "record_for", "send_refusal", "swap_pages", "view",
           "words_left"]
