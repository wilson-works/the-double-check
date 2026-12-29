from __future__ import annotations

import csv
import io
import re
from collections import Counter
from typing import Final

from doublecheck.mask.gate import Gated, Refused, _letters, _paged
from doublecheck.mask.rules import rescan, rescan_rows
from doublecheck.reader.privacy.identity import SEAM, TOKEN, Identity, blank_tokens, token_of
from doublecheck.reader.privacy.people import PeopleBook, for_identity

_LETTER: Final = re.compile(r"[^\W\d_]")
_MONTH: Final = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_MONEY: Final = r"[-+(]?\$?\s?\d[\d,]*(?:\.\d+)?\)?"
FACT: Final = re.compile(
    r"^(?:"
    rf"{_MONTH}[\s\-/]*\d{{1,2}}(?:(?:st|nd|rd|th)?,?[\s\-/]*\d{{2,4}})?|"
    rf"\d{{1,2}}[\s\-/]*{_MONTH}(?:[\s\-/,]*\d{{2,4}})?|{_MONTH}|"
    rf"(?:(?:usd|cad|eur|gbp|mxn)\s*)?{_MONEY}\s*(?:dr|cr|db|-|usd|cad|eur|gbp|mxn)?|"
    r"debit|credit|dr|cr|db|withdrawal|deposit|check|cheque|ach|pos|atm|fee|transfer|xfer|payment|pmt|charge|sale|"
    r"purchase|refund|return|interest|dividend|in|out|inflow|outflow|"
    r"usd|cad|eur|gbp|mxn|"
    r"f\d+(?: [a-z]+\d*)* r\d+(?: hidden)?"
    r")[.,;:]?$", re.I)


def _csv_rows(data: bytes) -> tuple[list[list[str]], str]:
    text = data.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    return list(csv.reader(io.StringIO(text, newline=""))), newline


def _csv_bytes(rows: list[list[str]], newline: str) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator=newline).writerows(rows)
    return buf.getvalue().encode("utf-8")


def held_marker(line: int) -> str:
    return f"[HELD LINE {line}]"


def _is_fact(cell: str) -> bool:
    return not _LETTER.search(cell) or FACT.match(cell.strip()) is not None


_SIGN_WORDS: Final = frozenset("dr cr db usd cad eur gbp mxn".split())
_TEXT_FACT: Final = re.compile(
    r"^(?:\d{1,4}[/\-.]\d{1,2}(?:[/\-.]\d{2,4})?|(?:usd|cad|eur|gbp|mxn)?[-+(]?\$?\d[\d,]*\.\d{2}\)?"
    r"(?:cr|dr|db|-|usd|cad|eur|gbp|mxn)?|(?:19|20)\d{2}|"
    rf"{_MONTH}[\-/.]\d{{1,2}}|\d{{1,2}}[\-/.]{_MONTH})[.,;:]?$", re.I)
_MONTH_WORD: Final = re.compile(rf"^{_MONTH}[.,]?$", re.I)
_DAY: Final = re.compile(r"^\d{1,2}(?:st|nd|rd|th)?[.,]?$", re.I)
DATES_AND_AMOUNTS: Final = re.compile(
    rf"(?<![a-z0-9]){_MONTH}[\s\-/]*\d{{1,2}}(?![\d])|(?<![a-z0-9])\d{{1,2}}[\s\-/]*{_MONTH}(?![a-z])|"
    r"(?<![\d/\-.])\d{1,4}[/\-.]\d{1,2}(?:[/\-.]\d{2,4})?(?![\d/])|\d[\d,]*\.\d{2}(?!\d)", re.I)


def text_facts(line: str, doubtful: object) -> list[str]:
    words = line.split()
    keep = [bool(_TEXT_FACT.match(w) or w.lower().strip(".,;:") in _SIGN_WORDS) for w in words]
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if (_MONTH_WORD.match(a) and _DAY.match(b)) or (_DAY.match(a) and _MONTH_WORD.match(b)):
            keep[i] = keep[i + 1] = True
    if len(words) == 1 and _MONTH_WORD.match(words[0]):
        keep[0] = True
    return [w for w, k in zip(words, keep) if k and not doubtful(w)]


def facts_kept(before: str, after: str) -> bool:
    return all(m.group(0) in after for m in DATES_AND_AMOUNTS.finditer(before))


def _hold_text(line: str, n: int, doubtful: object) -> str:
    return " ".join([held_marker(n), *text_facts(line, doubtful)])


def _hold_cells(cells: list[str], n: int, doubtful: object, keep: frozenset[int] = frozenset()) -> list[str]:
    return [c if (_is_fact(c) or i in keep) and not doubtful(c) else _hold_text(c, n, doubtful)
            for i, c in enumerate(cells)]


def _cell_facts(cells: list[str], doubtful: object) -> list[list[str]]:
    return [[c] if _is_fact(c) and not doubtful(c) else text_facts(c, doubtful) for c in cells]


def _out_facts(cells: list[str]) -> list[list[str]]:
    return [c.split()[3:] if c.startswith("[HELD LINE ") else [c] for c in cells]


_TOKENS_GONE: Final = re.compile(r"\[[A-Z]+[A-Z0-9 -]*\]")

_GROUP_NOISE: Final = frozenset(
    "pos purchase purch debit credit card crd checkcard check chk ach recurring recur payment pmt pymt withdrawal "
    "withdrwl deposit dep online web www ref conf confirmation id txn trans transaction des indn ppd ccd web pending "
    "visa mc mastercard amex discover authorized auth on at dr cr db usd sq tst".split()
)
_MONTH_ONLY: Final = re.compile(rf"^{_MONTH}$", re.I)


def group_phrase(text: str, code: str | None = None) -> str:
    tokens = sorted({m.group() for m in (TOKEN if code is None else token_of(code)).finditer(text)})
    rest = re.sub(r"\[[A-Za-z]+[A-Za-z0-9 -]*\]", " ", text)
    words = [w for w in re.split(r"[^a-z0-9']+", rest.lower()) if w]
    words = [w.replace("'", "") for w in words if not re.search(r"\d", w)]
    words = [w for w in words if w and w not in _GROUP_NOISE and not _MONTH_ONLY.match(w)]
    return " ".join([*(w.upper() for w in words), *tokens])


def group_id(code: str, phrase: str, place: str) -> str:
    import hashlib

    key = f"{code}\x1f{phrase}" if phrase else f"{code}\x1f\x00{place}"
    return "G" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]


class GateIdentity:

    def __init__(self, identity: Identity, book: PeopleBook | None = None) -> None:
        self.identity = identity
        self.people = for_identity(identity)
        identity.extra = self.people.unknown_words
        self.book = book if book is not None else PeopleBook(identity.record.code)

    def merge_people(self, gated: object) -> None:
        added = getattr(gated, "people_added", None)
        if added:
            self.book.merge(added)

    def names_anything(self, path_text: str, own_folder: str = "") -> bool:
        scratch = PeopleBook(self.identity.record.code)
        for part in re.split(r"[\\/]+", path_text):
            field = re.sub(r"[_.\-]+", " ", part).strip()
            if not re.search(r"[^\W\d_]{2}", field) or re.fullmatch(r"[A-Za-z]:", part):
                continue
            swapped, n = self.identity.swap(field)
            if sum(n.values()) or self.identity.record_doubts(field) or (
                    part.casefold() != own_folder and self.people.hide_text(field, scratch, unknown=False)[1]):
                return True
        return False

    def save_people(self, outbox: object) -> None:
        from pathlib import Path

        self.book.save(Path(str(outbox)))

    def safe_name(self, name: str, n: int) -> tuple[str, list[str]]:
        swapped, _ = self.identity.swap(name)
        parts = swapped.split("/")
        for i, part in enumerate(parts):
            m = re.fullmatch(r"(.*?)(\.[A-Za-z0-9]{1,5})?", part, re.S)
            stem, ext = (m.group(1), m.group(2) or "") if m else (part, "")
            parts[i] = self.people.hide_text(stem, self.book)[0] + ext
        swapped = "/".join(parts)
        why = self.identity.doubts(swapped)
        if why or rescan(blank_tokens(swapped, self.identity.record.code)):
            return f"held name {_letters(n)}", why or ["number"]
        return swapped, []

    def _hold_lines(self, text: str, where: int, held: list[list[object]], rows: list[list[object]],
                    original: str | None = None) -> str:
        lines = text.split("\n")
        before = (original if original is not None else text).split("\n")
        for i, line in enumerate(lines):
            why = self.identity.doubts(line)
            if why:
                lines[i] = _hold_text(line, i + 1, self.identity.doubts)
                if not facts_kept(line, lines[i]):
                    raise Refused("R9", "identity")
                held.append([where, i + 1, sorted(set(why))])
                rows.append([where, i + 1, before[i] if len(before) == len(lines) else line, sorted(set(why)),
                             group_phrase(line, self.identity.record.code)])
        return "\n".join(lines)

    def apply(self, gated: Gated) -> None:
        ident = self.identity
        self.book.added = {}
        counts: Counter[str] = Counter()
        outputs: list[tuple[str, bytes]] = []
        held: list[list[object]] = []
        rows_for_person: list[list[object]] = []
        if gated.pages:
            pages = []
            for k, page in enumerate(gated.pages):
                swapped, n = ident.swap(page)
                counts.update(n)
                swapped, p = self.people.hide_lines(swapped, self.book)
                counts["PERSON"] += p
                pages.append(self._hold_lines(swapped, k + 1, held, rows_for_person, page))
            if any(ident.survivors(p) or rescan(blank_tokens(p, self.identity.record.code)) for p in pages):
                raise Refused("R9", "identity")
            gated.pages = pages
            outputs = [(suffix, _paged(pages).encode("utf-8")) for suffix, _ in gated.outputs]
        else:
            for suffix, data in gated.outputs:
                new_suffix = suffix
                if suffix.startswith("-") and suffix.endswith(".csv"):
                    title, why = self.safe_name(suffix[1:-4], len(outputs) + 1)
                    if why:
                        held.append([len(outputs) + 1, 0, sorted(set(why))])
                        rows_for_person.append([len(outputs) + 1, 0, suffix[1:-4], sorted(set(why)),
                                                group_phrase(suffix[1:-4], self.identity.record.code)])
                    new_suffix = f"-{title}.csv"
                if suffix.endswith(".csv"):
                    rows, newline = _csv_rows(data)
                    out_rows = []
                    swapped_rows = []
                    date_cols = frozenset(i for i, h in enumerate(rows[0] if rows else []) if "date" in h.lower()
                                          or h.strip().lower() in ("posted", "when", "day"))
                    addr = re.compile(rf"\[{re.escape(ident.record.code)}-ADDR\]")
                    for row in rows:
                        swapped, n = ident.swap(SEAM.join(row))
                        counts.update(n)
                        cells = swapped.split(SEAM)
                        if len(cells) != len(row):
                            raise Refused("R9", "identity")
                        prev = swapped_rows[-1] if swapped_rows else []
                        for i, c in enumerate(cells):
                            after_street = (i < len(prev) and addr.search(prev[i])) or (i > 0 and addr.search(cells[i - 1]))
                            town = ident.town_line(c) if after_street else None
                            if town:
                                cells[i] = town
                                counts["ADDR"] += 1
                        swapped_rows.append(cells)
                        out_rows.append(cells)
                    before_people = [list(r) for r in swapped_rows]
                    counts["PERSON"] += self.people.hide_rows(swapped_rows, self.book)
                    joined_why: dict[int, list[str]] = {}
                    for k in range(len(swapped_rows) - 1):
                        if not any(re.search(r"\d", c) for c in rows[k]) and any(re.search(r"\d", c) for c in rows[k + 1]):
                            continue
                        for a_, b_ in zip(before_people[k], before_people[k + 1]):
                            wa = re.findall(r"[^\W\d_]+", ident.unknown_text(_TOKENS_GONE.sub(" ", a_)))
                            wb = re.findall(r"[^\W\d_]+", ident.unknown_text(_TOKENS_GONE.sub(" ", b_)))
                            if not (wa and wb):
                                continue
                            alone = (Counter(ident.record_doubts(wa[-1])) + Counter(ident.record_doubts(wb[0]))
                                     + Counter(ident.record_doubts(wa[-1][-1:] + wb[0]))
                                     + Counter(ident.record_doubts(wa[-1] + wb[0][:1])))
                            why2 = list((Counter(w for w in ident.record_doubts(wa[-1] + wb[0]) if w != "one_letter_off")
                                         - alone).elements())
                            if why2:
                                joined_why.setdefault(k, []).extend(why2)
                                joined_why.setdefault(k + 1, []).extend(why2)
                    for k, cells in enumerate(swapped_rows):
                        why = ident.doubts(" ".join(cells)) + joined_why.get(k, [])
                        if why:
                            kept = _hold_cells(cells, k + 1, ident.doubts, date_cols)
                            if not all(facts_kept(a_, b_) for a_, b_ in zip(cells, kept)):
                                raise Refused("R9", "identity")
                            out_rows[k] = kept
                            held.append([len(outputs) + 1, k + 1, sorted(set(why))])
                            free = " ".join(c for i, c in enumerate(cells) if i not in date_cols and not _is_fact(c))
                            rows_for_person.append([len(outputs) + 1, k + 1, ",".join(rows[k]), sorted(set(why)),
                                                    group_phrase(free, self.identity.record.code)])
                    if any(ident.survivors(c) for row in out_rows for c in row):
                        raise Refused("R9", "identity")
                    if rescan_rows([[blank_tokens(c, self.identity.record.code) for c in row] for row in out_rows]):
                        raise Refused("R9", "identity")
                    new = _csv_bytes(out_rows, newline)
                else:
                    raw_text = data.decode("utf-8")
                    text, n = ident.swap(raw_text)
                    counts.update(n)
                    text, p = self.people.hide_lines(text, self.book)
                    counts["PERSON"] += p
                    text = self._hold_lines(text, len(outputs) + 1, held, rows_for_person, raw_text)
                    if ident.survivors(text) or rescan(blank_tokens(text, self.identity.record.code)):
                        raise Refused("R9", "identity")
                    new = text.encode("utf-8")
                outputs.append((new_suffix, new))
        joined = "\n".join(data.decode("utf-8").replace(",", " ") for _, data in outputs)
        if ident.survivors(joined):
            raise Refused("R9", "identity")
        gated.outputs = outputs
        if held:
            counts["HELD_LINE"] = sum(1 for h in held if h[1])
        gated.counts.update({f"ID_{k}": v for k, v in counts.items() if v or k != "PERSON"})
        gated.people_added = dict(self.book.added)
        gated.held = held
        gated.held_rows = rows_for_person

    def write_held(self, outbox: object, files: list[tuple[str, list[str], list[list[object]]]]) -> None:
        from pathlib import Path

        code = self.identity.record.code
        rows = []
        for src, name_why, held_rows in files:
            if name_why:
                rows.append([code, src, "the file's name", src, " ".join(name_why), "",
                             group_id(code, group_phrase(Path(src).stem, self.identity.record.code), f"{src}|name")])
            for out, line, original, why, *rest in held_rows:
                place = f"output {out}, " + ("the sheet's name" if line == 0 else f"line {line}")
                phrase = str(rest[0]) if rest else ""
                rows.append([code, src, place, original, " ".join(why), "",
                             group_id(code, phrase, f"{src}|{place}")])
        if rows:
            path = held_path(Path(str(outbox)))
            path.write_bytes(_csv_bytes([list(HELD_COLUMNS_WITH_GROUP), *rows], "\r\n"))


HELD_COLUMNS: Final = ("client_code", "source_file", "place", "original_line", "why_held", "answer")
GROUP_COLUMN: Final = "group_id"
HELD_COLUMNS_WITH_GROUP: Final = (*HELD_COLUMNS, GROUP_COLUMN)


def held_path(outbox: object) -> object:
    from pathlib import Path

    outbox = Path(str(outbox))
    return outbox.parent / f"{outbox.name}.held.csv"


def waiting(folder: object) -> dict[str, int]:
    from pathlib import Path

    got: dict[str, int] = {}
    root = Path(str(folder))
    for path in sorted([*root.glob("*.held.csv"), *root.glob("*/*.held.csv")]):
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if not (row.get("answer") or "").strip():
                    got[row["client_code"]] = got.get(row["client_code"], 0) + 1
    return dict(sorted(got.items()))


def from_record(path: str) -> GateIdentity:
    from pathlib import Path

    from doublecheck.reader.privacy.identity import load

    ident = load(Path(path))
    try:
        book = PeopleBook.for_record(ident.record.code, Path(path))
    except (OSError, ValueError, KeyError, TypeError):
        from doublecheck.reader.privacy.identity import RecordError

        raise RecordError("the client's people list can't be read") from None
    return GateIdentity(ident, book)


__all__ = ["FACT", "GROUP_COLUMN", "HELD_COLUMNS", "HELD_COLUMNS_WITH_GROUP", "GateIdentity", "from_record",
           "group_id", "group_phrase", "held_marker", "held_path", "waiting"]
