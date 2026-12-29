from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.reader.privacy.identity import _MAILBOX_WORDS, CODE_SHAPE, fold
from doublecheck.reader.privacy.name_lists import lists
from doublecheck.reader.privacy.letters import _OTHER, _SCRIPT_RUN, latin_view, name_view
from doublecheck.reader.privacy.phrases import (
    _is_initial, _name_word, _plural_surname, _script_runs, name_phrases, slash_pairs,
)
from doublecheck.reader.privacy.unknown import (
    _known_word, form_phrase_spans, is_unknown, merchant_lists, proper_only, unknown_runs,
)
from doublecheck.reader.privacy.words import (
    _ACCOUNT, _ANY_TOKEN, _FIRST_NOT, _GROUP_WORDS, _KEY_NOISE, _NOT_NAME, _SHOP_WORDS, _STATE_WORDS, _STOP, _SUFFIX,
    _TITLE, _TITLES, BANK_SHORT, BUSINESS, COMMON, FORM_PHRASE, FORM_WORDS, PARTICLES, ROLE_NAME,
)

TOKEN_RE: Final = re.compile(r"\[" + CODE_SHAPE + r"-P(?:\d+|ADDR)\]")


_INTRO: Final = re.compile(
    r"(?<![a-z0-9])(?:"
    r"zelle(?:\s+(?:payment|pmt|instant|transfer))?(?:\s+(?:to|from))?|"
    r"venmo(?:\s+(?:payment|pmt|cashout|cash\s+out))?(?:\s+(?:to|from))?|"
    r"cash\s?app(?:\s+(?:payment|pmt))?(?:\s+(?:to|from))?|apple\s+cash(?:\s+(?:to|from))?|"
    r"(?:(?:online|mobile|wire|ach|internal|external|bank)\s+)?(?:transfer|xfer|trnsfr|trf)(?:\s+(?:to|from))|"
    r"payroll(?:\s+(?:for|to|dd|direct\s+dep(?:osit)?))?|direct\s+dep(?:osit)?(?:\s+(?:from|for|to))?|"
    r"(?:check|chk|cheque)\s*(?:no\.?\s*)?#?\s*\d+(?:\s+(?:paid\s+to|to|payee))?|"
    r"paid\s+to|pay\s+to(?:\s+the\s+order\s+of)?|payee|dear|attn|attention|"
    r"(?:employee|spouse|dependent|recipient|shareholder|member|partner|contractor|name|beneficiary)\s*:|"
    r"(?:lunch|dinner|breakfast|coffee|meeting|call|met|meet)\s+with|reimb(?:ursement|ursed)?(?:\s+(?:to|for))?|"
    r"wire(?:\s+(?:transfer|trf|out|in))?\s+(?:to|from)|split\s+w(?:ith|/)?|refund\s+(?:to|for)|"
    r"ach(?:\s+(?:credit|debit|pmt|payment))?(?:\s+(?:to|from))?|p2p(?:\s+(?:payment|pmt))?(?:\s+(?:to|from))?|"
    r"paypal(?:\s+(?:inst\s+xfer|transfer|payment|pmt))?(?:\s+(?:to|from))?\s*\*?|"
    r"(?:payment|pmt|pymt)\s+(?:to|from)|sent\s+to|received\s+from|cashed\s+by|endorsed\s+by"
    r")(?![a-z0-9])[\s:#*\-/]*", re.I)
_EMAIL: Final = re.compile(r"(?<![\w.+-])[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}(?![\w-])", re.I)
_WORD: Final = re.compile(r"[A-Za-z][A-Za-z'\-]*\.?|&")


HEAD_ALWAYS: Final = frozenset({
        "employee", "employee name", "employees", "emp name", "worker", "worker name", "spouse", "spouse name",
        "dependent", "dependents", "dependent name", "shareholder", "shareholder name", "shareholders", "member",
        "member name", "members", "partner name", "recipient", "recipient name", "recipient's name", "recipients",
        "contractor", "contractor name", "beneficiary", "beneficiary name", "officer", "officer name", "owner",
        "owner name", "owners", "full name", "taxpayer", "taxpayer name", "child", "child name", "employee full name",
        "payee (employee)", "partner"})
HEAD_FIRST: Final = frozenset({"first", "first name", "given name", "fname", "employee first name"})
HEAD_LAST: Final = frozenset({"last", "last name", "surname", "family name", "lname", "employee last name"})
HEAD_MIDDLE: Final = frozenset({"middle", "middle name", "mi", "m.i.", "middle initial"})
HEAD_SHAPED: Final = frozenset({"name", "payee", "payee name", "vendor", "vendor name", "contact", "contact name",
                                "customer", "customer name", "legal name", "recipient tin name"})
HEAD_PARTY: Final = frozenset({"name", "payee", "payee name", "vendor", "vendor name", "customer", "customer name",
                               "paid to", "pay to", "received from", "from", "to", "sender", "client",
                               "client name", "contact", "contact name", "source name", "counterparty"})
HEAD_ADDR: Final = frozenset({"address", "street", "street address", "address 1", "address1", "address line 1",
                              "address 2", "address2", "address line 2", "home address", "mailing address"})
_SHAPE: Final = re.compile(
    r"(?<![a-z0-9])(?:payroll|pay\s*stub|paystub|pay\s+period|gross\s+pay|net\s+pay|gross\s+wages|wages|salary|"
    r"w-?2|1099(?:-?(?:nec|misc|k|int|div))?|k-?1|distributive|ownership|withholding|fica|medicare|"
    r"social\s+security|hours|pay\s+rate|employee|employees|roster|dependents?|beneficiar(?:y|ies)|shareholders?)"
    r"(?![a-z0-9])", re.I)
_STOP_CELL: Final = frozenset({"total", "totals", "grand total", "subtotal", "sub total", "n/a", "na", "none", "tbd",
                               "-", "--", "all", "all employees", "company total", "report total"})


def _norm_head(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", fold(h))).strip()


def name_key(text: str) -> str:
    t = fold(latin_view(text)).replace("'", "").replace("*", " ")
    words = [w.strip(".") for w in re.findall(r"[a-z][a-z\-]*\.?", t)]
    words = [w for w in words if w and not _TITLE.match(w) and w not in _SUFFIX and w not in _KEY_NOISE]
    joined: list[str] = []
    k = 0
    while k < len(words):
        w = words[k]
        if w in PARTICLES and k + 1 < len(words):
            parts = [w]
            while k + 1 < len(words) and words[k + 1] in PARTICLES and k + 2 < len(words):
                k += 1
                parts.append(words[k])
            k += 1
            parts.append(words[k])
            joined.append("_".join(parts))
        else:
            joined.append(w)
        k += 1
    full = [w for w in joined if len(w) > 1]
    if len(full) >= 2:
        joined = full
    return " ".join(sorted(joined))


@dataclass
class PeopleBook:

    code: str
    path: Path | None = None
    keys: dict[str, int] = field(default_factory=dict)
    added: dict[str, int] = field(default_factory=dict)

    @staticmethod
    def for_record(code: str, record_path: Path | None) -> PeopleBook:
        if record_path is None:
            return PeopleBook(code)
        path = Path(record_path).with_name(Path(record_path).stem + ".people.json")
        book = PeopleBook(code, path)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("code") != code:
                raise ValueError("the people list is another client's")
            book.keys = {str(p["key"]): int(p["n"]) for p in data.get("people", [])}
        return book

    def number(self, key: str) -> int:
        if key in self.keys:
            return self.keys[key]
        parts = key.split()
        inits = [w for w in parts if len(w) == 1]
        rest = [w for w in parts if len(w) > 1]
        if len(inits) == 1 and rest:
            same = {n for k, n in self.keys.items()
                    if all(r in k.split() for r in rest) and any(x[0] == inits[0] for x in k.split() if x not in rest)}
            if len(same) == 1:
                n = same.pop()
                self.keys[key] = self.added[key] = n
                return n
        if not inits and len(rest) >= 2:
            seen = {n for k, n in self.keys.items() if len(k.split()) >= 2
                    and sum(1 for x in k.split() if len(x) == 1) == 1
                    and all(x in rest for x in k.split() if len(x) > 1)
                    and any(r[0] == next(x for x in k.split() if len(x) == 1) for r in rest
                            if r not in k.split())}
            fulls = {n for k, n in self.keys.items() if all(len(x) > 1 for x in k.split())}
            seen -= fulls
            if len(seen) == 1:
                n = seen.pop()
                self.keys[key] = self.added[key] = n
                return n
        n = max(self.keys.values(), default=0) + 1
        self.keys[key] = self.added[key] = n
        return n

    def token(self, text: str) -> str:
        key = name_key(text) or "?" + fold(text).strip()
        return f"[{self.code}-P{self.number(key)}]"

    def merge(self, added: dict[str, int]) -> None:
        for key, n in added.items():
            if key in self.keys:
                if self.keys[key] != n:
                    raise ValueError("the people list was changed by two copies at once")
                continue
            self.keys[key] = n

    def save(self, outbox: Path | None = None) -> None:
        if self.path is None:
            return
        if outbox is not None:
            ob = Path(outbox).resolve()
            if ob == self.path.parent.resolve() or ob in self.path.resolve().parents:
                raise ValueError("the people list would be inside the outbox")
        lock = self.path.with_name(self.path.name + ".lock")
        for _ in range(200):
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                if time.time() - lock.stat().st_mtime > 600:
                    lock.unlink(missing_ok=True)
                    continue
                time.sleep(0.05)
        else:
            raise ValueError("the people list is in use")
        try:
            on_disk = PeopleBook.for_record(self.code, self.path.with_name(self.path.name[: -len(".people.json")] + ".json"))
            on_disk.merge({k: n for k, n in self.keys.items() if k not in on_disk.keys})
            people = [{"n": n, "key": k} for k, n in sorted(on_disk.keys.items(), key=lambda kv: (kv[1], kv[0]))]
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"code": self.code, "people": people}, indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            os.close(fd)
            lock.unlink(missing_ok=True)


def _letters_words(s: str) -> list[str]:
    return re.findall(r"[a-z]+", fold(latin_view(s)))


def name_shaped(cell: str) -> bool:
    if re.search(r"\d|@|&|\w\.\w{2}", cell) or _ANY_TOKEN.search(cell):
        return False
    cell = latin_view(cell)
    words = re.findall(r"[a-z][a-z'\-]*\.?", fold(cell))
    if not 2 <= len(words) <= 4:
        return False
    plain = [w.strip(".'").removesuffix("'s") for w in words]
    singles = [w for w in plain if len(w) == 1]
    if merchant_lists()[1].search(fold(cell)):
        return False
    if not re.search(r"[a-z]", FORM_PHRASE.sub(" ", fold(cell))):
        return False
    if any(w in _NOT_NAME or w in BANK_SHORT or w in _GROUP_WORDS for w in plain):
        return False
    if all(w in merchant_lists()[0] or w in BANK_SHORT for w in plain if len(w) > 1):
        return False
    return (not any(w in COMMON or w in _SHOP_WORDS for w in plain if len(w) > 1) and len(singles) <= 1
            and not re.search(r"'s\b", fold(cell)))


def people_shaped(texts: list[str]) -> bool:
    return any(_SHAPE.search(t) for t in texts)


@dataclass
class People:

    client_emails: frozenset[str] = frozenset()
    client_domains: frozenset[str] = frozenset()
    known: re.Pattern[str] | None = None
    veto: object = None
    hidden: re.Pattern[str] | None = None
    own: frozenset[str] = frozenset()


    def hide_text(self, text: str, book: PeopleBook, shaped_lines: bool = False,
                  unknown: bool = True) -> tuple[str, int]:
        spans = self.people_at(text, shaped_lines, unknown)
        if not spans:
            return text, 0
        out, at = [], 0
        for a, b, what in spans:
            out.append(text[at:a])
            out.append(book.token(what) if not what.startswith(("email:", "handle:", "script:")) else
                       f"[{book.code}-P{book.number(what)}]")
            at = b
        out.append(text[at:])
        return "".join(out), len(spans)

    def people_at(self, text: str, shaped_lines: bool = False, unknown: bool = True) -> list[tuple[int, int, str]]:
        view = latin_view(text)
        if not re.search(r"[A-Za-z]", view) and _OTHER not in view:
            return []
        folded = fold(view)
        spans: list[tuple[int, int, str]] = []
        protected = [(m.start(), m.end()) for m in _ANY_TOKEN.finditer(text)]
        if self.known is not None:
            protected += [(m.start(), m.end()) for m in self.known.finditer(folded)]
        protected += [(m.start(), m.end()) for m in merchant_lists()[1].finditer(folded)]
        protected += form_phrase_spans(view)

        def free(a: int, b: int) -> bool:
            return (not any(a < y and x < b for x, y in protected) and not any(a < y and x < b for x, y, _ in spans)
                    and not (self.veto is not None and self.veto(text[a:b])))

        if self.hidden is not None:
            for m in self.hidden.finditer(folded):
                if not any(m.start() < y and x < m.end() for x, y in protected):
                    spans.append((m.start(), m.end(), text[m.start():m.end()]))
        for m in HANDLE.finditer(view):
            if not any(m.start() < y and x < m.end() for x, y in protected if _ANY_TOKEN.fullmatch(text[x:y])):
                spans.append((m.start(), m.end(), "handle:" + m.group().lower()))
        for m in _EMAIL.finditer(view):
            addr = m.group().lower()
            local, _, dom = addr.partition("@")
            if addr in self.client_emails or dom in self.client_domains or local in _MAILBOX_WORDS:
                continue
            if free(m.start(), m.end()):
                spans.append((m.start(), m.end(), "email:" + addr))
        nview = name_view(view)
        for a, b in _script_runs(nview, text, self.own, unknown):
            if free(a, b):
                spans.append((a, b, "script:" + fold(text[a:b])))
        for a, b in slash_pairs(view, self.own, unknown):
            if free(a, b):
                spans.append((a, b, text[a:b]))
        for m in _INTRO.finditer(nview):
            a, b = self._party_after(nview, m.end())
            if b > a and free(a, b):
                spans.append((a, b, text[a:b]))
        for m in ROLE_NAME.finditer(nview):
            a, b = m.span(1)
            w = fold(m.group(1)).removesuffix("'s").replace("'", "")
            surname = (any(x in lists()[1] or proper_only(x) for x in w.split("-") if x)
                       or is_unknown(m.group(1)))
            known = any(w in s for s in (COMMON, _STOP, _ACCOUNT, BUSINESS, _SHOP_WORDS, BANK_SHORT))
            if surname and not known and w not in self.own and free(a, b):
                spans.append((a, b, text[a:b]))
        for a, b in self._listed_names(nview, unknown):
            if free(a, b):
                spans.append((a, b, text[a:b]))
        if shaped_lines:
            a, b = self._leading_party(nview)
            if b > a and free(a, b):
                spans.append((a, b, text[a:b]))
        for a, b in (unknown_runs(nview, self.own) if unknown else ()):
            if free(a, b):
                spans.append((a, b, text[a:b]))
        for a, b, what in list(spans):
            if what.startswith(("email:", "handle:", "script:")):
                continue
            for wd in {fold(x).replace("'", "") for x in re.findall(r"[A-Za-z][A-Za-z'\-]{3,}", latin_view(what))}:
                if wd in _NOT_NAME or wd in BUSINESS:
                    continue
                for m in re.finditer(r"(?<![A-Za-z])" + re.escape(wd) + r"(?![A-Za-z])", folded.replace("'", " ")):
                    if free(m.start(), m.end()):
                        spans.append((m.start(), m.end(), what))
        return sorted(spans)

    def _party_after(self, text: str, at: int) -> tuple[int, int]:
        words = []
        for m in _WORD.finditer(text, at):
            between = text[words[-1][1] if words else at:m.start()]
            if re.search(r"[0-9\[\]#@/|;]", between) or (words and re.search(r"[,(]", between) and len(words) >= 2):
                break
            w = fold(m.group()).strip(".'")
            if words and w not in PARTICLES and (w in _STOP or (w in COMMON and w not in lists()[0] and w not in lists()[1])):
                break
            if w in _STOP or w == "&":
                if not words:
                    continue
                break
            words.append((m.start(), m.end(), w))
            if len(words) == 4:
                break
        if not words:
            return at, at
        if all(w in _ACCOUNT or w in COMMON or w in BANK_SHORT or w in merchant_lists()[0] for _, _, w in words):
            return at, at
        return words[0][0], words[-1][1]

    def _leading_party(self, text: str) -> tuple[int, int]:
        m = re.match(r"\s*([A-Za-z][A-Za-z'\-.,\s]{2,60}?)(?=\s{2,}|\s*\d|\s*$|\t|\s*\[)", text)
        if not m:
            return 0, 0
        words = _letters_words(m.group(1))
        if not 2 <= len(words) <= 5 or any(w in COMMON for w in words if len(w) > 1):
            return 0, 0
        return m.start(1), m.end(1)

    def _listed_names(self, text: str, unknown: bool = True) -> list[tuple[int, int]]:
        first_pass = name_phrases(text, self.own, unknown)
        return first_pass + [sp for sp in self._listed_names_old(text)
                             if not any(sp[0] < y and x < sp[1] for x, y in first_pass)
                             and not any(fold(w).replace("'", "") in _NOT_NAME
                                         for w in re.findall(r"[A-Za-z][A-Za-z']*", text[sp[0]:sp[1]]))]

    def _listed_names_old(self, text: str) -> list[tuple[int, int]]:
        firsts, lasts = lists()
        toks = [(m.start(), m.end(), m.group()) for m in _WORD.finditer(text)]
        lower_words = len(re.findall(r"(?<![A-Za-z])[a-z]{2,}", text))
        prose = lower_words >= 2 and len(toks) >= 4
        all_caps = not re.search(r"[a-z]", text)
        out: list[tuple[int, int]] = []

        def w(i: int) -> str:
            return fold(toks[i][2]).strip(".").removesuffix("'s") if 0 <= i < len(toks) else ""

        def joined(i: int, j: int, comma: bool = False) -> bool:
            if not (0 <= i < len(toks) and 0 <= j < len(toks)):
                return False
            gap = text[toks[i][1]:toks[j][0]]
            return re.fullmatch(r"[ \t.]*,[ \t]*" if comma else r"[ \t.]*", gap) is not None

        def is_first(i: int) -> bool:
            x = w(i)
            return (len(x) >= (3 if all_caps else 2) and x in firsts and x not in BUSINESS
                    and not (all_caps and x in _FIRST_NOT))

        def is_last(i: int) -> bool:
            x = w(i)
            parts = [q for q in re.split(r"[-']", x) if q]
            return (len(x) >= 2 and x not in BUSINESS and x not in _SUFFIX
                    and any(q in lasts and q not in COMMON for q in parts))

        def plain(i: int) -> bool:
            x = w(i)
            return len(x) >= 2 and x.replace("-", "").replace("'", "").isalpha() and x not in COMMON

        def capital(i: int) -> bool:
            raw = toks[i][2] if 0 <= i < len(toks) else ""
            return prose and raw[:1].isupper() and not raw.isupper() and len(w(i)) >= 2 and w(i) not in COMMON

        def business_after(j: int, i: int | None = None) -> bool:
            own = range(i if i is not None else j, j + 1)
            return (w(j + 1) in BUSINESS and joined(j, j + 1)) or (
                all_caps and any(toks[k][2].lower().endswith(("'s", "s'")) for k in own))

        def end_of_name(j: int) -> int:
            while joined(j, j + 1) and w(j + 1) in _SUFFIX:
                j += 1
            return j

        i = 0
        while i < len(toks):
            if _TITLE.match(w(i)) and joined(i, i + 1) and w(i + 1) not in COMMON:
                j = end_of_name(i + 1)
                out.append((toks[i][0], toks[j][1]))
                i = j + 1
                continue
            if is_first(i):
                j = i + 1
                if joined(i, j) and len(w(j)) == 1 and (is_last(j + 1) or capital(j + 1)) and joined(j, j + 1):
                    j += 1
                elif joined(i, j) and (is_first(j) or is_last(j)) and joined(j, j + 1) and is_last(j + 1):
                    j += 1
                if joined(j - 1, j) and (is_last(j) or capital(j)) and not business_after(end_of_name(j), i):
                    j = end_of_name(j)
                    out.append((toks[i][0], toks[j][1]))
                    i = j + 1
                    continue
            if joined(i, i + 1, comma=True) and plain(i) and plain(i + 1) and (
                    is_last(i) or is_first(i + 1) or capital(i)):
                j = i + 1
                if joined(j, j + 1) and len(w(j + 1)) == 1:
                    j += 1
                out.append((toks[i][0], toks[j][1]))
                i = j + 1
                continue
            if capital(i) and joined(i, i + 1) and capital(i + 1):
                j = i + 1
                while j - i < 3 and joined(j, j + 1) and capital(j + 1):
                    j += 1
                if not business_after(j):
                    out.append((toks[i][0], toks[j][1]))
                    i = j + 1
                    continue
            i += 1
        return out


_POSITION: Final = re.compile(r"^f\d+(?: [a-z]+\d*)* r\d+(?: hidden)?$")
_CHECK_ROW: Final = re.compile(r"^\s*(?:check|chk|cheque|ck)\b", re.I)


def _role(head: str) -> str | None:
    h = _norm_head(head).rstrip(":").strip()
    for role, heads in (("always", HEAD_ALWAYS), ("first", HEAD_FIRST), ("last", HEAD_LAST), ("middle", HEAD_MIDDLE),
                        ("addr", HEAD_ADDR), ("shaped", HEAD_SHAPED - HEAD_PARTY), ("party", HEAD_PARTY)):
        if h in heads:
            return role
    return None


def header_row(rows: list[list[str]]) -> tuple[int, dict[int, str]] | None:
    for k, row in enumerate(rows[:15]):
        cells = [(i, c) for i, c in enumerate(row) if c.strip() and not _POSITION.match(c.strip())]
        if len(cells) < 2 or any(re.search(r"\d", c) and not re.search(r"[a-z]{2}", fold(c)) for _, c in cells):
            continue
        roles = {i: r for i, c in cells if (r := _role(c)) is not None}
        if roles:
            return k, roles
    return None


def _cell_has_name(c: str) -> bool:
    s = fold(c).strip()
    return bool(re.search(r"[^\W\d_]", s)) and s not in _STOP_CELL and not _POSITION.match(s) and not (
        _ANY_TOKEN.fullmatch(c.strip()) is not None)


_MONEY_LINE: Final = re.compile(r"\d[\d,]*\.\d{2}(?!\d)")


def head_texts(lines: list[str], head_at: int) -> list[str]:
    if head_at >= 0:
        return lines[: head_at + 1]
    out = []
    for line in lines[:10]:
        if _MONEY_LINE.search(line):
            break
        out.append(line)
    return out


def _hide_rows(self: People, rows: list[list[str]], book: PeopleBook) -> int:
    found = header_row(rows)
    head_at, roles = found if found else (-1, {})
    shaped = people_shaped(head_texts([" ".join(r) for r in rows], head_at))
    hidden = 0
    for k, row in enumerate(rows):
        if k > head_at and roles:
            names = {i for i, r in roles.items() if r == "always" or (shaped and r in ("shaped", "party"))}
            parts = {r: i for i, r in roles.items() if r in ("first", "middle", "last")}
            if parts and shaped | ("first" in parts and "last" in parts):
                person = " ".join(row[parts[r]] for r in ("first", "last") if r in parts and parts[r] < len(row))
                if any(_cell_has_name(row[i]) for i in parts.values() if i < len(row)) and person.strip():
                    tok = book.token(person)
                    for i in parts.values():
                        if i < len(row) and _cell_has_name(row[i]):
                            row[i] = tok
                    hidden += 1
            for i in sorted(names):
                if i < len(row) and _cell_has_name(row[i]):
                    row[i] = book.token(row[i])
                    hidden += 1
            for i, r in roles.items():
                if i >= len(row) or not _cell_has_name(row[i]):
                    continue
                if r == "addr" and shaped:
                    row[i] = f"[{book.code}-PADDR]"
                    hidden += 1
                elif r in ("party", "shaped") and name_shaped(row[i]):
                    row[i] = book.token(row[i])
                    hidden += 1
        elif shaped and not roles and k < len(rows):
            first = next((i for i, c in enumerate(row) if _cell_has_name(c)), None)
            if first is not None and name_shaped(row[first]) and not any(
                    w in COMMON for w in re.findall(r"[a-z]+", fold(row[first]))):
                row[first] = book.token(row[first])
                hidden += 1
        for i, c in enumerate(row):
            new, n = self.hide_text(c, book)
            if n:
                row[i] = new
                hidden += n
        if k > 0 and not any(_MONEY_LINE.search(c) for c in row):
            for i, c in enumerate(row):
                prev = rows[k - 1][i] if i < len(rows[k - 1]) else ""
                tok = re.search(r"(\[" + re.escape(book.code) + r"-P\d+\])\s*$", prev)
                if tok:
                    new, n = _carry(c, tok.group(1))
                    if n:
                        row[i] = new
                        hidden += n
    return hidden


def _carry(cell: str, token: str) -> tuple[str, int]:
    view = latin_view(cell)
    m = re.match(r"\s*((?:[A-Za-z][A-Za-z'\-]*\.?[ \t]*){1,3})", view)
    if not m:
        return cell, 0
    words = re.findall(r"[A-Za-z][A-Za-z'\-]*\.?", m.group(1))
    take = []
    for w in words:
        if _name_word(w, False) or _is_initial(w) or fold(w) in PARTICLES:
            take.append(w)
        else:
            break
    if not take:
        return cell, 0
    end = view.index(take[-1], m.start(1)) + len(take[-1])
    return cell[:m.start(1)] + token + cell[end:], 1


def _hide_lines(self: People, text: str, book: PeopleBook) -> tuple[str, int]:
    lines = text.split("\n")
    shaped = people_shaped(head_texts(lines, -1))
    hidden = 0
    for i, line in enumerate(lines):
        lines[i], n = self.hide_text(line, book, shaped_lines=shaped)
        hidden += n
        tok = re.search(r"(\[" + re.escape(book.code) + r"-P\d+\])\s*$", lines[i - 1]) if i > 0 else None
        if tok and not _MONEY_LINE.search(lines[i]):
            lines[i], n = _carry(lines[i], tok.group(1))
            hidden += n
    return "\n".join(lines), hidden


People.hide_rows = _hide_rows
People.hide_lines = _hide_lines


HANDLE: Final = re.compile(r"(?i)(?:paypal\.me|venmo\.com(?:/u)?|cash\.app|cash\.me)/\$?[A-Za-z0-9._\-]+"
                           r"|(?<![\w@.$])[@$][A-Za-z][A-Za-z0-9._\-]{2,}")


def _unknown_words(self: People, text: str) -> list[str]:
    return ["unknown_word" for _ in self.unknown_at(text)]


def _unknown_at(self: People, text: str) -> list[tuple[int, int]]:
    t = _ANY_TOKEN.sub(lambda m: " " * len(m.group()), latin_view(text))
    f = fold(t)
    blank = [(m.start(), m.end()) for m in merchant_lists()[1].finditer(f)]
    if self.known is not None:
        blank += [(m.start(), m.end()) for m in self.known.finditer(f)]
    for a, b in blank:
        t = t[:a] + " " * (b - a) + t[b:]
    return [m.span() for m in re.finditer(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z'\-]*", t)
            if is_unknown(m.group()) and fold(m.group()).replace("'", "").replace("-", "") not in self.own]


_unknown_words.__name__ = _unknown_words.__qualname__ = "unknown_words"
People.unknown_words = _unknown_words
People.unknown_at = _unknown_at


def for_identity(identity: object) -> People:
    from doublecheck.reader.privacy.identity import _domains, _words

    rec = identity.record
    def phrases(items: tuple[str, ...]) -> re.Pattern[str] | None:
        alts = [r"\W+".join(map(re.escape, _words(k))) for k in items if _words(k)]
        return (re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorted(alts, key=len, reverse=True)) + r")(?![a-z0-9])")
                if alts else None)

    return People(frozenset(fold(e).strip() for e in rec.emails), frozenset(_domains(rec)),
                  phrases(rec.known_payees), identity.record_doubts,
                  phrases(getattr(rec, "hidden_people", ())), _record_words(rec))


def _record_words(rec: object) -> frozenset[str]:
    import dataclasses

    text = " ".join(str(v) for v in dataclasses.asdict(rec).values())
    words = {w.replace("'", "") for w in re.findall(r"[a-z][a-z']*", fold(latin_view(text)))}
    words |= {re.sub(r"[^a-z]", "", fold(str(v))) for v in (getattr(rec, "city", ""),)}
    return frozenset(w for w in words if len(w) >= 3)


__all__ = ["BUSINESS", "COMMON", "HEAD_ALWAYS", "People", "PeopleBook", "TOKEN_RE", "for_identity", "name_key",
           "name_shaped", "people_shaped"]
