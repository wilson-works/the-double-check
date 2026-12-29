from __future__ import annotations

import io
import unicodedata
import zipfile
from collections import Counter
from typing import Final

from doublecheck.reader import rawscan
from doublecheck.reader.limits import check_zip, no_doctype
from doublecheck.reader.model import Read, Refusal, grid_part, lines_part, refuse

MIN_PAGE_CHARS: Final = 20
MIN_PICTURE_SIDE: Final = 32
MAX_PIXELS: Final = 80_000_000
_ACTIVE_KEYS: Final = frozenset({"/JS", "/JavaScript", "/EmbeddedFiles", "/AcroForm", "/Launch", "/RichMedia",
                                 "/XFA"})


def _active(reader: object) -> bool:
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

    seen: set[tuple[int, int]] = set()
    stack: list[object] = [reader.trailer]
    while stack:
        obj = stack.pop()
        if isinstance(obj, IndirectObject):
            if (obj.idnum, obj.generation) in seen:
                continue
            seen.add((obj.idnum, obj.generation))
            obj = obj.get_object()
        if isinstance(obj, DictionaryObject):
            for k, v in obj.items():
                if k in _ACTIVE_KEYS:
                    return True
                stack.append(v)
        elif isinstance(obj, ArrayObject):
            stack.extend(obj)
    return False


def _odd(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    odd = sum(1 for c in chars if c == "�" or unicodedata.category(c) in ("Co", "Cc", "Cs"))
    return bool(chars) and odd > 0.3 * len(chars)


def _png(img: object) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _pictures(page: object) -> list[tuple[bytes, int | None]]:
    out: list[tuple[bytes, int | None]] = []
    width_pt = float(page.mediabox.width)
    for image in page.images:
        img = image.image
        if img is None:
            continue
        w, h = img.size
        if w * h > MAX_PIXELS:
            raise refuse("I5")
        if min(w, h) < MIN_PICTURE_SIDE:
            continue
        dpi = round(w / (width_pt / 72)) if width_pt else None
        out.append((_png(img), dpi))
    return out


DRAWN_DPI: Final = 300
DRAWN_MAX_SIDE: Final = 4400


def _drawn(raw: bytes, number: int) -> tuple[bytes, int] | None:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(raw)
        try:
            page = pdf[number - 1]
            width, height = page.get_size()
            scale = min(DRAWN_DPI / 72, DRAWN_MAX_SIDE / max(width, height))
            image = page.render(scale=scale).to_pil().convert("RGB")
        finally:
            pdf.close()
    except Exception:
        raise refuse("I9") from None
    if image.convert("L").getextrema()[0] >= 255:
        return None
    return _png(image), round(scale * 72)


def _try_drawn(raw: bytes, number: int, notes: Counter[str]) -> tuple[tuple[bytes, int] | None, bool]:
    try:
        return _drawn(raw, number), False
    except Refusal as why:
        if why.code != "I9":
            raise
        notes[f"page_{number}_could_not_be_drawn"] = 1
        return None, True


def read_pdf(raw: bytes) -> Read:
    import pypdf

    pypdf.overwrite_configuration(jbig2dec_binary=None)
    try:
        reader = pypdf.PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise refuse("I3")
        if _active(reader):
            raise refuse("I6")
        pages = list(reader.pages)
    except pypdf.errors.PdfReadError:
        raise refuse("I9") from None
    if not pages:
        raise refuse("I9")
    notes: Counter[str] = Counter()
    read = Read("pdf", notes=notes)
    for p, page in enumerate(pages, start=1):
        broken = False
        try:
            text = page.extract_text() or ""
        except (pypdf.errors.PdfReadError, ValueError, OSError, KeyError, TypeError, AttributeError):
            text, broken = "", True
        try:
            pictures = _pictures(page)
        except (pypdf.errors.PdfReadError, ValueError, OSError, KeyError, TypeError, AttributeError):
            pictures, broken = [], True
        odd = bool(text.strip()) and _odd(text)
        typed = len("".join(text.split())) >= MIN_PAGE_CHARS and not odd
        if typed:
            read.parts.append(lines_part(f"p{p}", f"p{p}", text.split("\n"), notes, read.flags, read.tally))
            for line, sizes in rawscan.broken_joins(text):
                read.flags.append(("unread_money", f"p{p}", line, 0))
                read.tally.append(sizes[-1])
                notes["numbers_broken_over_a_line_flagged"] += 1
            read.raw_texts.append((text, "us"))
            notes["typed_pages"] += 1
        elif not pictures or odd or broken:
            drawn, failed = _try_drawn(raw, p, notes)
            if failed:
                continue
            if drawn is None:
                notes["empty_pages"] += 1
                continue
            pictures = [drawn, *pictures] if broken and not odd else [drawn]
            notes["pages_drawn_for_the_scan_reader"] += 1
        for k, (png, dpi) in enumerate(pictures, start=1):
            read.scan_pages.append((p, png, dpi, k if len(pictures) > 1 else 0))
        if typed and broken:
            drawn, failed = _try_drawn(raw, p, notes)
            if drawn is not None:
                read.scan_pages.append((p, drawn[0], drawn[1], 0))
                notes["pages_drawn_for_the_scan_reader"] += 1
        if typed:
            notes["pictures_on_typed_pages_queued"] += len(pictures)
        else:
            notes["picture_pages_queued"] += 1
        if len(pictures) > 1:
            notes["pages_held_as_several_pictures"] += 1
            notes["pictures_queued_from_multi_picture_pages"] += len(pictures)
    if not read.scan_pages and not any(part.rows for part in read.parts):
        for p in range(1, len(pages) + 1):
            drawn, _failed = _try_drawn(raw, p, notes)
            if drawn is not None:
                read.scan_pages.append((p, drawn[0], drawn[1], 0))
                notes["pages_drawn_by_the_catch_all"] += 1
    return read


_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _wtext(el: object, w: str) -> str:
    out: list[str] = []

    def walk(node: object) -> None:
        tag = node.tag
        if tag in (_MC_FALLBACK, f"{w}moveFrom"):
            return
        if tag == f"{w}t" and node.text:
            out.append(node.text)
        elif tag == f"{w}tab":
            out.append("\t")
        elif tag in (f"{w}br", f"{w}cr"):
            out.append(" ")
        for child in node:
            walk(child)
        if tag == f"{w}p" and out and not out[-1].endswith(" "):
            out.append(" ")

    walk(el)
    return "".join(out).rstrip()


def _hidden(el: object, w: str) -> bool:
    for run in el.iter(f"{w}r"):
        vanish = run.find(f"{w}rPr/{w}vanish")
        if vanish is not None and vanish.get(f"{w}val", "true") not in ("0", "false") and run.find(f"{w}t") is not None:
            return True
    return False


def _story(root: object, w: str, label: str, read: Read, notes: Counter[str]) -> None:
    paras: list[str] = []
    hidden: set[int] = set()
    for child in _flatten(root, w):
        if child.tag == f"{w}p":
            paras.append(_wtext(child, w))
            read.raw_texts.append((paras[-1], "us"))
            if _hidden(child, w):
                hidden.add(len(paras))
                notes["hidden_text_read_and_marked"] += 1
        elif child.tag == f"{w}tbl":
            n = sum(1 for p in read.parts if p.kind == "table") + 1
            trs = child.findall(f"{w}tr")
            rows = [[_wtext(tc, w) for tc in tr.findall(f"{w}tc")] for tr in trs]
            for row in rows:
                read.raw_texts.extend((c, "us") for c in row)
            hidden_rows = {i for i, tr in enumerate(trs, start=1) if _hidden(tr, w)}
            notes["hidden_text_read_and_marked"] += len(hidden_rows)
            read.parts.append(grid_part(f"t{n}", "table", f"t{n}", rows, hidden_rows=hidden_rows, notes=notes,
                                        flags=read.flags, tally=read.tally))
    read.parts.append(lines_part(label, label, paras, notes, read.flags, read.tally, hidden_lines=hidden))


_STORIES = (("word/header", "h"), ("word/footer", "f"), ("word/footnotes", "n"), ("word/endnotes", "e"))


def read_docx(raw: bytes) -> Read:
    import re

    from defusedxml import DefusedXmlException
    from defusedxml.ElementTree import ParseError, fromstring

    notes: Counter[str] = Counter()
    read = Read("docx", notes=notes)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            check_zip(z)
            names = z.namelist()
            for n in names:
                no_doctype(z.read(n))

            def parse(name: str) -> object:
                return fromstring(z.read(name), forbid_dtd=True, forbid_entities=True, forbid_external=True)

            w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            body = parse("word/document.xml").find(f"{w}body")
            if body is None:
                raise refuse("I9")
            raw: list[tuple[str, str]] = _raw_paragraphs(body, w)
            _story(body, w, "body", read, notes)
            body_part = read.parts.pop()
            read.parts.insert(0, body_part)
            for prefix, letter in _STORIES:
                found = sorted((n for n in names if re.fullmatch(re.escape(prefix) + r"\d*\.xml", n)),
                               key=lambda n: (len(n), n))
                for k, n in enumerate(found, start=1):
                    root = parse(n)
                    raw += _raw_paragraphs(root, w)
                    _story(root, w, f"{letter}{k}", read, notes)
                    notes[{"h": "headers_read", "f": "footers_read", "n": "footnotes_read", "e": "endnotes_read"}[letter]] += 1
            read.raw_texts = raw
            if "word/comments.xml" in names:
                notes["comments_not_carried"] += 1
            if any(n.startswith("docProps/") for n in names):
                notes["document_properties_not_carried"] += 1
            if any(n.startswith("word/media/") for n in names):
                notes["pictures_in_document_not_read"] += 1
    except (KeyError, ParseError, DefusedXmlException, zipfile.BadZipFile):
        raise refuse("I9") from None
    return read


def _raw_paragraphs(root: object, w: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def walk(node: object, buf: list[str] | None) -> None:
        tag = node.tag
        if tag in (_MC_FALLBACK, f"{w}moveFrom", f"{w}del"):
            return
        if tag == f"{w}p":
            mine: list[str] = []
            for child in node:
                walk(child, mine)
            out.append(("".join(mine), "us"))
            return
        if tag == f"{w}t" and buf is not None and node.text:
            buf.append(node.text)
        elif tag == f"{w}tab" and buf is not None:
            buf.append("\t")
        for child in node:
            walk(child, buf)

    walk(root, None)
    return out


def _flatten(body: object, w: str):
    for child in body:
        if child.tag == f"{w}sdt":
            content = child.find(f"{w}sdtContent")
            if content is not None:
                yield from _flatten(content, w)
        elif child.tag in (f"{w}footnote", f"{w}endnote", f"{w}moveTo", f"{w}ins", f"{w}customXml",
                           f"{w}smartTag"):
            yield from _flatten(child, w)
        elif child.tag in (f"{w}moveFrom", f"{w}del", _MC_FALLBACK):
            continue
        elif child.tag in (f"{w}p", f"{w}tbl", f"{w}sectPr", f"{w}bookmarkStart", f"{w}bookmarkEnd",
                           f"{w}proofErr", f"{w}permStart", f"{w}permEnd"):
            yield child
        else:
            yield from _flatten(child, w)


def read_picture(raw: bytes) -> Read:
    from PIL import Image

    read = Read("picture")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        img = Image.open(io.BytesIO(raw))
        frames = getattr(img, "n_frames", 1)
        for f in range(frames):
            img.seek(f)
            w, h = img.size
            if w * h > MAX_PIXELS:
                raise refuse("I5")
            frame = img.copy()
            dpi = img.info.get("dpi")
            read.scan_pages.append((f + 1, _png(frame), round(float(dpi[0])) if dpi else None, 0))
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise refuse("I5") from None
    except (OSError, ValueError, SyntaxError):
        raise refuse("I9") from None
    read.notes["picture_pages_queued"] += len(read.scan_pages)
    return read


__all__ = ["read_docx", "read_pdf", "read_picture"]
