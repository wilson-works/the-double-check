from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_MARK = re.compile(r"\[([A-Z0-9][A-Z0-9_ -]{0,39})\]")
_NONE: frozenset[str] = frozenset()
_OF_NAME = ((re.compile(r"P(\d+)$"), "PERSON {}"), (re.compile(r"P?ADDR$"), "ADDRESS"),
            (re.compile(r"PHONE$"), "PHONE"), (re.compile(r"EMAIL$"), "EMAIL"), (re.compile(r"WEB$"), "WEBSITE"))
_OWNER = re.compile(r"OWNER-(\d+)$")
_OF_KIND = {"SSN": "SSN", "ITIN": "ITIN", "EIN": "EIN", "COID": "COMPANY ID", "ROUTING": "ROUTING NUMBER", "CARD": "CARD", "ACCT": "ACCOUNT",
            "LOAN": "LOAN", "NUM": "NUMBER", "ID": "NUMBER", "NAME": "NAME", "EMAIL": "EMAIL", "PHONE": "PHONE", "AMOUNT": "AMOUNT",
            "ADDR": "ADDRESS", "WEB": "WEBSITE", "ID_ADDR": "ADDRESS", "ID_PHONE": "PHONE", "ID_EMAIL": "EMAIL", "ID_WEB": "WEBSITE"}
NOT_SURE = "SCAN-HELD"
_OWN_CODE = re.compile(r"C\d{2,7}")


def said(mark: str, persons: frozenset[str] = _NONE) -> str:
    m = _MARK.fullmatch(mark)
    if not m:
        return mark
    if m.group(1) == NOT_SURE:
        return "[NOT SURE]"
    head, _, rest = m.group(1).partition("-")
    if _OWN_CODE.fullmatch(head):
        own = head in persons
        if not rest:
            return "[NAME 1]" if own else "[BUSINESS 1]"
        if got := _OWNER.fullmatch(rest):
            return f"[NAME {int(got.group(1)) + own}]"
        for shape, words in _OF_NAME:
            if got := shape.fullmatch(rest):
                return f"[{words.format(*got.groups())}]"
        return mark
    if head in _OF_KIND and "-" in m.group(1):
        return f"[{_OF_KIND[head]}{' ending ' + rest if re.fullmatch(r'[0-9]{4}', rest) else ''}]"
    return mark


def words(text: str, persons: frozenset[str] = _NONE) -> str:
    return _MARK.sub(lambda m: said(m.group(), persons), text)


def table(texts: Iterable[str], persons: frozenset[str] = _NONE) -> dict[str, str]:
    found = {m.group() for t in texts for m in _MARK.finditer(t)}
    return {mark: said(mark, persons) for mark in sorted(found) if said(mark, persons) != mark}


def as_written(line: str) -> str:
    from doublecheck.app import adapter

    spans = adapter._field_spans(line)
    if len(spans) < 2 or not adapter._LABEL.match(line[slice(*spans[-1])].strip()):
        return line
    fields = [line[a:b].strip().replace('""', '"') for a, b in spans[:-1]]
    marks = list(adapter._COLUMN_MARK.finditer(fields[0]))
    full = [f for f in fields if f]
    if marks and len(full) > len(marks):
        first = full[0]
        for mark, figure in reversed(list(zip(marks, full[1:], strict=False))):
            first = first[:mark.start()] + re.sub("@[a-z]+", lambda _, f=figure: f, mark.group()) + first[mark.end():]
        return "  ".join([first, *full[len(marks) + 1:]])
    if len(full) < 2:
        return "".join(full)
    raw = [line[a:b] for a, b in spans[:-1]]
    if '""' in line and all("," not in f for f in raw) and all(f[:1] in ("", " ") for f in raw[1:]):
        return ",".join(raw).replace('""', '"').rstrip().rstrip(",")
    return line[:adapter._field_spans(line)[-1][0]].rstrip().removesuffix('"').rstrip().removesuffix(",")


def clean(copy: str, persons: frozenset[str] = _NONE) -> str:
    return "\n".join(words(as_written(line), persons) for line in copy.split("\n"))


def moved(line: str, start: int, end: int, persons: frozenset[str] = _NONE) -> tuple[int, int] | None:
    spot = re.sub("[^,]", "\ue000", line[start:end])
    at = words(as_written(line[:start] + spot + line[end:]), persons).find(spot)
    return None if at < 0 else (at, at + len(spot))


def map_of_clean(placed: dict[str, Any], blocks: dict[int, list[str]], persons: frozenset[str] = _NONE) -> dict[str, Any]:
    values = []
    for v in placed.get("values", []):
        if at := moved(blocks[v["copy_page"]][v["line"]], v["start"], v["end"], persons):
            values.append({**v, "start": at[0], "end": at[1]})
    return {**placed, "values": values}


_SPEECH = tuple((re.compile(a), b) for a, b in (
    (r"No client code yet, .*? read again by itself\.", "Nobody is named yet, so it hides the numbers and the names it can tell are names. Say whose it is, and it is read again."),
    (r"This file was read without a client code, .*? the code is set\.", "This file was read before you said whose it is, so nothing was sent. Read it again."),
    (r"This file was read for client \S+, not \S*, so", "This file was read under another name, so"),
    (r"Client \S+(?: has no identity record yet|'s identity record can't be used).*", "The details of that name are missing, so nothing was sent. Say on Home whose the papers are."),
    (r"The client's record changed", "The details of that name changed"),
    (r"Set its client code when", "Say whose it is when"),
    (r"send (?:it|the file) to the program's engineer", "have a person read that file"),
    (r"call the program's engineer", "set the file aside for a person"),
    (r"This page was scanned under 300 dpi, .*?300 dpi\.", "This page is too small or too blurred to read safely. Scan it again at 300 dots an inch, or take the photo closer and send it at full size."),
    (r"This page was not read by two scan readers, .*?read it whole\.", "Two readers have to read a scanned page before any of its text is used, and this one was not read by both. Add a scan reader on Home, under Models, then read it again."),
    (r"Read the page from its picture; its figure .*?tell the team the page\.", "Look at the page itself for that figure."),
    (r"Call the program's engineer", "Set the file aside for a person"),
    (r"the client(?:'s name)?\b", "a name you gave")))


def speech(sentence: str) -> str:
    for shape, words_ in _SPEECH:
        sentence = shape.sub(words_, sentence)
    return sentence


def _read(first: str, second: str) -> str:
    if first and second:
        return f". One read \u201c{first}\u201d. The other read \u201c{second}\u201d"
    return f". Only one of them read \u201c{first or second}\u201d" if first or second else ""


def spoken(run: dict[str, Any] | None) -> dict[str, Any] | None:
    if not run:
        return run
    pages = [{**p, **({"hint": speech(str(p["hint"]))} if p.get("hint") else {}),
              **({"lines": [speech(str(x)) for x in p.get("lines") or []]} if p.get("flagged") else {}),
              "masks": [{**m, "kind": "NOT SURE"} if m.get("rule") == NOT_SURE else m for m in p.get("masks") or []],
              "held": [{**h, "reason": speech(str(h.get("reason") or "")) + _read(*h.get("read") or ("", ""))}
                       for h in p.get("held") or []]} for p in run.get("pages", [])]
    return {**run, "pages": pages, **({"words": {c: speech(str(w)) for c, w in run["words"].items()}} if run.get("words") else {})}


def whose(code: str) -> str:
    return f"Papers {int(code[1:])}" if _OWN_CODE.fullmatch(code) else code


_ISSUER = {"BOA": "Bank of America", "CHASE": "Chase", "WF": "Wells Fargo", "CAP": "Capital One", "AMEX": "American Express",
           "CITI": "Citi", "USB": "US Bank", "STRIPE": "Stripe", "SQUARE": "Square", "PAYPAL": "PayPal", "GUS": "Gusto", "ADP": "ADP",
           "QBO": "QuickBooks"}


def kind(picked: str = "") -> str:
    from doublecheck.app.vault_words import DOC_KINDS

    return DOC_KINDS.get(picked, "Paper").replace(",", "")


def title(statement: dict[str, Any], period: str | None, picked: str = "") -> str:
    of = (_ISSUER.get(str(statement.get("issuer"))), statement.get("account_last4")) if picked.endswith("-statement") else ()
    return " ".join(str(x) for x in (kind(picked), *of, period) if x)
