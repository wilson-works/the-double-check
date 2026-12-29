from __future__ import annotations

import io

from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

_W, _H = 612, 792


def _n(name: str) -> NameObject:
    return NameObject(name)


def _escape(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _bytes(writer: PdfWriter) -> bytes:
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def text_pdf(
    pages: list[str],
    *,
    encrypt: bool = False,
    attachment: bool = False,
    javascript: bool = False,
    form: bool = False,
) -> bytes:
    w = PdfWriter()
    font = w._add_object(
        DictionaryObject(
            {
                _n("/Type"): _n("/Font"),
                _n("/Subtype"): _n("/Type1"),
                _n("/BaseFont"): _n("/Helvetica"),
                _n("/Encoding"): _n("/WinAnsiEncoding"),
            }
        )
    )
    for text in pages:
        page = w.add_blank_page(_W, _H)
        ops = ["BT", "/F1 10 Tf", "12 TL", f"40 {_H - 40} Td"]
        ops += [f"({_escape(line)}) Tj T*" for line in text.split("\n")]
        ops.append("ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("cp1252", errors="replace"))
        page[_n("/Contents")] = w._add_object(stream)
        page[_n("/Resources")] = DictionaryObject({_n("/Font"): DictionaryObject({_n("/F1"): font})})
    if attachment:
        w.add_attachment("note.txt", b"an attached note")
    if javascript:
        w.add_js("app.alert('hello');")
    if form:
        field = w._add_object(
            DictionaryObject(
                {
                    _n("/Type"): _n("/Annot"),
                    _n("/Subtype"): _n("/Widget"),
                    _n("/FT"): _n("/Tx"),
                    _n("/T"): TextStringObject("field1"),
                    _n("/Rect"): ArrayObject([NumberObject(40), NumberObject(40), NumberObject(200), NumberObject(60)]),
                }
            )
        )
        w.pages[0][_n("/Annots")] = ArrayObject([field])
        w._root_object[_n("/AcroForm")] = DictionaryObject({_n("/Fields"): ArrayObject([field])})
    if encrypt:
        w.encrypt(user_password="", owner_password="owner", algorithm="RC4-128")
    return _bytes(w)


def image_pdf(pages: int = 1, pixels: list[bytes] | None = None, width: int = 64, height: int = 64) -> bytes:
    w = PdfWriter()
    for i in range(pages):
        data = pixels[i] if pixels else bytes((x * 7 + i) % 256 for x in range(width * height))
        raw = DecodedStreamObject()
        raw.set_data(data)
        raw.update(
            {
                _n("/Type"): _n("/XObject"),
                _n("/Subtype"): _n("/Image"),
                _n("/Width"): NumberObject(width),
                _n("/Height"): NumberObject(height),
                _n("/ColorSpace"): _n("/DeviceGray"),
                _n("/BitsPerComponent"): NumberObject(8),
            }
        )
        image = w._add_object(raw.flate_encode())
        page = w.add_blank_page(_W, _H)
        content = DecodedStreamObject()
        content.set_data(f"q {_W} 0 0 {_H} 0 0 cm /Im1 Do Q".encode())
        page[_n("/Contents")] = w._add_object(content)
        page[_n("/Resources")] = DictionaryObject({_n("/XObject"): DictionaryObject({_n("/Im1"): image})})
    return _bytes(w)


def render(text: str, dpi: int = 300) -> tuple[bytes, int, int]:
    from PIL import Image, ImageDraw, ImageFont

    width, height = round(8.5 * dpi), round(11 * dpi)
    img = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=round(42 * dpi / 300))
    for i, line in enumerate(text.split("\n")):
        draw.text((dpi // 2, dpi // 2 + i * round(75 * dpi / 300)), line, fill=0, font=font)
    return img.tobytes(), width, height


def scan_pdf(pages: list[str], dpi: int = 300, text_layer: str | None = None) -> bytes:
    w = PdfWriter()
    font = w._add_object(
        DictionaryObject(
            {
                _n("/Type"): _n("/Font"),
                _n("/Subtype"): _n("/Type1"),
                _n("/BaseFont"): _n("/Helvetica"),
                _n("/Encoding"): _n("/WinAnsiEncoding"),
            }
        )
    )
    for text in pages:
        data, width, height = render(text, dpi)
        raw = DecodedStreamObject()
        raw.set_data(data)
        raw.update(
            {
                _n("/Type"): _n("/XObject"),
                _n("/Subtype"): _n("/Image"),
                _n("/Width"): NumberObject(width),
                _n("/Height"): NumberObject(height),
                _n("/ColorSpace"): _n("/DeviceGray"),
                _n("/BitsPerComponent"): NumberObject(8),
            }
        )
        image = w._add_object(raw.flate_encode())
        page = w.add_blank_page(_W, _H)
        ops = [f"q {_W} 0 0 {_H} 0 0 cm /Im1 Do Q"]
        if text_layer is not None:
            ops += ["BT", "/F1 10 Tf", f"40 {_H - 40} Td", f"({_escape(text_layer)}) Tj", "ET"]
        content = DecodedStreamObject()
        content.set_data("\n".join(ops).encode("cp1252", errors="replace"))
        page[_n("/Contents")] = w._add_object(content)
        page[_n("/Resources")] = DictionaryObject(
            {_n("/XObject"): DictionaryObject({_n("/Im1"): image}), _n("/Font"): DictionaryObject({_n("/F1"): font})}
        )
    return _bytes(w)


__all__ = ["image_pdf", "render", "scan_pdf", "text_pdf"]
