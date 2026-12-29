from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import logging
import multiprocessing
import os
import re
import zipfile
import time
import unicodedata
import warnings
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.mask.ocr import OcrRefusal, image_text, load, scan_page
from doublecheck.mask.rules import mask_parts, mask_rows, mask_text, rescan, rescan_rows

logging.getLogger("pypdf").addHandler(logging.NullHandler())
logging.getLogger("pypdf").propagate = False

_XLSX_MAGIC: Final = b"PK\x03\x04"
_PDF_MAGIC: Final = b"%PDF"
_OLE_MAGIC: Final = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_IMAGE_EXT: Final = frozenset(
    {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".heic", ".webp"}
)
MAX_BYTES: Final = 100 * 1024 * 1024
MAX_XLSX_UNPACKED: Final = 400 * 1024 * 1024
MAX_XLSX_RATIO: Final = 200
MAX_XLSX_CELLS: Final = 5_000_000
MAX_XLSX_ROW: Final = 1_048_576
_ROW_NUMBER: Final = re.compile(rb"<(?:\w+:)?row\b[^>]*?\sr=\"(\d+)\"")
_CELL_VALUE: Final = re.compile(rb"<(?:\w+:)?(?:v>[^<]|is>)")
TIME_CAP_S: Final = 120.0
MIN_PAGE_CHARS: Final = 20
_UNREADABLE_SHARE: Final = 0.10

_ACTIVE_KEYS: Final = frozenset(
    {"/JS", "/JavaScript", "/EmbeddedFiles", "/EmbeddedFile", "/XFA", "/RichMediaContent", "/FT"}
)
_ACTIVE_NAMES: Final = frozenset(
    {"/JavaScript", "/Launch", "/FileAttachment", "/EmbeddedFile", "/RichMedia", "/Widget"}
)
_MICR_GLYPH: Final = re.compile("[⑆-⑉]")
_MICR_LINE: Final = re.compile(r"(?:^|\s)[AT:]\d{9}[AT:]", re.M)
_BAD_NAME: Final = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class Refused(Exception):

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code} {why}")
        self.code = code
        self.why = why


@dataclass
class Gated:
    kind: str
    units: int = 0
    outputs: list[tuple[str, bytes]] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    pages: list[str] = field(default_factory=list)


def _paged(pages: list[str]) -> str:
    return "".join(f"[page {i}]\n{page}\n" for i, page in enumerate(pages, start=1))


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    head = raw[:4096]
    if head.count(b"\x00") > len(head) // 4:
        even_nul = head[0::2].count(b"\x00") > head[1::2].count(b"\x00")
        return raw.decode("utf-16-be" if even_nul else "utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _text_of(raw: bytes) -> str:
    if raw.startswith((_PDF_MAGIC, _XLSX_MAGIC, _OLE_MAGIC)):
        raise Refused("R8", "type_mismatch")
    text = _decode(raw)
    if "\x00" in text:
        raise Refused("R8", "binary")
    return text


def _micr(text: str) -> None:
    if _MICR_GLYPH.search(text) or _MICR_LINE.search(text):
        raise Refused("R4", "micr")


def _cell(value: object) -> str:
    if isinstance(value, float):
        if value.is_integer():
            value = int(value)
        elif abs(value * 100 - round(value * 100)) < 1e-6:
            value = f"{value:.2f}"
    return "" if value is None else str(value)


def _csv_bytes(rows: list[list[str]], newline: str) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator=newline).writerows(rows)
    return buf.getvalue().encode("utf-8")


def _active(reader: object) -> bool:
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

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
                if k in _ACTIVE_KEYS or (isinstance(v, NameObject) and v in _ACTIVE_NAMES):
                    return True
                stack.append(v)
        elif isinstance(obj, ArrayObject):
            stack.extend(obj)
    return False


def _unreadable(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    odd = sum(1 for c in chars if c == "�" or unicodedata.category(c) in ("Co", "Cc", "Cs"))
    return bool(chars) and odd > _UNREADABLE_SHARE * len(chars)


def _ocr(step, page: object, reader: object):
    try:
        return step(page, reader, MIN_PAGE_CHARS)
    except OcrRefusal as r:
        raise Refused(r.code, r.why) from None


def _pdf(raw: bytes, ocr: object | None = None) -> Gated:
    import pypdf

    pypdf.overwrite_configuration(jbig2dec_binary=None)

    if _PDF_MAGIC not in raw[:1024]:
        raise Refused("R8", "not_pdf")
    reader = pypdf.PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        raise Refused("R7", "encrypted")
    if _active(reader):
        raise Refused("R7", "active_content")
    if not reader.pages:
        raise Refused("R1", "no_pages")
    pages = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if len("".join(text.split())) < MIN_PAGE_CHARS or _unreadable(text):
            if ocr is None or _unreadable(text):
                raise Refused("R1", "no_text")
            text = _ocr(scan_page, page, ocr)
        elif ocr is not None:
            _ocr(image_text, page, ocr)
        _micr(text)
        pages.append(text)
    masked, counts = mask_parts(pages, "\n", whole_across=True)
    return Gated("pdf", len(pages), [(".txt", _paged(masked).encode("utf-8"))], counts, masked)


def _txt(raw: bytes) -> Gated:
    text = _text_of(raw)
    _micr(text)
    masked, counts = mask_text(text)
    return Gated("txt", 1, [(".txt", masked.encode("utf-8"))], counts)


def _csv(raw: bytes) -> Gated:
    text = _text_of(raw)
    _micr(text)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    masked, counts = mask_rows(rows)
    newline = "\r\n" if "\r\n" in text else "\n"
    return Gated("csv", len(rows), [(".csv", _csv_bytes(masked, newline))], counts)


def _xlsx(raw: bytes) -> Gated:
    if raw.startswith(_OLE_MAGIC):
        raise Refused("R7", "encrypted")
    if not raw.startswith(_XLSX_MAGIC):
        raise Refused("R8", "not_xlsx")
    from openpyxl import load_workbook

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        parts = z.infolist()
        unpacked = sum(i.file_size for i in parts)
        if unpacked > MAX_XLSX_UNPACKED or any(i.file_size > MAX_XLSX_RATIO * max(i.compress_size, 1) for i in parts):
            raise Refused("R8", "too_large")
        held: dict[str, int] = {}
        for part in parts:
            if part.filename.startswith("xl/worksheets/") and part.filename.endswith(".xml"):
                xml = z.read(part)
                if any(int(r) > MAX_XLSX_ROW for r in _ROW_NUMBER.findall(xml)):
                    raise Refused("R8", "too_large")
                held[part.filename] = sum(1 for _ in _CELL_VALUE.finditer(xml))
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        gated = Gated("xlsx")
        used: set[str] = set()
        cells = 0
        for i, sheet in enumerate(book.worksheets, start=1):
            sheet.reset_dimensions()
            rows: list[list[str]] = []
            read = 0
            counted = 0
            for r, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                cells += max(len(row), 1)
                counted += max(len(row), 1)
                if cells > MAX_XLSX_CELLS or r > MAX_XLSX_ROW:
                    raise Refused("R8", "too_large")
                read += sum(1 for v in row if v is not None)
                rows.append([_cell(v) for v in row])
            part_name = str(getattr(sheet, "_worksheet_path", "")).lstrip("/")
            if part_name not in held or read < held[part_name]:
                raise Refused("R8", "unread")
            width = max((len(row) for row in rows), default=0)
            cells += len(rows) * max(width, 1) - counted
            if cells > MAX_XLSX_CELLS:
                raise Refused("R8", "too_large")
            rows = [row + [""] * (width - len(row)) for row in rows]
            _micr("\n".join(c for row in rows for c in row))
            masked, n = mask_rows(rows)
            name = _BAD_NAME.sub("_", mask_text(sheet.title)[0])
            if name.lower() in used:
                k = i
                while f"{name}-{_letters(k)}".lower() in used:
                    k += 1
                name = f"{name}-{_letters(k)}"
            used.add(name.lower())
            gated.outputs.append((f"-{name}.csv", _csv_bytes(masked, "\r\n")))
            gated.counts.update(n)
            gated.units += 1
        return gated
    finally:
        book.close()


def _letters(n: int) -> str:
    out = ""
    while n > 0:
        n, rest = divmod(n - 1, 26)
        out = chr(ord("a") + rest) + out
    return out


_KINDS: Final = {".pdf": "pdf", ".csv": "csv", ".txt": "txt", ".xlsx": "xlsx"}


def _kind(name: str) -> str:
    ext = Path(name).suffix.lower()
    return _KINDS.get(ext) or ("image" if ext in _IMAGE_EXT else "other")


def _read(name: str, raw: bytes, ocr: object | None = None) -> Gated:
    ext = Path(name).suffix.lower()
    if not raw:
        raise Refused("R8", "empty")
    if len(raw) > MAX_BYTES:
        raise Refused("R8", "too_large")
    if ext == ".pdf":
        return _pdf(raw, ocr)
    if ext == ".csv":
        return _csv(raw)
    if ext == ".txt":
        return _txt(raw)
    if ext == ".xlsx":
        return _xlsx(raw)
    if ext in _IMAGE_EXT:
        raise Refused("R1", "image")
    raise Refused("R8", "unsupported")


def _survivors(gated: Gated, suffix: str, data: bytes) -> int:
    text = data.decode("utf-8")
    if suffix.endswith(".csv"):
        return rescan_rows(list(csv.reader(io.StringIO(text, newline=""))))
    if gated.pages:
        if text != _paged(gated.pages):
            return 1
        return sum(rescan(page) for page in gated.pages)
    return rescan(text)


def _name(rel: str) -> tuple[str | None, str]:
    src_name = mask_text(rel)[0]
    stem = _BAD_NAME.sub("_", Path(src_name.rsplit("/", 1)[-1]).stem)
    return (None if rescan(src_name) or rescan(stem) else src_name), stem


def _work(
    rel: str, stem: str, raw: bytes, ocr_models: str | None = None, identity: object | None = None
) -> tuple[str | None, object]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            started = time.monotonic()
            gated = _read(rel, raw, None if ocr_models is None else load(ocr_models))
            if any(rescan(stem + suffix) or _survivors(gated, suffix, data) for suffix, data in gated.outputs):
                raise Refused("R6", "rescan")
            if identity is not None:
                identity.apply(gated)
            if time.monotonic() - started > TIME_CAP_S:
                raise Refused("R8", "time_cap")
            return None, gated
        except Refused as r:
            return r.code, r.why
        except Exception:
            return "R8", "error"


NO_SOCKETS_ENV: Final = "DOUBLE_CHECK_GATE_NO_SOCKETS"


def _worker_start() -> None:
    if os.environ.get(NO_SOCKETS_ENV) == "1":
        from doublecheck.reader.privacy.netproof import block_for_good

        block_for_good()


class _Worker:

    def __init__(self) -> None:
        self._ctx = multiprocessing.get_context("spawn")
        self._pool: object | None = None

    def __call__(
        self, rel: str, stem: str, raw: bytes, ocr_models: str | None = None, identity: object | None = None
    ) -> tuple[str | None, object]:
        if self._pool is None:
            self._pool = self._ctx.Pool(1, initializer=_worker_start)
        job = self._pool.apply_async(_work, (rel, stem, raw, ocr_models, identity))
        try:
            return job.get(TIME_CAP_S)
        except multiprocessing.TimeoutError:
            self.close(stop=True)
            return "R8", "time_cap"

    def close(self, stop: bool = False) -> None:
        if self._pool is not None:
            getattr(self._pool, "terminate" if stop else "close")()
            self._pool.join()
            self._pool = None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _link(p: Path) -> bool:
    return p.is_symlink() or os.path.isjunction(p)


def files_under(in_dir: Path, skip: Path | None = None) -> list[tuple[Path, bool]]:
    in_dir = Path(in_dir)
    root = in_dir.resolve()
    found: list[tuple[Path, bool]] = []
    for here, dirs, names in os.walk(in_dir, followlinks=False):
        base = Path(here)
        keep = []
        for d in sorted(dirs):
            sub = base / d
            if _link(sub):
                found.append((sub, True))
            elif skip is None or sub.resolve() != skip:
                keep.append(d)
        dirs[:] = keep
        for f in names:
            path = base / f
            link = _link(path) or not path.resolve().is_relative_to(root) or path.stat().st_nlink > 1
            found.append((path, link))
    return sorted(found, key=lambda e: e[0].relative_to(in_dir).as_posix())


def ledger_path(outbox: Path) -> Path:
    outbox = Path(outbox)
    return outbox.parent / f"{outbox.name}.ledger.json"


def run(
    in_dir: Path, outbox: Path, *, isolate: bool = False, tripwire: object | None = None, ocr_models: Path | None = None,
    identity: object | None = None,
) -> dict[str, object]:
    in_dir, outbox = Path(in_dir), Path(outbox)
    if not in_dir.is_dir():
        raise ValueError("the input must be a folder")
    if _link(outbox) or _link(ledger_path(outbox)):
        raise FileExistsError("the outbox and its ledger must not be links")
    if outbox.exists() and any(outbox.iterdir()):
        raise FileExistsError("the outbox must be absent or empty")
    outbox.mkdir(parents=True, exist_ok=True)
    files = files_under(in_dir, outbox.resolve())
    worker = _Worker() if isolate else _work
    index: list[dict[str, object]] = []
    ledger: list[dict[str, object]] = []
    log: list[dict[str, object]] = []
    refused: Counter[str] = Counter()
    refused_why: Counter[str] = Counter()
    time_capped: list[str | None] = []
    total: Counter[str] = Counter()
    passed = 0
    held_files: list[tuple[str, list[str], list[list[object]]]] = []
    try:
        for n, (path, link) in enumerate(files, start=1):
            rel = path.relative_to(in_dir).as_posix()
            src_name, stem = _name(rel)
            out_stem = stem
            name_held: list[str] = []
            if identity is not None and src_name is not None:
                src_name, why_a = identity.safe_name(src_name, n)
                out_stem, why_b = identity.safe_name(stem, n)
                name_held = sorted(set(why_a + why_b))
            kind = _kind(rel)
            name_ok = src_name is not None
            sha: str | None = None
            try:
                if link:
                    code, got = "R8", "link"
                else:
                    raw = path.read_bytes()
                    sha = _sha(raw)
                    models = None if ocr_models is None else str(ocr_models)
                    code, got = worker(rel, stem, raw, models, identity) if name_ok else ("R6", "name")
            except Exception:
                code, got = "R8", "read"
            index_name = src_name
            if tripwire is not None and src_name is not None:
                texts = [src_name]
                if code is None and isinstance(got, Gated):
                    texts += [out_stem + suffix for suffix, _ in got.outputs]
                    texts += [data.decode("utf-8") for _, data in got.outputs]
                why = tripwire.check_file(texts)
                if why is not None:
                    index_name = None
                    if code is None:
                        code, got = "R5", why
            outs: list[tuple[str, bytes]] = []
            counts: Counter[str] = Counter()
            units = 0
            if code is None and isinstance(got, Gated):
                outs = [(f"{_sha(data)[:8]}-{out_stem}{suffix}", data) for suffix, data in got.outputs]
                written: list[Path] = []
                try:
                    for out_name, data in outs:
                        target = outbox / out_name
                        new = not target.exists()
                        target.write_bytes(data)
                        if new:
                            written.append(target)
                except OSError:
                    for target in written:
                        with contextlib.suppress(OSError):
                            target.unlink()
                    code, got, outs = "R8", "write", []
            if code is None and isinstance(got, Gated):
                kind, units, counts = got.kind, got.units, got.counts
                passed += 1
                total.update(counts)
                for out_name, data in outs:
                    index.append(_row(index_name, out_name, _sha(data), counts, None))
            else:
                refused[code or "R8"] += 1
                why_word = got if isinstance(got, str) and re.fullmatch(r"[a-z_]{1,20}", got) else "other"
                refused_why[f"{code or 'R8'}:{why_word}"] += 1
                if why_word == "time_cap":
                    time_capped.append(index_name)
                index.append(_row(index_name, None, None, Counter(), code or "R8"))
            if identity is not None:
                if isinstance(got, Gated) and hasattr(identity, "merge_people"):
                    identity.merge_people(got)
                held_files.append((rel, name_held, getattr(got, "held_rows", []) if code is None else []))
            ledger.append(
                {"n": n, "src_name": src_name, "src_sha256": sha,
                 "out_names": [o for o, _ in outs], "refused": code}
                | ({"held_lines": getattr(got, "held", []), "name_held": name_held} if identity is not None else {})
            )
            log.append(
                {"n": n, "kind": kind, "units": units,
                 "counts_by_type": dict(sorted(counts.items())), "refused": code}
            )
    finally:
        if isinstance(worker, _Worker):
            worker.close()
    summary: dict[str, object] = {
        "files": len(files),
        "passed": passed,
        "refused": dict(sorted(refused.items())),
        "refused_why": dict(sorted(refused_why.items())),
        "time_capped": time_capped,
        "counts_by_type": dict(sorted(total.items())),
    }
    _write_json(ledger_path(outbox), ledger)
    if identity is not None:
        identity.write_held(outbox, held_files)
        if hasattr(identity, "save_people"):
            identity.save_people(outbox)
    logged = {k: v for k, v in summary.items() if k not in ("refused_why", "time_capped")}
    lines = [json.dumps(row, sort_keys=True) for row in [*log, {"summary": logged}]]
    (outbox / "mask_log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    _write_json(outbox / "index.json", index)
    return summary


def _write_json(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(json.dumps(rows, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _row(
    src_name: str | None,
    out_name: str | None,
    out_sha: str | None,
    counts: Counter[str],
    refused: str | None,
) -> dict[str, object]:
    return {
        "src_name": src_name,
        "out_name": out_name,
        "out_sha256": out_sha,
        "counts_by_type": dict(sorted(counts.items())),
        "refused": refused,
    }


__all__ = ["MAX_BYTES", "MIN_PAGE_CHARS", "Refused", "TIME_CAP_S", "files_under", "ledger_path", "run"]
