from __future__ import annotations

import csv
import hashlib
import io
import re
import secrets
import textwrap
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from doublecheck.app import adapter, home_doors, last_look, plain_marks

DOOR = "/api/ready"
KEY_HEADER = "X-Double-Check-Key"
KEY_FILE = "connect-key.txt"
_COLUMNS = ("date", "description", "amount", "balance")


def read(original: Path, record: Path | None, work: Path, learned_path: Path | None = None) -> dict[str, Any]:
    result = adapter.run_document_apart(original, record, work, learned_path, alone=True)
    if result.get("state") == "done":
        used = record is not None and (result.get("identity") or {}).get("state") == "used"
        last_look.mask(result, adapter.load_identity(record) if used else None)
        if any(why in str(result.get("names_held")) for why in (adapter.NO_RUNNER, adapter.NO_MODEL, adapter.NO_ANSWER)):
            del result["names_held"]
    return result


def _pdf(text: str) -> bytes:
    sheets: list[list[str]] = [[]]
    for line in text.splitlines():
        if re.fullmatch(r"\[page \d+\]", line):
            if sheets[-1]:
                sheets.append([])
            continue
        for piece in textwrap.wrap(line, 95, drop_whitespace=False, replace_whitespace=False) or [""]:
            if len(sheets[-1]) == 66:
                sheets.append([])
            sheets[-1].append(piece)
    pages = range(len(sheets))
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>",
             f"<< /Type /Pages /Count {len(sheets)} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in pages)}] >>".encode(),
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"]
    for i in pages:
        said = b"".join(b"(" + re.sub(rb"([\\()])", rb"\\\1", x.encode("cp1252", "replace")) + b") Tj T*\n" for x in sheets[i])
        body = b"BT /F1 9 Tf 11 TL 48 752 Td\n" + said + b"ET"
        parts += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
                  "/Resources << /Font << /F1 3 0 R >> >> >>".encode(),
                  f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream"]
    out, at = io.BytesIO(b""), []
    out.write(b"%PDF-1.4\n")
    for n, part in enumerate(parts, start=1):
        at.append(out.tell())
        out.write(f"{n} 0 obj\n".encode() + part + b"\nendobj\n")
    start = out.tell()
    out.write(f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at))
    out.write(f"trailer << /Size {len(parts) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return out.getvalue()


def _is_table(kind: str, suffix: str) -> bool:
    return kind.endswith("-statement") if kind else suffix.lower() in adapter.TABLE_SUFFIXES


def _files(srv: Any) -> tuple[dict[str, tuple[dict[str, str], Callable[[], bytes]]], int]:
    held, persons = 0, home_doors.persons(srv.vault)
    files: dict[str, tuple[dict[str, str], Callable[[], bytes]]] = {}
    from doublecheck.app.server import _sent_copy, _statement

    for n, meta in enumerate(home_doors._saved(srv.vault), start=1):
        sha = meta["sha256"]
        copy = _sent_copy(srv.vault, sha, "books")
        if last_look.left(copy["text"]):
            held += 1
            continue
        facts, kind = _statement(srv.vault, sha) or {}, str(meta.get("doc_kind") or "")
        title = plain_marks.title(facts, adapter.label_period(copy["text"], facts) if facts else None, kind)
        name = re.sub(r"[^A-Za-z0-9.]+", "-", f"{title}-{n:02d}").strip("-")
        rows = adapter.copy_rows(copy["text"]) if _is_table(kind, srv.vault.original(sha).suffix) else []
        what = {"papers": plain_marks.whose(str(meta.get("client_code") or "")), "saved_at": str(meta["confirmed_at"])}
        if rows:
            files[f"{name}.csv"] = ({**what, "holds": "table"}, partial(_table, rows, persons))
        else:
            files[f"{name}.pdf"] = ({**what, "holds": "text"}, partial(_pdf, plain_marks.clean(copy["text"], persons)))
        for page in copy["pictures"]:
            files[f"{name}-page-{page}.png"] = ({**what, "holds": "picture"}, (srv.vault.doc_dir(sha) / "masked" / f"{page}.png").read_bytes)
    return files, held


def _table(rows: list[dict[str, Any]], persons: frozenset[str]) -> bytes:
    out = io.StringIO()
    sheet = csv.writer(out, lineterminator="\n")
    sheet.writerow(_COLUMNS)
    sheet.writerows([plain_marks.words(str(r.get(c) or ""), persons) for c in _COLUMNS] for r in rows)
    return out.getvalue().encode("utf-8")


def listed(srv: Any) -> dict[str, Any]:
    out = []
    files, held = _files(srv)
    for name, (what, make) in files.items():
        data = make()
        out.append({"name": name, **what, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return {"files": out, "held": held}


def one(srv: Any, name: str) -> bytes | None:
    found = _files(srv)[0].get(name)
    return found[1]() if found else None


def key(vault: Any) -> str:
    path = vault.root / KEY_FILE
    if not path.is_file():
        path.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def opens(srv: Any, path: str, given: str) -> bool:
    return bool(given) and (path == DOOR or path.startswith(f"{DOOR}/")) and secrets.compare_digest(given.encode("utf-8"), key(srv.vault).encode("utf-8"))


def connect(srv: Any) -> dict[str, str]:
    return {"address": f"http://127.0.0.1:{srv.server_address[1]}{DOOR}", "key": key(srv.vault), "header": KEY_HEADER}
