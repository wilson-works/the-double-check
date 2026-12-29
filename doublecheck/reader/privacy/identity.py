from __future__ import annotations

import functools
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

CODE_SHAPE: Final = r"(?:[A-Z]{1,3}\d{1,6}|[A-Z]{2,5}-\d{1,6}|[A-Z]{2,5})"
CODE: Final = re.compile(CODE_SHAPE)
GATE_WORDS: Final = frozenset("SSN ITIN EIN COID CARD ACCT LOAN NUM ID SCAN REF HELD".split())
_TOKEN_KINDS: Final = r"(?:-(?:OWNER-\d+|ADDR|PHONE|EMAIL|WEB|P\d+|PADDR))?"
_NOT_GATE: Final = r"(?!(?:" + "|".join(sorted(GATE_WORDS)) + r")(?![A-Z]))"
TOKEN_FOLDED: Final = re.compile(r"\[" + _NOT_GATE.lower() + CODE_SHAPE.replace("A-Z", "a-z") + _TOKEN_KINDS.lower()
                                 + r"\]")
TOKEN: Final = re.compile(r"\[" + _NOT_GATE + CODE_SHAPE + _TOKEN_KINDS + r"\]")


@functools.lru_cache(maxsize=64)
def token_of(code: str) -> re.Pattern[str]:
    return re.compile(r"\[" + re.escape(code) + _TOKEN_KINDS + r"\]")


@functools.lru_cache(maxsize=64)
def token_folded_of(code: str) -> re.Pattern[str]:
    return re.compile(r"\[" + re.escape(code.lower()) + _TOKEN_KINDS.lower() + r"\]")
HELD_MARK: Final = re.compile(r"\[held line \d+\]|\[held name [a-z]+\]", re.I)
_GATE_MASK: Final = re.compile(r"\[(?:ssn|itin|ein|coid|routing|card|acct|loan|num)-\d{0,4}\]")

_B: Final = r"(?<![a-z0-9])"
_E: Final = r"(?![a-z0-9])"
GENERIC: Final = frozenset(
    "the and of a an services service svcs svc serv group grp associates assoc assocs anesthesia anesthesiology anes "
    "anesth medical med health healthcare care partners partner consulting consultants solutions management mgmt "
    "holdings enterprises company co corp corporation inc incorporated llc pllc pc ltd llp lp pa professional prof "
    "crna nurse nurses family trust properties property investments capital home homes construction events tax "
    "financial bookkeeping international intl national natl american us usa united center centre clinic practice "
    "studio works llc. inc. of".split()
)
_ABBREV: Final = {
    "services": ("svcs", "svc", "serv", "srvs"), "service": ("svc", "serv"), "associates": ("assoc", "assocs", "assn"),
    "anesthesia": ("anes", "anesth"), "management": ("mgmt", "mgt"), "group": ("grp",), "company": ("co",),
    "corporation": ("corp",), "incorporated": ("inc",), "international": ("intl",), "professional": ("prof",),
    "partners": ("ptnrs",), "consulting": ("cnslt",), "medical": ("med",), "national": ("natl",),
}
_SUFFIX: Final = (r"(?:[\s,]*(?:l\.?\s?l\.?\s?c|inc|incorporated|corp|corporation|co|company|p\.?\s?l\.?\s?l\.?\s?c|"
                  r"p\.?\s?c|ltd|l\.?\s?l\.?\s?p|l\.?\s?p|p\.?\s?a)\.?(?![a-z0-9]))*")
_SUFFIX1: Final = _SUFFIX[:-1] + "+"
_PERSON_SUFFIX: Final = r"(?:[\s,]+(?:jr|sr|ii|iii|iv|md|crna|cpa|dds|phd|esq)\.?(?![a-z]))?"
_STREET_TYPES: Final = {
    "street": ("st", "str", "street"), "avenue": ("ave", "av", "avenue"), "road": ("rd", "road"),
    "drive": ("dr", "drv", "drive"), "boulevard": ("blvd", "boul", "boulevard"), "lane": ("ln", "lane"),
    "court": ("ct", "crt", "court"), "circle": ("cir", "circ", "circle"), "place": ("pl", "place"),
    "parkway": ("pkwy", "pky", "parkway"), "highway": ("hwy", "highway"), "way": ("way", "wy"),
    "terrace": ("ter", "terr", "terrace"), "trail": ("trl", "trail"), "square": ("sq", "square"),
    "loop": ("loop",), "pike": ("pike",), "row": ("row",),
}
_TYPE_OF: Final = {a: k for k, alts in _STREET_TYPES.items() for a in alts}
_DIRS: Final = {"n": "north", "s": "south", "e": "east", "w": "west", "ne": "northeast", "nw": "northwest",
                "se": "southeast", "sw": "southwest"}
_UNIT: Final = r"(?:[\s,]*(?:suite|ste|apt|apartment|unit|rm|room|fl|floor|no|#)\.?\s*#?\s*[a-z0-9\-]{1,6}(?![a-z0-9]))?"
_STATES: Final = {
    "al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california", "co": "colorado",
    "ct": "connecticut", "de": "delaware", "fl": "florida", "ga": "georgia", "hi": "hawaii", "id": "idaho",
    "il": "illinois", "in": "indiana", "ia": "iowa", "ks": "kansas", "ky": "kentucky", "la": "louisiana",
    "me": "maine", "md": "maryland", "ma": "massachusetts", "mi": "michigan", "mn": "minnesota", "ms": "mississippi",
    "mo": "missouri", "mt": "montana", "ne": "nebraska", "nv": "nevada", "nh": "new hampshire", "nj": "new jersey",
    "nm": "new mexico", "ny": "new york", "nc": "north carolina", "nd": "north dakota", "oh": "ohio",
    "ok": "oklahoma", "or": "oregon", "pa": "pennsylvania", "ri": "rhode island", "sc": "south carolina",
    "sd": "south dakota", "tn": "tennessee", "tx": "texas", "ut": "utah", "vt": "vermont", "va": "virginia",
    "wa": "washington", "wv": "west virginia", "wi": "wisconsin", "wy": "wyoming", "dc": "district of columbia",
}
PUBLIC_MAIL: Final = frozenset(
    "gmail.com googlemail.com yahoo.com ymail.com outlook.com hotmail.com live.com msn.com icloud.com me.com "
    "mac.com aol.com proton.me protonmail.com comcast.net att.net sbcglobal.net verizon.net gmx.com mail.com "
    "zoho.com yandex.com charter.net cox.net earthlink.net".split()
)
_MAILBOX_WORDS: Final = frozenset(
    "info office admin billing accounts accounting payroll contact hello support sales mail team books ap ar "
    "invoices invoice frontdesk reception service help noreply".split()
)
KINDS: Final = ("NAME", "OWNER", "ADDR", "PHONE", "EMAIL", "WEB")


class RecordError(ValueError):
    ...


_SLOT_STRONG: Final = re.compile(
    r"(?:^|[^a-z])(?:zelle|venmo|paypal|cash ?app|apple cash|transfer|xfer|trnsfr|payroll|direct dep(?:osit)?|"
    r"owner draw|draw|indn)(?: payment| pmt| dep)?(?: from| to)?[\s:#\-]*$")
_SLOT_WEAK: Final = re.compile(
    r"(?:^|[^a-z])(?:paid to|pay to|payment to|payment from|payee|check to|check payee|from|to|dear|attn|attention|"
    r"employee|name|(?:check|chk|cheque|ck)\s*(?:no\.?\s*)?#?\s*\d+|"
    r"(?:primary |secondary |joint |co-?)?account (?:holder|owner|name)|(?:primary |joint |co-?)?(?:account )?holder|"
    r"joint owner|card ?holder|customer(?: name)?|member(?: name)?|"
    r"taxpayer|spouse|names? shown on return|name\(s\) shown on return|"
    r"form\s+\d+[a-z\-]*(?:\s+\(\d{4}\))?\s+page\s+\d+)"
    r"[\s:#\-]*$")
_SLOT_FOR: Final = re.compile(r"(?:^|[^a-z])for[\s:#\-]*$")


def whole_party(g: str, a: int, b: int, slot_only: bool = False) -> bool:
    start = max(g.rfind("\n", 0, a), g.rfind(SEAM, 0, a))
    ends = [i for i in (g.find("\n", b), g.find(SEAM, b)) if i != -1]
    before, after = g[start + 1:a], g[b:min(ends) if ends else len(g)]
    if _SLOT_STRONG.search(before):
        return True
    letters_after = re.search(r"[a-z]", after) is not None
    if _SLOT_WEAK.search(before) or (not slot_only and _SLOT_FOR.search(before)):
        return not letters_after
    return not slot_only and not re.search(r"[a-z0-9]", before) and not letters_after


def ends_field(g: str, b: int) -> bool:
    ends = [i for i in (g.find("\n", b), g.find(SEAM, b)) if i != -1]
    return re.search(r"[a-z]", g[b:min(ends) if ends else len(g)]) is None


def fold(text: str) -> str:
    out = []
    for c in text:
        if c.isascii():
            out.append(c.lower())
            continue
        base = "".join(ch for ch in unicodedata.normalize("NFKD", c) if not unicodedata.combining(ch))
        if c in "‘’‛ʼ`´":
            base = "'"
        elif c in "‐‑‒–—―−":
            base = "-"
        low = base.lower()
        out.append(low if len(low) == 1 else (base if len(base) == 1 else c))
    return "".join(out)


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", fold(s))


def _word_pat(w: str) -> str:
    return r"[\s\-']*".join(re.escape(p) for p in re.split(r"[\s\-']+", w) if p)


def _loose_letters(s: str) -> str:
    return r"[\s.\-]?".join(re.escape(c) for c in re.sub(r"[^a-z0-9]", "", fold(s)))


def _prefix_pat(w: str, least: int) -> str:
    w = re.sub(r"[^a-z0-9]", "", w)
    loose = r"[\s\-']?"
    if len(w) <= least:
        return loose.join(re.escape(c) for c in w)
    tail = ""
    for c in reversed(w[least:]):
        tail = f"(?:{loose}{re.escape(c)}{tail})?"
    return loose.join(re.escape(c) for c in w[:least]) + tail


@dataclass(frozen=True)
class Person:
    first: str
    last: str
    middle: str = ""
    also: tuple[str, ...] = ()


@dataclass(frozen=True)
class Record:
    code: str
    legal_name: str
    trade_names: tuple[str, ...] = ()
    people: tuple[Person, ...] = ()
    street: str = ""
    unit: str = ""
    city: str = ""
    state: str = ""
    zip: str = ""
    phones: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()
    website: str = ""
    known_payees: tuple[str, ...] = ()
    hidden_people: tuple[str, ...] = ()
    po_box: str = ""

    @staticmethod
    def from_dict(d: dict[str, object]) -> Record:
        try:
            people = tuple(
                Person(str(p["first"]), str(p["last"]), str(p.get("middle", "")),
                       tuple([*p.get("also", ()), *p.get("nicknames", ())]))
                for p in d.get("people", ())
            )
            rec = Record(
                code=str(d["code"]), legal_name=str(d["legal_name"]),
                trade_names=tuple(str(t) for t in d.get("trade_names", ())),
                people=people, street=str(d.get("street", "")), unit=str(d.get("unit", "")),
                city=str(d.get("city", "")), state=str(d.get("state", "")), zip=str(d.get("zip", "")),
                phones=tuple(str(p) for p in d.get("phones", ())),
                emails=tuple(str(e) for e in d.get("emails", ())),
                website=str(d.get("website", "")),
                known_payees=tuple(str(k) for k in d.get("known_payees", ())),
                hidden_people=tuple(str(k) for k in d.get("hidden_people", ())),
                po_box=re.sub(r"\D", "", str(d.get("po_box", "") or ""))[:10],
            )
        except (KeyError, TypeError, AttributeError):
            raise RecordError("the client record is missing a field") from None
        if not rec.code.isascii() or not CODE.fullmatch(rec.code):
            raise RecordError("the client record's code is not a client code")
        letters = re.match(r"[A-Z]*", rec.code).group()
        person = [x for p in rec.people for x in (p.first, p.middle, p.last, *p.also)]
        named = {re.sub(r"[^a-z]", "", w) for n in (rec.legal_name, *rec.trade_names, *person) for w in _words(n)} | {
            re.sub(r"[^a-z]", "", fold(x)) for x in person}
        named.discard("")
        low = letters.lower()
        if letters in GATE_WORDS or (len(letters) >= 2 and low in named - GENERIC) \
                or (len(letters) >= 4 and any(w.startswith(low) for w in named)):
            raise RecordError("the client record's code is not a client code")
        if not _words(rec.legal_name):
            raise RecordError("the client record has no legal name")
        return rec


def _phone_digits(p: str) -> str:
    d = re.sub(r"\D", "", p)
    return d[1:] if len(d) == 11 and d.startswith("1") else d


def _domains(rec: Record) -> list[str]:
    out = []
    site = fold(rec.website).strip()
    site = re.sub(r"^(?:https?://)?(?:www\.)?", "", site).split("/")[0]
    if site:
        out.append(site)
    for e in rec.emails:
        dom = fold(e).rsplit("@", 1)[-1].strip()
        if dom and dom not in PUBLIC_MAIL and dom not in out:
            out.append(dom)
    return out


@dataclass
class Identity:

    record: Record
    _pats: list[tuple[re.Pattern[str], str, str]] = field(default_factory=list)
    _cores: list[re.Pattern[str]] = field(default_factory=list)
    _long: list[str] = field(default_factory=list)
    _why: list[str] = field(default_factory=list)
    _brands: list[tuple[str, str]] = field(default_factory=list)
    _known: re.Pattern[str] | None = None
    extra: object = None

    def __post_init__(self) -> None:
        r = self.record
        c = r.code
        pats: list[tuple[str, str, str]] = []
        domains = _domains(r)
        for e in r.emails:
            pats.append((re.escape(fold(e).strip()), f"[{c}-EMAIL]", "EMAIL"))
        for dom in domains:
            pats.append((r"[a-z0-9._%+\-]+@" + re.escape(dom), f"[{c}-EMAIL]", "EMAIL"))
            pats.append((r"(?:https?://)?(?:www\.)?" + re.escape(dom) + r"(?:/[^\s,;\"']*)?", f"[{c}-WEB]", "WEB"))
            label = dom.split(".")[0]
            if len(label) >= 4:
                pats.append((_B + re.escape(label) + _E, f"[{c}-WEB]", "WEB"))
        for p in r.phones:
            d = _phone_digits(p)
            if len(d) == 10:
                loose = r"[\s.\-()/]{0,3}"
                body = loose.join(re.escape(x) for x in d)
                pats.append((r"(?<!\d)(?:\+?\s?1[\s.\-]{0,2})?\(?" + body + r"(?!\d)", f"[{c}-PHONE]", "PHONE"))
                local = d[3:6] + "[\\s.\\-]{1,2}" + d[6:]
                pats.append((r"(?<![\d\-.(])" + local + r"(?!\d)", f"[{c}-PHONE]", "PHONE"))
        pats += self._address_pats()
        for name in (r.legal_name, *r.trade_names):
            pats += self._company_pats(name)
        for i, person in enumerate(r.people, start=1):
            pats += self._person_pats(person, f"[{c}-OWNER-{i}]")
        self._pats = [(re.compile(p), tok, kind) for p, tok, kind in pats]
        cores = self._core_pats()
        self._cores = [re.compile(p) for p, _ in cores]
        self._why = [why for _, why in cores]
        known = [r"\W+".join(map(re.escape, _words(k))) for k in r.known_payees if _words(k)]
        self._known = re.compile(_B + "(?:" + "|".join(sorted(known, key=len, reverse=True)) + ")" + _E) if known else None
        self._brands = self._brand_words()

    def _brand_words(self) -> list[tuple[str, str]]:
        r = self.record
        return [(b, re.sub(r"[aeiouy]", "", b)) for b in (next((x for x in _words(n) if x not in GENERIC
                and len(x) >= 4 and not x.isdigit()), "") for n in (r.legal_name, *r.trade_names)) if b]


    def _company_pats(self, name: str) -> list[tuple[str, str, str]]:
        tok = f"[{self.record.code}]"
        words = [w for w in _words(name) if w not in ("llc", "inc", "corp", "pllc", "pc", "ltd", "llp", "lp", "pa")]
        if not words:
            return []
        sep = r"(?:[\s\-.,/+]+|\s*&\s*|\s+and\s+|)"

        def alt(w: str) -> str:
            forms = [re.escape(w), *(re.escape(a) for a in _ABBREV.get(w, ()))]
            return "(?:" + "|".join(sorted(set(forms), key=len, reverse=True)) + ")"

        return [(_B + r"(?:the\s+)?" + sep.join(alt(w) for w in words) + _SUFFIX + _E, tok, "NAME")]

    def _person_pats(self, p: Person, tok: str) -> list[tuple[str, str, str]]:
        last = fold(p.last).strip()
        if len(re.sub(r"[^a-z]", "", last)) < 2:
            return []
        firsts = [fold(f).strip() for f in (p.first, *p.also) if re.search(r"[a-z]", fold(f))]
        mid = fold(p.middle).strip()
        L = _word_pat(last)
        Lcut = _prefix_pat(last, 4)
        mid_pat = rf"(?:{_word_pat(mid)}|{re.escape(mid[0])}\.?)" if mid else r"(?:[a-z]\.?)"
        out: list[tuple[str, str, str]] = []
        for first in firsts:
            F = _word_pat(first)
            f0 = re.escape(first[0])
            out += [
                (_B + F + rf"[\s.,]*(?:{mid_pat}[\s.]*)?" + L + _PERSON_SUFFIX + _E, tok, "OWNER"),
                (_B + L + rf"[\s,]+{F}(?:[\s.]+{mid_pat})?" + _E + r"\.?", tok, "OWNER"),
                (_B + f0 + rf"\.?\s*(?:{mid_pat}\s*)?" + L + _E, tok, "OWNER_INIT"),
                (_B + L + rf"[\s,]+{f0}\.?(?:\s*{mid_pat})?" + _E, tok, "OWNER_INIT"),
                (_B + F + r"[\s.,]*" + Lcut + _E, tok, "OWNER_CUT"),
                (_B + Lcut + rf"[\s,]+{F}" + _E, tok, "OWNER_CUT"),
                (_B + Lcut + rf"[\s,]+{f0}\.?" + _E, tok, "OWNER_CUT"),
            ]
        out.append((_B + r"(?:mr|mrs|ms|miss|mx|dr)\.?\s+" + L + _PERSON_SUFFIX + _E, tok, "OWNER_TITLE"))
        return out

    def _street_parts(self) -> tuple[str, list[str], str] | None:
        words = _words(self.record.street)
        if len(words) < 2 or not words[0].isdigit():
            return None
        house, rest = words[0], words[1:]
        kind = _TYPE_OF.get(rest[-1]) if len(rest) > 1 else None
        if kind:
            rest = rest[:-1]
        return house, rest, kind or ""

    def _address_pats(self) -> list[tuple[str, str, str]]:
        r = self.record
        tok = f"[{r.code}-ADDR]"
        out: list[tuple[str, str, str]] = []
        city_tail = ""
        if r.city:
            c_ = _loose_letters(r.city)
            st_ = fold(r.state).strip()
            sts = [x for x in (st_, _STATES.get(st_, "")) if x]
            z_ = re.escape(re.sub(r"\D", "", r.zip)[:5]) if r.zip else ""
            zp = rf"{z_}(?:[\s\-]*\d{{4}}|[\s\-]*\[num-\d{{0,4}}\])?(?!\d)" if z_ else ""
            ends = []
            if sts:
                ends.append("(?:" + "|".join(map(re.escape, sts)) + r")\.?" + _E + (rf"(?:[\s,]+{zp})?" if zp else ""))
            if zp:
                ends.append(zp)
            if ends:
                city_tail = r"(?:[\s,]+" + c_ + r"[\s,]+(?:" + "|".join(ends) + "))?"
        parts = self._street_parts()
        if parts:
            house, rest, kind = parts
            names = []
            for w in rest:
                if w in _DIRS:
                    names.append(rf"(?:{w}|{_DIRS[w]})\.?")
                elif w in _DIRS.values():
                    short = next(k for k, v in _DIRS.items() if v == w)
                    names.append(rf"(?:{w}|{short})\.?")
                else:
                    names.append(re.escape(w))
            street = r"[\s.]*".join(names)
            typ = (r"(?:[\s.]+(?:" + "|".join(_STREET_TYPES[kind]) + r")\.?)?") if kind else ""
            out.append((r"(?<!\d)" + re.escape(house) + r"[\s,]*" + street + typ + _UNIT + _E + city_tail, tok, "ADDR"))
        if r.po_box:
            out.append((_B + r"(?:p\.?\s*o\.?|post\s+office)\s*box\s*#?\s*" + re.escape(r.po_box) + r"(?!\d)" + city_tail,
                        tok, "ADDR"))
        return out

    def town_line(self, text: str) -> str | None:
        r = self.record
        if not r.city:
            return None
        c_ = _loose_letters(r.city)
        st = fold(r.state).strip()
        sts = [x for x in (st, _STATES.get(st, "")) if x]
        z = re.escape(re.sub(r"\D", "", r.zip)[:5]) if r.zip else ""
        zp = rf"(?:{z}(?:[\s\-]*\d{{4}}|[\s\-]*\[num-\d{{0,4}}\])?(?!\d))" if z else ""
        st_pat = "(?:" + "|".join(map(re.escape, sts)) + r")\.?" if sts else ""
        zp_or_masked = rf"(?:{zp}|\[num-\d{{0,4}}\])" if zp else r"\[num-\d{0,4}\]"
        ends = [x for x in (st_pat + rf"(?:[\s,]+{zp_or_masked})?" if st_pat else "", zp) if x]
        if not ends:
            return None
        m = re.fullmatch(r"\s*" + c_ + r"[\s,]+(?:" + "|".join(ends) + r")[\s,.]*", fold(text))
        return f"[{r.code}-ADDR]" if m else None

    def town_after(self, text: str, at: int) -> int | None:
        if not self.record.city:
            return None
        town = _loose_letters(self.record.city) + _E
        m = re.compile(rf"[ \t]*,?[ \t]*(?:\r?\n)?[ \t]*{town}(?![ \t]*[&'])|\s*{SEAM}\s*{town}(?=[\s.]*(?:{SEAM}|$)|[.;:)])").match(fold(text), at)
        return m.end() if m and not re.match(r"[ \t]+[A-Z]", text[m.end():]) else None

    def matches(self, text: str, seen: frozenset[str] | set[str] = frozenset()) -> list[tuple[int, int, str, str]]:
        g = fold(text)
        f = g.replace(SEAM, ",")
        masks = [(m.start(), m.end()) for m in _GATE_MASK.finditer(f)] + [
            (m.start(), m.end()) for m in token_folded_of(self.record.code).finditer(f)]
        found: list[tuple[int, int, str, str]] = []
        for pat, tok, kind in self._pats:
            for m in pat.finditer(f):
                a, b = m.start(), m.end()
                while b > a and f[b - 1] in " \t\r\n,":
                    b -= 1
                if kind == "ADDR" and b > a:
                    b = self.town_after(text, b) or b
                if b <= a or any(a < y and x < b and not (a <= x and y <= b) for x, y in masks):
                    continue
                if kind in ("OWNER", "OWNER_INIT", "OWNER_CUT"):
                    certain = kind != "OWNER_CUT" and whole_party(g, a, b, slot_only=kind == "OWNER_INIT")
                    if not certain and not (tok in seen and (whole_party(g, a, b, slot_only=True) or ends_field(g, b))):
                        continue
                found.append((a, b, tok, "OWNER" if kind.startswith("OWNER") else kind))
        found.sort(key=lambda s: (s[0], -(s[1] - s[0])))
        kept: list[tuple[int, int, str, str]] = []
        at = 0
        for a, b, tok, kind in found:
            if a < at:
                continue
            kept.append((a, b, tok, kind))
            at = b
        return kept

    def swap(self, text: str) -> tuple[str, Counter[str]]:
        out, at, counts = [], 0, Counter()
        for a, b, tok, kind in self.matches(text):
            out.append(text[at:a])
            out.append(tok + SEAM * text.count(SEAM, a, b))
            at = b
            counts[kind] += 1
        out.append(text[at:])
        done = "".join(out)
        return done, counts


    def _core_pats(self) -> list[tuple[str, str]]:
        r = self.record
        words: set[str] = set()
        firsts: set[str] = set()
        for p in r.people:
            words |= {w for w in _words(p.last) if len(w) >= 2}
            letters = re.sub(r"[^a-z]", "", fold(p.last))
            words |= {letters, *(w for w in re.split(r"[^a-z]+", fold(p.last)) if len(w) >= 4)}
            for f in (p.first, *p.also):
                firsts |= {w for w in _words(f) if len(w) >= 3}
        words -= firsts
        pairs: list[str] = []
        for name in (r.legal_name, *r.trade_names):
            named = [w for w in _words(name) if w not in ("llc", "inc", "corp", "pllc", "pc", "ltd", "llp", "lp", "pa")]
            brand = next((w for w in named if w not in GENERIC and len(w) >= 3 and not w.isdigit()), None)
            if brand:
                words.add(brand)
            pairs += [re.escape(a) + r"\W*" + re.escape(b) for a, b in zip(named, named[1:])
                      if a not in GENERIC or b not in GENERIC]
        for e in r.emails:
            local = fold(e).split("@", 1)[0]
            words |= {w for w in re.split(r"[._+\-]", local)
                      if len(w) >= 3 and not w.isdigit() and w not in _MAILBOX_WORDS}
        for dom in _domains(r):
            words.add(dom.split(".")[0])
        self._long = sorted(w for w in {re.sub(r"[^a-z]", "", w) for w in words} if len(w) >= 5)
        if r.city:
            self._long.append(re.sub(r"[^a-z]", "", fold(r.city)))
        parts0 = self._street_parts()
        if parts0:
            self._long += [w for w in parts0[1] if len(w) >= 5 and w not in _DIRS.values()]
        pats: list[tuple[str, str]] = [(_B + p + _E, "name_words") for p in pairs]
        lasts = {w for p in r.people for w in _words(p.last)} | {re.sub(r"[^a-z]", "", fold(p.last)) for p in r.people}
        for w in sorted(words):
            why = "last_name" if w in lasts or any(w in x for x in lasts) else "brand_or_email"
            pats.append((re.escape(w) if len(w) >= 6 else _B + re.escape(w) + _E, why))
        for w in sorted(firsts):
            pats.append((_B + re.escape(w) + r"(?:'s)?" + _E, "first_name"))
        for b in sorted({w for w, _ in self._brand_words() if len(w) >= 8}):
            pats.append((re.escape(b[:7]), "brand_cut"))
        if r.po_box:
            pats.append((r"box\W{0,4}" + re.escape(r.po_box) + r"(?!\d)", "po_box"))
        for name in (r.legal_name, *r.trade_names):
            named = [w for w in _words(name) if w not in ("llc", "inc", "corp", "pllc", "pc", "ltd", "llp", "lp", "pa")]
            if len(named) >= 3:
                pats.append((_B + re.escape("".join(w[0] for w in named)) + _SUFFIX1 + _E, "initials"))
        for p in r.people:
            last = re.sub(r"[^a-z]", "", fold(p.last))
            if len(last) >= 5:
                for f in (p.first, *p.also):
                    pats.append((_B + re.escape(fold(f).strip()) + r"[\s.]*(?:[a-z]\.?\s*)?" + re.escape(last[:4]),
                                 "name_cut"))
        for e in r.emails:
            pats.append((re.escape(fold(e).strip()), "email"))
        for p in r.phones:
            d = _phone_digits(p)
            if len(d) >= 7:
                pats.append(("[^a-z0-9]{0,3}".join(d[-7:]) + "(?!\\d)", "phone"))
        parts = self._street_parts()
        if parts:
            house, rest, kind = parts
            named = [w for w in rest if w not in _DIRS and w not in _DIRS.values()] or rest
            pats.append((r"(?<!\d)" + re.escape(house) + r"(?!\d).{0,16}?" + _B + re.escape(named[0]), "street"))
            if len(named) >= 2:
                pats.append((_B + r"\W*".join(map(re.escape, named)) + _E, "street"))
            types = {t for alts in _STREET_TYPES.values() for t in alts} | {"bend", "bnd", "hollow", "holw", "ridge",
                                                                              "rdg", "creek", "crk", "point", "pt"}
            types |= {k for k in (re.sub(r"[aeiouy]", "", t) for t in list(types)) if len(k) >= 2}
            for w in named:
                if len(w) >= 4 and not w.isdigit():
                    forms = {w, re.sub(r"[aeiouy]", "", w)}
                    nxt = set(types) | {x for v in named if v != w for x in (v, re.sub(r"[aeiouy]", "", v)) if len(x) >= 2}
                    pats.append((_B + "(?:" + "|".join(map(re.escape, sorted(forms, key=len, reverse=True))) + r")\W+(?:"
                                 + "|".join(map(re.escape, sorted(nxt, key=len, reverse=True))) + r")\.?" + _E,
                                 "street_short"))
            if kind:
                pats.append((_B + r"\W*".join(map(re.escape, named)) + r"\W+(?:" + "|".join(_STREET_TYPES[kind])
                             + r")" + _E, "street"))
        if r.city:
            city = _loose_letters(r.city)
            near = []
            if r.zip:
                near.append(re.escape(re.sub(r"\D", "", r.zip)[:5]))
            if near:
                st = fold(r.state).strip()
                sts = "|".join(re.escape(x) for x in (st, _STATES.get(st, "")) if x)
                between = rf"(?:\W+(?:{sts})\.?)?" if sts else ""
                pats.append((_B + city + between + r"\W{1,6}(?:" + "|".join(near) + ")" + _E, "city_line"))
                if sts:
                    pats.append((_B + city + rf"\W+(?:{sts})\.?" + r"\W{1,6}\[num-\d{0,4}\]", "city_line"))
        return pats

    def doubts(self, text: str) -> list[str]:
        why = self.record_doubts(text)
        if self.extra is not None:
            why += self.extra(text)
        return why

    def record_doubts(self, text: str) -> list[str]:
        f = token_folded_of(self.record.code).sub(" ", HELD_MARK.sub(" ", fold(text)))
        if self._known is not None:
            f = self._known.sub(" ", f)
        why = [w for p, w in zip(self._cores, self._why) for _ in p.finditer(f)]
        for m in _SPACED.finditer(f):
            run = re.sub(r"[^a-z]", "", m.group())
            why += ["spaced_letters" for w in self._long if w in run]
        words = set(re.findall(r"[a-z]{4,}", re.sub(r"['\-]", "", f)))
        for word in (w for w in words if len(w) >= 6):
            why += ["one_letter_off" for w in self._long if abs(len(w) - len(word)) <= 1 and len(w) >= 7
                    and _one_off(w, word)]
        conf = _ocr_fold(f)
        cwords = set(re.findall(r"[a-z]{5,}", conf))
        why += ["ocr_near" for w in self._long if len(w) >= 5 and _ocr_fold(w) in cwords and w not in words]
        for word in words:
            cons = re.sub(r"[aeiouy]", "", word)
            why += ["vowels_dropped" for b, bc in self._brands if len(cons) >= 4 and word != b
                    and (cons == bc or (len(bc) >= 5 and cons.startswith(bc) and not word.startswith(b)))]
        return why

    def doubt_spans(self, text: str) -> list[tuple[int, int, str]]:
        f = fold(text)
        at = [(i, i + 1) for i in range(len(f))]
        for pat in (HELD_MARK, token_folded_of(self.record.code), self._known):
            if pat is not None:
                f, at = _sub_at(pat, " ", f, at)
        found: list[tuple[int, int, str]] = []

        def add(where: list[tuple[int, int]], a: int, b: int, why: str) -> None:
            if b > a:
                found.append((where[a][0], where[b - 1][1], why))

        for p, why in zip(self._cores, self._why):
            for m in p.finditer(f):
                add(at, *m.span(), why)
        for m in _SPACED.finditer(f):
            run, run_at = _sub_at(_NO_LETTER, "", m.group(), at[m.start():m.end()])
            for w in self._long:
                for x in re.finditer(re.escape(w), run) if w else ():
                    add(run_at, *x.span(), "spaced_letters")
        bare, bare_at = _sub_at(_JOINS, "", f, at)
        words = [(m.group(), m.span()) for m in re.finditer(r"[a-z]{4,}", bare)]
        for word, span in words:
            if len(word) >= 6 and any(len(w) >= 7 and _one_off(w, word) for w in self._long):
                add(bare_at, *span, "one_letter_off")
            cons = re.sub(r"[aeiouy]", "", word)
            if len(cons) >= 4 and any(word != b and (cons == bc or (len(bc) >= 5 and cons.startswith(bc)
                                                                    and not word.startswith(b))) for b, bc in self._brands):
                add(bare_at, *span, "vowels_dropped")
        conf, conf_at = f, at
        for a, b in _OCR_PAIRS:
            conf, conf_at = _sub_at(re.compile(re.escape(a)), b, conf, conf_at)
        near = {_ocr_fold(w) for w in self._long if len(w) >= 5 and w not in {x for x, _ in words}}
        for m in re.finditer(r"[a-z]{5,}", conf):
            if m.group() in near:
                add(conf_at, *m.span(), "ocr_near")
        return sorted(set(found))

    def unknown_text(self, text: str) -> str:
        f = fold(text)
        return self._known.sub(" ", f) if self._known is not None else f

    def survivors(self, text: str) -> int:
        return len(self.doubts(text))


SEAM: Final = "\x1f"
_SPACED: Final = re.compile(r"(?<![a-z0-9])(?:[a-z][ .\-]{1,2}){3,}[a-z](?![a-z0-9])")


_OCR_PAIRS: Final = (("rn", "m"), ("vv", "w"), ("1", "l"), ("i", "l"), ("|", "l"), ("0", "o"), ("5", "s"), ("8", "b"))


_NO_LETTER: Final = re.compile(r"[^a-z]")
_JOINS: Final = re.compile(r"['\-]")


def _sub_at(pat: re.Pattern[str], new: str, s: str, at: list[tuple[int, int]]) -> tuple[str, list[tuple[int, int]]]:
    out: list[str] = []
    to: list[tuple[int, int]] = []
    k = 0
    for m in pat.finditer(s):
        out.append(s[k:m.start()])
        to += at[k:m.start()]
        if new:
            out.append(new)
            to.append((at[m.start()][0], at[m.end() - 1][1]))
        k = m.end()
    return "".join([*out, s[k:]]), to + at[k:]


def _ocr_fold(s: str) -> str:
    for a, b in _OCR_PAIRS:
        s = s.replace(a, b)
    return s


def _one_off(a: str, b: str) -> bool:
    if a == b:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def load(path: Path) -> Identity:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RecordError("the client record can't be read") from None
    if not isinstance(data, dict):
        raise RecordError("the client record can't be read")
    return Identity(Record.from_dict(data))


def blank_tokens(text: str, code: str | None = None) -> str:
    return HELD_MARK.sub("x", (TOKEN if code is None else token_of(code)).sub("x", text))


__all__ = ["GENERIC", "KINDS", "Identity", "Person", "Record", "RecordError", "TOKEN", "blank_tokens", "fold", "load",
           "token_folded_of", "token_of"]
