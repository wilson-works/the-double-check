from __future__ import annotations

import csv
import hashlib
import io
import json
import struct
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.reader.limits import MAX_BYTES, MAX_DEPTH, check_zip, safe_member
from doublecheck.reader.model import Part, Read, Refusal, Row, letters, refuse

_OLE: Final = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PICTURES: Final = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*", b"GIF87a", b"GIF89a")


def _bmp(raw: bytes) -> bool:
    if len(raw) < 26 or not raw.startswith(b"BM"):
        return False
    size, reserved, _, dib = struct.unpack_from("<IIII", raw, 2)
    return reserved == 0 and dib in (12, 40, 52, 56, 64, 108, 124) and size in (0, len(raw))


@dataclass
class Source:
    n: int
    rel: str
    sha256: str
    in_zip: int | None = None
    kind: str = ""
    read: Read | None = None
    code: str | None = None
    why: str | None = None
    record: dict[str, object] = field(default_factory=dict)


def _utf16_name(name: str) -> bytes:
    return name.encode("utf-16-le")


def kind_of(raw: bytes) -> str:
    if not raw:
        raise refuse("I9")
    if len(raw) > MAX_BYTES:
        raise refuse("I5")
    if b"%PDF-" in raw[:1024]:
        return "pdf"
    if raw.startswith(_OLE):
        if _utf16_name("EncryptedPackage") in raw or _utf16_name("EncryptionInfo") in raw:
            raise refuse("I3")
        if _utf16_name("Workbook") in raw or _utf16_name("Book") in raw:
            return "xls"
        raise refuse("I1")
    if raw.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            raise refuse("I9") from None
        if "xl/workbook.xml" in names:
            return "xlsx"
        if "xl/workbook.bin" in names:
            return "xlsb"
        if "word/document.xml" in names:
            return "docx"
        if any(n.startswith(("ppt/", "content.xml")) for n in names) or "mimetype" in names:
            raise refuse("I1")
        return "zip"
    if raw.startswith(_PICTURES) or _bmp(raw):
        return "picture"
    return "text"


def read_one(raw: bytes) -> tuple[str, Read]:
    kind = kind_of(raw)
    if kind == "pdf":
        from doublecheck.reader.docs import read_pdf

        return kind, read_pdf(raw)
    if kind == "xls":
        from doublecheck.reader.sheets import read_xls

        return kind, read_xls(raw)
    if kind == "xlsx":
        from doublecheck.reader.sheets import read_xlsx

        got = read_xlsx(raw)
        return got.kind, got
    if kind == "xlsb":
        from doublecheck.reader.sheets import read_xlsb

        return kind, read_xlsb(raw)
    if kind == "docx":
        from doublecheck.reader.docs import read_docx

        return kind, read_docx(raw)
    if kind == "picture":
        from doublecheck.reader.docs import read_picture

        return kind, read_picture(raw)
    if kind == "zip":
        return kind, _unzip(raw)
    from doublecheck.reader.text import read_text

    got = read_text(raw)
    return got.kind, got


def _unzip(raw: bytes) -> Read:
    read = Read("zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        check_zip(z)
        infos = [i for i in z.infolist() if not i.is_dir()]
        if any(not safe_member(i.filename) for i in infos):
            raise refuse("I5")
        for i in sorted(infos, key=lambda i: i.filename):
            read.members.append((i.filename, z.read(i)))
    read.notes["members"] = len(read.members)
    return read


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _walk(in_dir: Path) -> list[tuple[str, Path, bool]]:
    from doublecheck.mask.gate import files_under

    return [(p.relative_to(in_dir).as_posix(), p, link) for p, link in files_under(in_dir)]


def col_letters(c: int) -> str:
    return letters(c).upper()


def _source_at(n: int, tag: str, at: int, hidden: bool, hidden_cells: list[int] | None = None) -> str:
    bits = [f"f{n}", tag, f"r{at}" if at else "", "hidden" if hidden else ""]
    if hidden_cells:
        bits.append("hidden-cols " + "+".join(col_letters(c) for c in hidden_cells))
    return " ".join(b for b in bits if b)


def amount_digest(rows: list[list[str]], cells_at: list[list[int]]) -> str:
    h = hashlib.sha256()
    for r, c in cells_at:
        cell = rows[r - 1][c - 1] if r - 1 < len(rows) and c - 1 < len(rows[r - 1]) else ""
        h.update(f"{r},{c},{cell}\n".encode("utf-8"))
    return h.hexdigest()


def _neutralize(part: Part, read: Read) -> None:
    from doublecheck.reader import refs
    from doublecheck.reader.model import _is_header

    heads: list[str] = []
    hidden = 0
    for row in part.rows:
        if _is_header(row.cells):
            heads = list(row.cells)
            continue
        money = {row.out_cols.get(c, c) for c in row.amounts}
        for k, cell in enumerate(row.cells, start=1):
            if k in money or not cell:
                continue
            head = heads[k - 1] if k <= len(heads) else ""
            new, n = refs.neutral_cell(cell, head)
            if n:
                row.cells[k - 1] = new
                hidden += n
    if hidden:
        read.notes["references_hidden"] += hidden


def _write_parts(src: Source, work: Path) -> tuple[list[dict[str, object]], int, int]:
    assert src.read is not None
    outs: list[dict[str, object]] = []
    total_n = total_sum = 0
    for k, part in enumerate(src.read.parts, start=1):
        if not part.rows:
            continue
        width = max(len(r.cells) for r in part.rows)
        _neutralize(part, src.read)
        rows: list[list[str]] = []
        cells_at: list[list[int]] = []
        n = s = 0
        cell_count = 0
        for i, row in enumerate(part.rows, start=1):
            cells = row.cells + [""] * (width - len(row.cells))
            cell_count += sum(1 for c in row.cells if c.strip())
            hidden_cells = [c for c in sorted(part.hidden_cols) if c <= len(row.cells) and row.cells[c - 1].strip()]
            rows.append(cells + [_source_at(src.n, part.tag, row.at, row.hidden or part.hidden, hidden_cells)])
            for c, (cents, _) in sorted(row.amounts.items()):
                cells_at.append([i, row.out_cols.get(c, c)])
                n += 1
                s += cents
        name = f"{letters(src.n)}-{letters(k)}.csv"
        buf = io.StringIO(newline="")
        csv.writer(buf, lineterminator="\n").writerows(rows)
        (work / name).write_bytes(buf.getvalue().encode("utf-8"))
        outs.append({"file": name, "part": k, "part_kind": part.kind, "hidden": part.hidden, "rows": len(rows),
                     "hidden_cols": sorted(part.hidden_cols), "cells": cell_count, "amount_cells": cells_at, "amounts": n, "sum_cents": s,
                     "amount_digest": amount_digest(rows, cells_at)})
        total_n += n
        total_sum += s
    return outs, total_n, total_sum


def without_source_at(data: bytes) -> bytes:
    rows = list(csv.reader(io.StringIO(data.decode("utf-8"), newline="")))
    buf = io.StringIO(newline="")
    csv.writer(buf, lineterminator="\n").writerows(r[:-1] for r in rows)
    return buf.getvalue().encode("utf-8")


TIME_CAP_S: Final = 120.0

NO_SOCKETS_ENV: Final = "DOUBLE_CHECK_READER_NO_SOCKETS"
_TRIED: list[str] = []


def _worker_start() -> None:
    import os

    if os.environ.get(NO_SOCKETS_ENV) == "1":
        block_sockets()


def socket_probe() -> str:
    import socket

    try:
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM).close()
        return "opened"
    except OSError:
        return "refused"


def block_sockets() -> None:
    import _socket
    import socket

    def refuse_socket(what: str):
        def call(*_a: object, **_k: object) -> object:
            _TRIED.append(what)
            raise OSError("the intake reader opens no socket")

        return call

    socket.socket = refuse_socket("socket")
    _socket.socket = refuse_socket("_socket")
    socket.create_connection = refuse_socket("create_connection")
    socket.getaddrinfo = refuse_socket("getaddrinfo")
    socket.socketpair = refuse_socket("socketpair")


def _task(raw: bytes, nap: float = 0.0) -> tuple[str, object, object]:
    import time

    tried = len(_TRIED)
    try:
        if nap:
            time.sleep(nap)
        kind, read = read_one(raw)
        account(kind, read, raw)
        if kind != "zip":
            from doublecheck.reader.statement import statements

            read.statements = statements(read)
        if len(_TRIED) > tried:
            read.notes["sockets_tried_in_worker"] += len(_TRIED) - tried
        return "ok", kind, read
    except Refusal as r:
        return "refused", r.code, r.why
    except Exception:
        return "error", None, None


def raw_source(kind: str, raw: bytes) -> tuple[list[object], object | None]:
    from doublecheck.reader import rawscan

    if kind == "pdf":
        return list(rawscan.pdf_sites(raw)), None
    if kind == "docx":
        return list(rawscan.docx_sites(raw)), None
    if kind in ("xlsx", "xlsm", "xls", "xlsb"):
        book = {"xls": rawscan.xls_book, "xlsb": rawscan.xlsb_book}.get(kind, rawscan.xlsx_book)(raw)
        return list(book.sites), book
    if kind == "ofx":
        return list(rawscan.ofx_sites(raw)), None
    return list(rawscan.text_sites(raw)), None


def raw_sites(kind: str, raw: bytes) -> tuple[list[object], list[tuple[str, int, int, float]] | None]:
    sites, book = raw_source(kind, raw)
    return sites, (book.numbers if book is not None else None)


def rule_a_digest(sites: list[object], numbers: list[tuple[str, int, int, float]] | None) -> str:
    import hashlib

    h = hashlib.sha256()
    for x in sites:
        h.update(f"{x.sizes}{x.sign};".encode())
    for tag, r, c, v in numbers or []:
        h.update(f"{tag}:{r}:{c}:{v!r};".encode())
    return h.hexdigest()


def _stored_cents(v: float) -> int | None:
    from decimal import Decimal

    d = Decimal(repr(v)) * 100
    if d == d.to_integral_value():
        return int(d)
    if abs(v * 100 - round(v * 100)) < 1e-6:
        return int(round(v * 100))
    return None


def account(kind: str, read: Read, raw: bytes | None = None) -> None:
    if kind in ("zip", "picture") or raw is None:
        return
    from collections import defaultdict

    from doublecheck.reader import rawscan

    try:
        sites, book = raw_source(kind, raw)
    except Exception:
        raise Refusal("I14", "The figures in this file could not be read a second time on their own, so none of it "
                             "was used.") from None
    numbers = book.numbers if book is not None else None
    cells_lost = stored_wrong = 0
    if book is not None:
        stored: dict[tuple[str, int, int], int] = {}
        for p in read.parts:
            for r in p.rows:
                for c in r.from_number:
                    if c in r.amounts:
                        stored[(p.tag, r.at, c)] = r.amounts[c][0]
        money = book.money
        for tag, r, c, v in numbers:
            cls = read.placed.get((tag, r, c))
            if cls is None:
                cells_lost += 1
                continue
            if (tag, r, c) in money and cls not in ("amount", "flagged"):
                stored_wrong += 1
                continue
            if cls == "amount" and (tag, r, c) in stored:
                want = _stored_cents(v)
                if want is None or stored[(tag, r, c)] != want:
                    stored_wrong += 1
            elif cls == "amount" and (tag, r, c) not in stored:
                stored_wrong += 1
    buckets: dict[int, dict[str, list[int]]] = defaultdict(lambda: {"+": [], "-": [], "col": []})
    carried: list[tuple[Part, Row, int]] = []
    whole_carried: dict[int, int] = defaultdict(int)
    for p in read.parts:
        for r in p.rows:
            for c, (cents, printed) in r.amounts.items():
                if c not in r.from_number and not rawscan.sites_in(printed, ""):
                    whole_carried[abs(cents)] += 1
                if c in r.from_number or not rawscan.sites_in(printed, ""):
                    continue
                neg = cents < 0 or (cents == 0 and any(ch in printed for ch in "-−("))
                way = ("col" if c in r.signed_by else "-") if neg else "+"
                buckets[abs(cents)][way].append(len(carried))
                carried.append((p, r, c))
    tally: dict[int, int] = defaultdict(int)
    for v in read.tally:
        tally[v] += 1
    used = 0
    demote: list[int] = []
    lost = 0

    def take(sizes: tuple[int, ...], ways: tuple[str, ...]) -> int | None:
        for s in reversed(sizes):
            b = buckets.get(s)
            if b is None:
                continue
            for w in ways:
                if b[w]:
                    return b[w].pop()
        return None

    for site in sorted(sites, key=lambda x: len(x.sizes)):
        sizes = site.sizes
        right = ("-", "col") if site.sign == "-" else ("+", "col")
        k = take(sizes, right)
        if k is not None:
            used += 1
            continue
        t = next((s for s in reversed(sizes) if tally.get(s)), None)
        if t is not None:
            tally[t] -= 1
            continue
        k = take(sizes, ("+", "-", "col"))
        if k is not None:
            used += 1
            demote.append(k)
            continue
        lost += 1
    if book is None and kind not in ("pdf", "docx"):
        weak_unplaced = 0
        for size, is_money in rawscan.weak_sites(rawscan.decode(raw)):
            if tally.get(size):
                tally[size] -= 1
            elif whole_carried.get(size):
                whole_carried[size] -= 1
            elif is_money:
                lost += 1
            else:
                weak_unplaced += 1
        if weak_unplaced:
            read.notes["rule_a_whole_or_one_decimal_numbers_not_placed"] += weak_unplaced
    extra = len(carried) - used
    if lost or extra or cells_lost or stored_wrong:
        parts = []
        if lost:
            parts.append(f"{lost} seen in the file and not read")
        if extra:
            parts.append(f"{extra} read and not seen in the file")
        if cells_lost:
            parts.append(f"{cells_lost} stored numbers given no place")
        if stored_wrong:
            parts.append(f"{stored_wrong} stored numbers read with another value or set aside")
        n = lost + extra + cells_lost + stored_wrong
        raise Refusal("I14", f"{n} {'number' if n == 1 else 'numbers'} in this file could not be matched to what the "
                             f"reader read ({', '.join(parts)}), so none of the file was used; send the file to the "
                             "program's engineer.")
    for k in demote:
        p, r, c = carried[k]
        cents, printed = r.amounts.pop(c)
        oc = r.out_cols.get(c, c)
        if 0 < oc <= len(r.cells):
            r.cells[oc - 1] = printed
        read.flags.append(("sign_apart", p.label, r.at, c))
        read.notes["amounts_with_a_sign_apart_flagged"] += 1
    read.classes["amount_text"] += len(carried) - len(demote)
    read.classes["flagged_text"] += len(read.tally) + len(demote)
    read.detected["rule_a_sites"] = str(len(sites))
    read.detected["rule_a_digest"] = rule_a_digest(sites, numbers)
    if numbers is not None:
        read.detected["rule_a_numeric_cells"] = str(len(numbers))


def _unpack(got: tuple[str, object, object]) -> tuple[str, Read]:
    status, a, b = got
    if status == "ok":
        return a, b
    if status == "refused":
        raise Refusal(str(a), str(b))
    raise refuse("I9")


class _Inline:

    def __call__(self, raw: bytes) -> tuple[str, Read]:
        return _unpack(_task(raw))

    def close(self) -> None:
        pass


class _Worker:

    def __init__(self, cap: float, nap: float = 0.0) -> None:
        import multiprocessing

        self._ctx = multiprocessing.get_context("spawn")
        self._pool: object | None = None
        self.cap = cap
        self.nap = nap

    def __call__(self, raw: bytes) -> tuple[str, Read]:
        import multiprocessing

        if self._pool is None:
            self._pool = self._ctx.Pool(1, initializer=_worker_start)
            self._pool.apply(_task, (b"warm",))
        job = self._pool.apply_async(_task, (raw, self.nap))
        try:
            return _unpack(job.get(self.cap))
        except multiprocessing.TimeoutError:
            self.close(stop=True)
            raise refuse("I11") from None

    def close(self, stop: bool = False) -> None:
        if self._pool is not None:
            getattr(self._pool, "terminate" if stop else "close")()
            self._pool.join()
            self._pool = None


def convert_all(in_dir: Path, work: Path, *, isolate: bool = True, time_cap: float = TIME_CAP_S,
                nap: float = 0.0) -> tuple[dict[str, object], list[Source]]:
    in_dir, work = Path(in_dir), Path(work)
    if not in_dir.is_dir():
        raise ValueError("the input must be a folder")
    if work.exists() and any(work.iterdir()):
        raise FileExistsError("the work folder must be absent or empty")
    record_path = intake_path(work)
    if record_path.exists():
        raise FileExistsError("the intake record already exists")
    work.mkdir(parents=True, exist_ok=True)
    sources: list[Source] = []
    pending: list[tuple[str, bytes | None, int | None, int, bool]] = [
        (rel, None if link else p.read_bytes(), None, 0, link) for rel, p, link in _walk(in_dir)
    ]
    worker: _Worker | _Inline = _Worker(time_cap, nap) if isolate else _Inline()
    try:
        _drain(pending, sources, worker)
    finally:
        worker.close()
    queue = _finish(sources, work)
    summary = _summary(sources, queue)
    record = {"version": 1, "summary": summary, "sources": [s.record for s in sources]}
    record_path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return summary, sources


def _drain(pending: list[tuple[str, bytes | None, int | None, int, bool]], sources: list[Source],
           worker: _Worker | _Inline) -> None:
    while pending:
        rel, raw, parent, depth, link = pending.pop(0)
        src = Source(len(sources) + 1, rel, _sha(raw) if raw is not None else "", parent)
        sources.append(src)
        try:
            if link or raw is None:
                raise refuse("I5")
            src.kind, src.read = worker(raw)
            if src.kind == "zip" and depth + 1 > MAX_DEPTH:
                raise refuse("I5")
        except Refusal as r:
            src.code, src.why, src.read = r.code, r.why, None
        except Exception:
            src.code, src.why, src.read = "I9", refuse("I9").why, None
        if src.read is not None and src.kind == "zip":
            pending[0:0] = [(f"{rel}!/{name}", data, src.n, depth + 1, False) for name, data in src.read.members]


def _finish(sources: list[Source], work: Path) -> list[dict[str, object]]:
    queue_dir = work / "scan-queue"
    queue: list[dict[str, object]] = []
    for src in sources:
        rec: dict[str, object] = {"n": src.n, "sha256": src.sha256, "in_zip": src.in_zip, "kind": src.kind or None}
        if src.code is not None or src.read is None:
            rec.update({"status": "refused", "code": src.code, "why": src.why, "outputs": [],
                        "controls": {"rows": 0, "cells": 0, "amounts": 0, "sum_cents": 0}})
            src.record = rec
            continue
        read = src.read
        outs, n, s = _write_parts(src, work)
        pages = []
        per_page = Counter(page for page, *_ in read.scan_pages)
        for page, png, dpi, k in read.scan_pages:
            queue_dir.mkdir(exist_ok=True)
            png_name = f"{src.sha256}-p{page}.png" if not k else f"{src.sha256}-p{page}-{k}.png"
            (queue_dir / png_name).write_bytes(png)
            entry = {"source_sha256": src.sha256, "page": page, "png": png_name, "dpi": dpi,
                     "picture": k or 1, "pictures_on_page": per_page[page],
                     "name_shape": "<source_sha256>-p<page>.png" if not k else
                     "<source_sha256>-p<page>-<picture>.png (the page is held as pictures_on_page pictures; read them "
                     "all, picture 1 to pictures_on_page, as one page)"}
            queue.append(entry)
            pages.append({k2: v for k2, v in entry.items() if k2 != "source_sha256"})
        labels = {p.label: k for k, p in enumerate(read.parts, start=1)}
        if src.kind == "zip":
            status = "unpacked"
        elif pages and outs:
            status = "read_and_waits_on_scan"
        elif pages:
            status = "waits_on_scan"
        else:
            status = "read"
        rec.update({
            "status": status, "code": None, "why": None, "detected": dict(read.detected),
            "outputs": outs,
            "controls": {"rows": sum(int(o["rows"]) for o in outs), "cells": sum(int(o["cells"]) for o in outs),
                         "amounts": n, "sum_cents": s},
            "flags": [{"kind": f, "part": labels.get(lbl), "row": r, "col": c} for f, lbl, r, c in read.flags],
            "notes": dict(sorted(read.notes.items())),
            "scan_queue": pages,
            "members": len(read.members) if src.kind == "zip" else None,
        })
        if read.statements:
            rec["statements"] = read.statements
        src.record = rec
    if queue:
        (queue_dir / "queue.json").write_text(json.dumps(queue, indent=1) + "\n", encoding="utf-8", newline="\n")
    return queue


def _summary(sources: list[Source], queue: list[dict[str, object]]) -> dict[str, object]:
    refused = Counter(s.code for s in sources if s.code)
    return {
        "files": sum(1 for s in sources if s.in_zip is None),
        "sources": len(sources),
        "read": sum(1 for s in sources if s.record.get("status") in ("read", "read_and_waits_on_scan")),
        "unpacked": sum(1 for s in sources if s.record.get("status") == "unpacked"),
        "waits_on_scan": sum(1 for s in sources if s.record.get("status") in ("waits_on_scan",
                                                                               "read_and_waits_on_scan")),
        "refused": dict(sorted(refused.items())),
        "outputs": sum(len(s.record.get("outputs", [])) for s in sources),
        "amounts": sum(int(s.record["controls"]["amounts"]) for s in sources),
        "scan_pages": len(queue),
    }


def intake_path(work: Path) -> Path:
    work = Path(work)
    return work.parent / f"{work.name}.intake.json"


def convert(in_dir: Path, work: Path) -> dict[str, object]:
    return convert_all(in_dir, work)[0]


__all__ = ["NO_SOCKETS_ENV", "TIME_CAP_S", "block_sockets", "Source", "convert", "convert_all", "intake_path", "kind_of", "read_one",
           "without_source_at"]
