from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from doublecheck.app.vault_words import DOC_KINDS

KINDS = ("SSN", "ITIN", "EIN", "ACCOUNT", "CARD", "ROUTING", "NAME", "ADDRESS", "PHONE", "EMAIL", "WEB", "AMOUNT")
MISSES = ("missed", "wrong_mask", "wrong_amount", "unreadable_page")
SEPARATORS = ("dash", "dot", "space", "slash", "comma", "none", "other")
LABELS = ("ssn-word", "ein-word", "account-word", "card-word", "name-word", "none")
PAGE_KINDS = ("csv", "xlsx", "xls", "txt", "pdf", "pdf_low_res", "docx", "other")
NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
                "more")
VOCABULARY = frozenset((*KINDS, *MISSES, *SEPARATORS, *LABELS, *PAGE_KINDS, *NUMBER_WORDS))
KEYS = frozenset({"version", "shapes", "totals", "miss", "kind", "groups", "separators", "label", "page_kind", "count",
                  "documents", "edits"})
COUNT_KEYS = frozenset({"version", "count", "documents", "edits"})
_LABEL_WORDS = (("ssn-word", r"\bssn\b|\bsocial\s+security\b(?!\s+(?:tax|wage|withh|benefit|admin))"), ("ein-word", r"\b(?:ein|tin|employer\s+id)\b"),
                ("account-word", r"\b(?:acct|account)\b"), ("card-word", r"\b(?:card|visa|mastercard)\b"),
                ("name-word", r"\b(?:name|owner|payee|employee)\b"))
_SEP = {"-": "dash", ".": "dot", " ": "space", "/": "slash", ",": "comma"}


class ExportRefused(ValueError):
    ...


def digit_shape(text: str) -> tuple[list[str], list[str]]:
    groups = [m.group() for m in re.finditer(r"\d+", text)]
    sizes = [NUMBER_WORDS[len(g)] if len(g) <= 20 else "more" for g in groups]
    seps = []
    for a, b in zip(re.finditer(r"\d+", text), list(re.finditer(r"\d+", text))[1:]):
        between = text[a.end():b.start()]
        seps.append("none" if not between else _SEP.get(between, "other") if len(between) == 1 else "other")
    return sizes, seps


def label_near(line: str) -> str:
    for word, pattern in _LABEL_WORDS:
        if re.search(pattern, line, re.I):
            return word
    return "none"


def shape(miss: str, kind: str, span_text: str, line: str, page_kind: str) -> dict[str, Any]:
    sizes, seps = digit_shape(span_text)
    return {"miss": miss, "kind": kind, "groups": sizes, "separators": seps, "label": label_near(line),
            "page_kind": page_kind if page_kind in PAGE_KINDS else "other"}


def report(shapes: list[dict[str, Any]], documents: int) -> dict[str, Any]:
    tally = Counter(json.dumps(s, sort_keys=True) for s in shapes)
    rows = [{**json.loads(k), "count": n} for k, n in sorted(tally.items())]
    return {"version": 1, "shapes": rows, "totals": {"documents": documents, "edits": len(shapes)}}


def check(body: Any) -> None:
    def walk(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k not in KEYS:
                    raise ExportRefused("The report holds a field that is not on the fixed list.")
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, bool) or node is None:
            raise ExportRefused("The report holds a value that is not a word or a count.")
        elif isinstance(node, int):
            if key not in COUNT_KEYS or not 0 <= node <= 10_000_000:
                raise ExportRefused("The report holds a number that is not a count.")
        elif isinstance(node, str):
            if node not in VOCABULARY or re.search(r"\d", node):
                raise ExportRefused("The report holds a word that is not on the fixed list.")
        else:
            raise ExportRefused("The report holds a value that is not a word or a count.")
    walk(body)


SCORE_NOT_BUILT = "Not built yet: the score comes once marks are trained in"
SCORE_KINDS = (*PAGE_KINDS, "all")
SCORE_STATES = ("not_built", "none", "one", "ready")
SCORE_VERDICTS = ("better", "worse", "no change", "refused")
SCORE_WORDS = ("yes", "no", "different_documents", "id_misses", "name_misses", "wrong_masks", "amounts_wrong", "unreadable",
               "id_misses_not_zero", "better", "worse")
SCORE_COUNTS = ("files", "id_planted", "id_misses", "name_planted", "name_misses", "mask_planted", "wrong_masks",
                "amounts_planted", "amounts_right", "unreadable", "wrong_mask_rate")
SCORE_KEYS = frozenset({"state", "set_id", "before", "after", "verdict", "allowed", "why", "changes", "what", "kind",
                        "was", "now", "direction", *SCORE_KINDS, *SCORE_COUNTS})
SCORE_VOCABULARY = frozenset((*SCORE_STATES, *SCORE_VERDICTS, *SCORE_WORDS, *SCORE_KINDS, SCORE_NOT_BUILT))
SCORE_NUMBERS = frozenset({*SCORE_COUNTS, "was", "now"})
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def check_score(body: Any) -> None:
    def walk(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k not in SCORE_KEYS:
                    raise ExportRefused("The score holds a field that is not on the fixed list.")
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, bool) or node is None or isinstance(node, float):
            raise ExportRefused("The score holds a value that is not a word or a count.")
        elif isinstance(node, int):
            if key not in SCORE_NUMBERS or not 0 <= node <= 10_000_000:
                raise ExportRefused("The score holds a number that is not a count.")
        elif isinstance(node, str):
            if key == "set_id":
                if node and not _HEX64.match(node):
                    raise ExportRefused("The score holds a set id that is not a fingerprint.")
            elif node not in SCORE_VOCABULARY or re.search(r"\d", node):
                raise ExportRefused("The score holds a word that is not on the fixed list.")
        else:
            raise ExportRefused("The score holds a value that is not a word or a count.")
    walk(body)


TEAM_KEYS = ("date", "document_kind", "page", "finding_kind", "drop_counts", "box", "note")
TEAM_KINDS = {"missed": "missed something", "wrong_mask": "masked the wrong thing",
              "page_doubled_or_missing": "page doubled or missing", "sent_without_need": "page sent to a person without need",
              "other": "other"}
COUNT_WORDS = {"typed_pages": "typed pages", "empty_pages": "blank pages", "pages_drawn_for_the_scan_reader": "pages drawn to read",
               "picture_pages_queued": "picture pages", "pictures_on_typed_pages_queued": "pictures on typed pages",
               "lines": "lines", "pages_held_as_several_pictures": "pages in strips",
               "pages_drawn_by_the_catch_all": "pages drawn by the catch-all",
               "low_res_pages_redrawn": "low-resolution pages redrawn",
               "numbers_broken_over_a_line_flagged": "numbers broken over a line", "scan_pages": "scan pages",
               "scan_pages_read": "scan pages read", "scan_pages_to_person": "scan pages left to a person",
               "model_pages_checked": "pages the model checked for names",
               "model_pages_unread": "pages where the model's answer on names could not be read", "model_names_masked": "names the model masked"}
PICKED_KINDS = frozenset(DOC_KINDS.values()) | {"1099", "not given"}
_DIGITS = re.compile(r"\d(?:[\d,.\-/ ]*\d)?")
_CAPITAL = re.compile(r"(?<![\w'\[])[A-Z][A-Za-z'\-]+")


def counts_line(counts: Any, flagged: int = 0) -> str:
    parts = [f"{COUNT_WORDS[k]} {v}" for k, v in (counts or {}).items()
             if k in COUNT_WORDS and isinstance(v, int) and not isinstance(v, bool)]
    head = f"Read, {flagged} {'page' if flagged == 1 else 'pages'} flagged: mark by hand" if flagged else "Read"
    return head + (f" ({', '.join(parts)})" if parts else "")


def mask_words(text: str, reader: Any = None) -> str:
    text = " ".join(str(text).split())[:NOTE_LIMIT]
    if reader is not None:
        text = str(reader(text))
    text = _DIGITS.sub(lambda m: m.group() if sum(c.isdigit() for c in m.group()) < 2 else "[NUMBER]", text)
    return _CAPITAL.sub(lambda m: m.group() if m.group() in _OWN_WORDS else "[NAME]", text)


NOTE_LIMIT = 2000
_OWN_WORDS = frozenset((
    "Double Check SSN EIN ITIN TIN PDF Page Pages The This That These Those It Its There Here They He She We You Your My "
    "Name Names Account Amount Amounts Address Box Boxes Mask Masked Masks Missed Should Not No Yes And But Or On In At "
    "Of For From To With All Every Each Some None Top Bottom Left Right Line Lines Total Date Year Statement Bank Card "
    "Credit Payroll Receipt Form Copy Wrong Missing Needs Need Needed Should Could Would Was Were Is Are Has Have Had "
    "Do Does Did Also Only Same Other First Second Third Last Next Before After Number Numbers Code Holder Payer "
    "Recipient Employer Employee Header Footer Table Column Row").split())


def team_findings(items: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [{k: item.get(k) for k in TEAM_KEYS} for item in items]
    body = {"version": 1, "findings": rows}
    check_team(body)
    return body


def check_team(body: Any) -> None:
    if set(body) != {"version", "findings"} or body["version"] != 1 or not isinstance(body["findings"], list):
        raise ExportRefused("The notes file is not in its fixed shape.")
    for row in body["findings"]:
        if set(row) != set(TEAM_KEYS) or row["finding_kind"] not in TEAM_KINDS.values():
            raise ExportRefused("A note holds a field that is not on the fixed list.")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row["date"])):
            raise ExportRefused("A note's date is not a date.")
        if row["page"] is not None and not (isinstance(row["page"], int) and not isinstance(row["page"], bool)):
            raise ExportRefused("A note's page is not a page number.")
        box = row["box"]
        if box is not None and not (isinstance(box, list) and len(box) == 4 and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in box)):
            raise ExportRefused("A note's box is not four fractions.")
        for key in ("document_kind", "note", "drop_counts"):
            if not isinstance(row[key], str) or len(row[key]) > NOTE_LIMIT:
                raise ExportRefused("A note holds a value that is not words.")
        if re.search(r"\d\d", row["note"]) or (row["document_kind"] not in PICKED_KINDS and re.search(r"\d\d", row["document_kind"])):
            raise ExportRefused("A note still holds a figure.")


def write_team(folder: Path, body: dict[str, Any], stamp: str) -> Path:
    check_team(body)
    folder = Path(folder)
    folder.mkdir(exist_ok=True)
    target = folder / f"{stamp}-double-check-findings.json"
    n = 1
    while target.exists():
        n += 1
        target = folder / f"{stamp}-{n}-double-check-findings.json"
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".notes.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(body, indent=1) + "\n")
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return target


def write(folder: Path, body: dict[str, Any]) -> Path:
    check(body)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    taken = [int(m.group(1)) for p in folder.iterdir() if (m := re.fullmatch(r"miss-shapes-(\d{4})\.json", p.name))]
    target = folder / f"miss-shapes-{max(taken, default=0) + 1:04d}.json"
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".miss.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(body, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return target
