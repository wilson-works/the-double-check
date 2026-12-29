from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.mask import plant as m2
from doublecheck.mask.pdfgen import text_pdf
from doublecheck.reader.privacy.identity import GENERIC, _MAILBOX_WORDS, fold

FIRST: Final = ("Dorrance", "Maribel", "Thaddeus", "Philippa", "Corwin", "Ysolde", "Barnaby", "Leocadia", "Ignatius",
                "Rosamund", "Evander", "Clementia", "Lysander", "Henrietta", "Osric", "Wilhelmina")
MIDDLE: Final = ("Quill", "Avery", "Juniper", "Marlowe", "Sterling", "Briar")
LAST: Final = ("Vantreese", "O'Shaunley-Pike", "Quarrington", "Ashcombe", "Draybourne", "Fennimore",
               "Halloway-Crisp", "Kettleby", "Marchbanks", "Pendergrass", "Thistlewood", "Wexcombe", "Yarborough")
BRAND: Final = ("Bluebird", "Cobaltine", "Marrowfield", "Quillstone", "Saffronby", "Thornbury", "Wrenhaven",
                "Larchmont", "Ospreyline", "Kestrelwick")
TAIL: Final = ("Kitchen Supply LLC", "Garden Design, Inc.", "Harbor Logistics LLC", "Copper Kettle Catering LLC",
               "Anesthesia Services, LLC", "Anesthesia Group, PLLC", "Nurse Anesthesia, Inc.",
               "Anesthesia Associates, P.C.", "Consulting LLC")
STREET: Final = ("Larkspur", "Old Quarry", "Wintergreen", "Fallowmere", "Brackenridge", "Hollyhock")
STREET_TYPE: Final = (("Street", "St"), ("Avenue", "Ave"), ("Road", "Rd"), ("Drive", "Dr"), ("Lane", "Ln"))
CITY: Final = ("Fernhollow", "Ambermere", "Quarrytown", "Westerlyn", "Duskbrook")
STATE: Final = (("IL", "Illinois"), ("MO", "Missouri"), ("IA", "Iowa"), ("WI", "Wisconsin"))
UNLISTED: Final = ("Rosalind Hetherby", "Caspian Whitlowe", "Imogen Starkweather", "Tobias Ringrose",
                   "Perpetua Sallowfield", "Ambrose Tillinghast")
PAYEES: Final = ("HOME DEPOT #4521", "SHELL OIL 57444", "AMAZON MKTPL PMTS", "CITY WATER DEPT", "GUSTO PAYROLL",
                 "WALGREENS #1123", "COSTCO WHSE #0412", "DELTA AIR LINES", "UNITED HEALTHCARE", "ADP TAX",
                 "VERIZON WIRELESS", "STATE FARM INS", "ANESTHESIA SUPPLY CO", "MEDICAL GROUP BILLING",
                 "IRS USATAXPYMT", "OFFICE DEPOT 2231")
FILLER: Final = ("Thank you for your business.", "Statement period November 2026", "Questions? Call the number on file.",
                 "Beginning balance", "Ending balance", "Page total", "Please keep for your records.")
CSV_DIALECTS: Final = (("comma", ",", "utf-8"), ("semicolon", ";", "utf-8-sig"), ("tab", "\t", "utf-16"),
                       ("pipe", "|", "cp1252"))
KINDS: Final = ("csv-comma", "csv-semicolon", "csv-tab", "csv-pipe", "xlsx", "txt", "pdf", "docx")


@dataclass
class Client:
    code: str
    record: dict[str, object]
    words: list[str]


@dataclass
class Piece:
    text: str
    item: str = ""
    form: str = ""
    where: str = "body"


@dataclass
class Doc:
    rows: list[list[list[Piece]]] = field(default_factory=list)


def _client(rng: random.Random, code: str) -> Client:
    brand = rng.choice(BRAND)
    first, last = rng.sample(FIRST, 2), rng.sample(LAST, 2)
    mid = rng.choice(MIDDLE)
    st_word, (st_type, _) = rng.choice(STREET), rng.choice(STREET_TYPE)
    state = rng.choice(STATE)
    dom = f"{brand.lower()}{rng.choice(('anes', 'crna', 'care'))}.example"
    area = rng.randint(201, 989)
    rec = {
        "code": code, "legal_name": f"{brand} {rng.choice(TAIL)}", "trade_names": [f"{brand} CRNA"],
        "people": [{"first": first[0], "middle": mid, "last": last[0]}, {"first": first[1], "last": last[1]}],
        "street": f"{rng.randint(100, 9899)} {rng.choice(('', 'North ', 'West '))}{st_word} {st_type}",
        "unit": f"Suite {rng.randint(100, 499)}", "city": rng.choice(CITY), "state": state[0],
        "zip": f"{rng.randint(10000, 99999)}",
        "phones": [f"({area}) 555-01{rng.randint(10, 99)}", f"{area}-555-01{rng.randint(10, 99)}"],
        "emails": [f"{first[0][0].lower()}{re.sub(r'[^a-z]', '', last[0].lower())}@{dom}",
                   f"{first[1].lower()}.{re.sub(r'[^a-z]', '', last[1].lower())}@gmail.com"],
        "website": f"www.{dom}",
    }
    words = {brand.lower(), *(f.lower() for f in first), *(re.sub(r"[^a-z]", "", w.lower()) for w in last),
             st_word.lower().split()[-1], str(rec["city"]).lower(), dom.split(".")[0]}
    for w in last:
        words |= {p for p in re.split(r"[^a-z]+", w.lower()) if len(p) >= 4}
    return Client(code, rec, sorted(words))


def new_client(rng: random.Random, code: str) -> Client:
    return _client(rng, code)


def _company(rng: random.Random, c: Client) -> Piece:
    legal = str(c.record["legal_name"])
    brand = legal.split()[0]
    forms = {
        "legal": legal, "upper_nopunct": re.sub(r"[.,]", "", legal).upper(),
        "no_suffix": re.sub(r",?\s*(LLC|PLLC|Inc\.|P\.C\.)$", "", legal),
        "abbrev": re.sub(r"Services", "Svcs", re.sub(r",?\s*(LLC|PLLC|Inc\.|P\.C\.)$", "", legal)).upper(),
        "glued": (brand + legal.split()[1]).upper(), "trade": str(c.record["trade_names"][0]),
        "memo": f"ACH CREDIT {brand.upper()} {legal.split()[1][:4].upper()} PPD",
        "vowel_dropped": re.sub(r"[AEIOUY]", "", brand.upper()) + " " + " ".join(legal.split()[1:]).upper(),
        "initials": "".join(w[0] for w in re.findall(r"[A-Za-z]+", legal) if w.lower() not in ("llc", "inc", "pllc", "p", "c")).upper()
                    + " LLC REIMB",
    }
    form = rng.choice(sorted(forms))
    return Piece(forms[form], "NAME", form)


def _owner(rng: random.Random, c: Client, split: bool = False) -> list[Piece]:
    i = rng.randrange(2)
    p = c.record["people"][i]
    first, last, mid = p["first"], p["last"], p.get("middle", "")
    mi = f" {mid[0]}." if mid else ""
    forms = {
        "full": f"{first}{mi} {last}", "upper": f"{first} {last}".upper(), "last_first": f"{last}, {first}",
        "initial": f"{first[0]}. {last}", "bank_last_first": f"{last} {first}".upper(),
        "zelle": f"ZELLE FROM {first}{mi} {last}".upper(), "cut": f"ZELLE FROM {first} {last[:5]}".upper(),
        "dear": f"Dear Mr. {last},", "lower": f"{first} {last}".lower(),
    }
    if split:
        return [Piece(first, "OWNER", "split_first"), Piece(last, "OWNER", "split_last")]
    form = rng.choice(sorted(forms))
    return [Piece(forms[form], "OWNER", form)]


def _addr(rng: random.Random, c: Client) -> Piece:
    r = c.record
    street = str(r["street"])
    words = street.split()
    short = " ".join([words[0], *(w[0] if w in ("North", "West") else w for w in words[1:-1]),
                      next(a for f, a in STREET_TYPE if f == words[-1])])
    unit = str(r["unit"]).split()[-1]
    state_full = next(f for a, f in STATE if a == r["state"])
    forms = {
        "street_full": f"{street}, {r['unit']}", "street_short": f"{short} Ste {unit}",
        "street_upper": f"{short.upper()}. #{unit}", "city_line": f"{r['city']}, {r['state']} {r['zip']}",
        "city_upper_zip4": f"{str(r['city']).upper()} {r['state']} {r['zip']}-{rng.randint(1000, 9999)}",
        "city_state_full": f"{r['city']}, {state_full}",
        "street_no_number": f"{' '.join(words[1:])}, {r['unit']}".upper(),
        "city_spaced": f"{str(r['city'])[:4]} {str(r['city'])[4:]} {r['state']} {r['zip']}".upper(),
    }
    form = rng.choice(sorted(forms))
    return Piece(forms[form], "ADDR", form)


def _phone(rng: random.Random, c: Client) -> Piece:
    d = re.sub(r"\D", "", rng.choice(c.record["phones"]))
    forms = {"paren": f"({d[:3]}) {d[3:6]}-{d[6:]}", "dash": f"{d[:3]}-{d[3:6]}-{d[6:]}",
             "dot": f"{d[:3]}.{d[3:6]}.{d[6:]}", "plus1": f"+1 {d[:3]} {d[3:6]} {d[6:]}", "bare": d,
             "spaces": f"{d[:3]} {d[3:6]} {d[6:]}"}
    form = rng.choice(sorted(forms))
    return Piece(forms[form], "PHONE", form)


def _email(rng: random.Random, c: Client) -> Piece:
    emails = c.record["emails"]
    dom = str(c.record["website"])[4:]
    forms = {"owner": emails[0], "personal": emails[1], "upper": str(emails[0]).upper(),
             "mailbox": f"billing@{dom}"}
    form = rng.choice(sorted(forms))
    return Piece(forms[form], "EMAIL", form)


def _web(rng: random.Random, c: Client) -> Piece:
    dom = str(c.record["website"])[4:]
    forms = {"www": f"www.{dom}", "https": f"https://{dom}/pay", "upper": dom.upper()}
    form = rng.choice(sorted(forms))
    return Piece(forms[form], "WEB", form)


def _hard(rng: random.Random, c: Client) -> Piece:
    last = str(c.record["people"][0]["last"])
    letters = re.sub(r"[^A-Za-z]", "", last)
    forms = {"misspelt": letters[:-2] + letters[-1], "spaced": " ".join(letters.upper())}
    form = rng.choice(sorted(forms))
    return Piece(forms[form], "HARD", form)


def _id(rng: random.Random, path: str) -> Piece:
    p = m2._make(rng, rng.choice(m2.TYPES), path, rng.choice(("clean", "messy")))
    return Piece(m2._line(rng, p), "ID", p.kind)


def _identity(rng: random.Random, c: Client) -> list[Piece]:
    return [*_owner(rng, c), rng.choice((_company, _addr, _phone, _email, _web))(rng, c)]


SHARED_FORMS: Final = {"ordinary_word": "kept", "city": "kept", "brand": "flag", "first_name": "flag",
                       "last_half": "flag", "last_name_shop": "flag", "name_part_business": "flag"}
_SHOPS: Final = ("DEPOT #33", "HOUSE INC", "THEATER TICKETS", "FLORAL", "BAKERY", "CREDIT CRD AUTOPAY", "HARDWARE",
                 "GROCERY", "CINEMA", "PARTS CO")


def _shared(rng: random.Random, c: Client) -> Piece | None:
    legal = [w for w in re.findall(r"[A-Za-z]+", str(c.record["legal_name"]))
             if fold(w) not in GENERIC and fold(w) not in ("llc", "inc")]
    p = rng.choice(c.record["people"])
    halves = [h for h in re.split(r"[-' ]", p["last"]) if len(h) >= 4]
    forms = {"brand": legal[0], "first_name": p["first"], "city": str(c.record["city"])}
    if len(legal) > 1:
        forms["ordinary_word"] = legal[1]
    if len(halves) > 1:
        forms["last_half"] = halves[-1]
    forms["last_name_shop"] = re.split(r"[-' ]", p["last"])[0]
    if len(legal) > 1:
        forms["name_part_business"] = f"{legal[0]} {legal[1]}"
    form = rng.choice(sorted(forms))
    return Piece(f"{forms[form].upper()} {rng.choice(_SHOPS)}", "SHARED", form)


def _doc(rng: random.Random, c: Client, path: str, hard: bool) -> Doc:
    doc = Doc()
    doc.rows.append([[_company(rng, c)]])
    doc.rows.append([[_addr(rng, c)], [_phone(rng, c)]])
    rows = rng.randint(8, 16)
    shared_at = rng.randrange(rows) if rng.random() < 0.4 else -1
    for n in range(rows):
        date = Piece(f"11/{n + 1:02d}/2026")
        amount = Piece(f"{rng.randint(1, 9999)}.{rng.randint(0, 99):02d}")
        choice = rng.randrange(6)
        if n == shared_at:
            doc.rows.append([[date], [_shared(rng, c)], [amount]])
            continue
        if choice == 0:
            memo = _identity(rng, c)
        elif choice == 1:
            memo = [_id(rng, path)]
        elif choice == 2:
            memo = [Piece(rng.choice(PAYEES), "PAYEE", "payee")]
        elif choice == 3:
            memo = [Piece(f"ZELLE TO {rng.choice(UNLISTED).upper()}", "UNLISTED", "memo")]
        elif choice == 4:
            memo = [Piece(rng.choice(PAYEES), "PAYEE", "payee"), Piece(rng.choice(FILLER))]
        else:
            memo = [rng.choice((_email, _web, _phone, _addr))(rng, c)]
        doc.rows.append([[date], memo, [amount]])
    first, last = _owner(rng, c, split=True)
    doc.rows.append([[first], [last], [Piece("owner")]])
    if hard:
        doc.rows.append([[Piece("Note:"), _hard(rng, c)]])
    doc.rows.append([[Piece(rng.choice(FILLER))]])
    return doc


def _cell_text(cell: list[Piece]) -> str:
    return " ".join(p.text for p in cell)


def _filler_text(doc: Doc, extra: list[Piece]) -> str:
    pieces = [p for row in doc.rows for cell in row for p in cell] + extra
    return "\n".join(p.text if not p.item or p.item in ("PAYEE",) else "|" for p in pieces)


def _clean(text: str, c: Client) -> bool:
    flat = re.sub(r"[^a-z]", "", fold(text))
    return not any(w in flat for w in c.words)


def _csv_bytes(doc: Doc, delim: str, enc: str) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delim, lineterminator="\r\n")
    for row in doc.rows:
        w.writerow([_cell_text(cell) for cell in row])
    return buf.getvalue().encode(enc)


def _xlsx_bytes(rng: random.Random, c: Client, doc: Doc, extra: list[Piece]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.comments import Comment

    wb = Workbook()
    ws = wb.active
    sheet = _owner(rng, c)[0]
    title = re.sub(r"[\[\]:*?/\\]", "", f"{sheet.text} 2026")[:31]
    ws.title = title
    extra.append(Piece(title, sheet.item, sheet.form, "sheet_name"))
    for row in doc.rows:
        ws.append([_cell_text(cell) for cell in row])
    ws.insert_rows(1)
    ws["A1"] = _cell_text([doc.rows[0][0][0]])
    ws.merge_cells("A1:C1")
    extra.append(Piece(ws["A1"].value, doc.rows[0][0][0].item, doc.rows[0][0][0].form, "merged"))
    note = _owner(rng, c)[0]
    ws["B3"].comment = Comment(f"Ask {note.text}", "Reviewer")
    extra.append(Piece(note.text, note.item, note.form, "comment"))
    head, foot = _company(rng, c), _phone(rng, c)
    ws.oddHeader.center.text = head.text
    ws.oddFooter.center.text = foot.text
    extra += [Piece(head.text, head.item, head.form, "header"), Piece(foot.text, foot.item, foot.form, "footer")]
    hidden = wb.create_sheet("Notes")
    hidden.sheet_state = "hidden"
    for piece in [*_identity(rng, c), _id(rng, "csv")]:
        hidden.append([piece.text])
        extra.append(Piece(piece.text, piece.item, piece.form, "hidden_sheet"))
    author = _owner(rng, c)[0]
    wb.properties.creator = author.text
    wb.properties.title = str(c.record["legal_name"])
    extra += [Piece(author.text, author.item, author.form, "property"),
              Piece(str(c.record["legal_name"]), "NAME", "legal", "property")]
    return fixed_xlsx(wb)


FIXED_TIME: Final = (2026, 11, 25, 0, 0, 0)


def fixed_xlsx(wb: object) -> bytes:
    import datetime

    when = datetime.datetime(*FIXED_TIME)
    wb.properties.created = when
    wb.properties.modified = when
    buf = io.BytesIO()
    wb.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2026-11-25T00:00:00Z", data)
            z.writestr(zipfile.ZipInfo(info.filename, FIXED_TIME), data)
    return out.getvalue()


def _lines(doc: Doc) -> list[str]:
    return ["   ".join(_cell_text(cell) for cell in row) for row in doc.rows]


def _pdf_bytes(rng: random.Random, c: Client, doc: Doc, extra: list[Piece]) -> bytes:
    import pypdf

    lines = _lines(doc)
    raw = text_pdf(["\n".join(lines[: len(lines) // 2]), "\n".join(lines[len(lines) // 2:])])
    reader = pypdf.PdfReader(io.BytesIO(raw))
    w = pypdf.PdfWriter(clone_from=reader)
    author = _owner(rng, c)[0]
    w.add_metadata({"/Author": author.text, "/Title": str(c.record["legal_name"])})
    extra += [Piece(author.text, author.item, author.form, "property"),
              Piece(str(c.record["legal_name"]), "NAME", "legal", "property")]
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _x(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _para(s: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{_x(s)}</w:t></w:r></w:p>'


_W: Final = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_R: Final = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def _docx_bytes(rng: random.Random, c: Client, doc: Doc, extra: list[Piece]) -> bytes:
    lines = _lines(doc)
    head, foot, note, author = _company(rng, c), _addr(rng, c), _owner(rng, c)[0], _owner(rng, c)[0]
    extra += [Piece(head.text, head.item, head.form, "header"), Piece(foot.text, foot.item, foot.form, "footer"),
              Piece(note.text, note.item, note.form, "comment"), Piece(author.text, author.item, author.form, "property")]
    table = "".join(
        "<w:tr>" + "".join(f"<w:tc>{_para(_cell_text(cell))}</w:tc>" for cell in row) + "</w:tr>"
        for row in doc.rows[2:6])
    body = "".join(_para(s) for s in lines[:2]) + f"<w:tbl>{table}</w:tbl>" + "".join(_para(s) for s in lines[6:])
    body = body.replace("<w:p><w:r>", '<w:p><w:commentRangeStart w:id="0"/><w:r>', 1)
    body = body.replace("</w:r></w:p>", '</w:r><w:commentRangeEnd w:id="0"/>'
                        '<w:r><w:commentReference w:id="0"/></w:r></w:p>', 1)
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
            'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
            'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main'
            '+xml"/><Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.wordprocessingml.header+xml"/><Override PartName="/word/footer1.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/><Override PartName="/word/'
            'comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-'
            'properties+xml"/></Types>'),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/officeDocument" Target="word/document.xml"/><Relationship Id="rId2" Type="http://'
            'schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/'
            'core.xml"/></Relationships>'),
        "word/_rels/document.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/header" Target="header1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.'
            'org/officeDocument/2006/relationships/footer" Target="footer1.xml"/><Relationship Id="rId3" Type="http:'
            '//schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
            '</Relationships>'),
        "word/document.xml": (
            f'<?xml version="1.0" encoding="UTF-8"?><w:document {_W} {_R}><w:body>{body}<w:sectPr>'
            '<w:headerReference w:type="default" r:id="rId1"/><w:footerReference w:type="default" r:id="rId2"/>'
            '</w:sectPr></w:body></w:document>'),
        "word/header1.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:hdr {_W}>{_para(head.text)}</w:hdr>',
        "word/footer1.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:ftr {_W}>{_para(foot.text)}</w:ftr>',
        "word/comments.xml": (f'<?xml version="1.0" encoding="UTF-8"?><w:comments {_W}><w:comment w:id="0" '
                              f'w:author="Reviewer">{_para("Ask " + note.text)}</w:comment></w:comments>'),
        "docProps/core.xml": (
            '<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/'
            'package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:creator>{_x(author.text)}</dc:creator><dc:title>{_x(str(c.record["legal_name"]))}</dc:title>'
            '</cp:coreProperties>'),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 11, 25, 0, 0, 0)), data)
    return buf.getvalue()


def _file_name(rng: random.Random, c: Client, kind: str, i: int, extra: list[Piece]) -> str:
    ext = {"xlsx": "xlsx", "txt": "txt", "pdf": "pdf", "docx": "docx", "xls": "xls"}.get(kind, "csv")
    if rng.random() < 0.5:
        brand = str(c.record["legal_name"]).split()[0]
        owner = str(c.record["people"][0]["last"])
        stem = rng.choice((f"{brand} Anesthesia - Nov statement", f"{owner} 2026 statement", f"{brand} CRNA bank"))
        extra.append(Piece(stem, "NAME" if stem.startswith(brand) else "OWNER", "file_name", "file_name"))
    else:
        stem = f"statement-{i:03d}"
    folder = ""
    if rng.random() < 0.33:
        folder = f"{c.record['trade_names'][0]}/"
        extra.append(Piece(folder[:-1], "NAME", "trade", "folder_name"))
    return f"{folder}{kind}-{stem} {i:02d}.{ext}"


def _xls_bytes(rng: random.Random, c: Client, doc: Doc, extra: list[Piece]) -> bytes:
    import xlwt

    wb = xlwt.Workbook()
    sheet = _owner(rng, c)[0]
    title = re.sub(r"[\[\]:*?/\']", "", f"{sheet.text} 2026")[:31]
    extra.append(Piece(title, sheet.item, sheet.form, "sheet_name"))
    ws = wb.add_sheet(title)
    for r, row in enumerate(doc.rows):
        for col, cell in enumerate(row):
            ws.write(r, col, _cell_text(cell))
    hidden = wb.add_sheet("Notes")
    hidden.visibility = 1
    for r, piece in enumerate([*_identity(rng, c), _id(rng, "csv")]):
        hidden.write(r, 0, piece.text)
        extra.append(Piece(piece.text, piece.item, piece.form, "hidden_sheet"))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def plant(seed: int, out: Path, clients: int = 2, per_kind: int = 3, xls: bool = False) -> dict[str, object]:
    out = Path(out)
    if (out / "files").exists() and any((out / "files").rglob("*")):
        raise FileExistsError("the plant folder must be absent or empty")
    rng = random.Random(seed)
    key: list[list[str]] = []
    codes = sorted(rng.sample(range(1, 10), clients))
    for n in codes:
        c = _client(rng, f"C{n:02d}")
        (out / "records").mkdir(parents=True, exist_ok=True)
        (out / "records" / f"{c.code}.json").write_text(json.dumps(c.record, indent=1), encoding="utf-8")
        i = 0
        for kind in (*KINDS, *(("xls",) if xls else ())):
            for _ in range(per_kind):
                i += 1
                while True:
                    extra: list[Piece] = []
                    doc = _doc(rng, c, "csv" if kind.startswith("csv") or kind == "xlsx" else "pdf", hard=rng.random() < 0.25)
                    name = _file_name(rng, c, kind, i, extra)
                    if kind.startswith("csv"):
                        _, delim, enc = next(d for d in CSV_DIALECTS if f"csv-{d[0]}" == kind)
                        data = _csv_bytes(doc, delim, enc)
                    elif kind == "xlsx":
                        data = _xlsx_bytes(rng, c, doc, extra)
                    elif kind == "txt":
                        data = "\n".join(_lines(doc)).encode("utf-8")
                    elif kind == "xls":
                        data = _xls_bytes(rng, c, doc, extra)
                    elif kind == "pdf":
                        data = _pdf_bytes(rng, c, doc, extra)
                    else:
                        data = _docx_bytes(rng, c, doc, extra)
                    if _clean(_filler_text(doc, []), c):
                        break
                target = out / "files" / c.code / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                sha = hashlib.sha256(data).hexdigest()
                pieces = [p for row in doc.rows for cell in row for p in cell if p.item] + extra
                for p in pieces:
                    key.append([c.code, f"{c.code}/{name}", sha, kind, p.where, p.item, p.form, p.text])
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(
        [["code", "file", "sha256", "kind", "where", "item", "form", "written"], *key])
    (out / "key.csv").write_text(buf.getvalue(), encoding="utf-8", newline="")
    by_item: dict[str, int] = {}
    for row in key:
        by_item[row[5]] = by_item.get(row[5], 0) + 1
    files = len({row[1] for row in key})
    return {"clients": len(codes), "files": files, "plants": len(key), "by_item": dict(sorted(by_item.items()))}


__all__ = ["KINDS", "new_client", "plant"]
_ = GENERIC, _MAILBOX_WORDS
