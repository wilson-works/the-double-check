from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

from doublecheck.reader import docs
from doublecheck.reader.convert import intake_path

LOW_DPI = 300


def _typed(raw: bytes, number: int) -> bool:
    import pypdf

    try:
        text = pypdf.PdfReader(io.BytesIO(raw)).pages[number - 1].extract_text() or ""
    except Exception:
        return False
    return len("".join(text.split())) >= docs.MIN_PAGE_CHARS and not docs._odd(text)


def _pdfs(in_dir: Path) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for path in sorted(Path(in_dir).rglob("*")):
        if path.is_file() and not path.is_symlink() and path.suffix.lower() == ".pdf":
            raw = path.read_bytes()
            found[hashlib.sha256(raw).hexdigest()] = raw
    return found


def redraw_low_res(in_dir: Path, work: Path) -> int:
    queue_path = Path(work) / "scan-queue" / "queue.json"
    if not queue_path.is_file():
        return 0
    queue: list[dict[str, Any]] = json.loads(queue_path.read_text(encoding="utf-8"))
    low = {(str(e["source_sha256"]), int(e["page"])) for e in queue if e.get("dpi") and round(float(e["dpi"])) < LOW_DPI}
    if not low:
        return 0
    pdfs = _pdfs(in_dir)
    drawn: dict[tuple[str, int], bytes] = {}
    for sha, page in sorted(low):
        raw = pdfs.get(sha)
        if raw is None or _typed(raw, page):
            continue
        got = docs._drawn(raw, page)
        if got is not None and got[1] >= LOW_DPI:
            drawn[(sha, page)] = got[0]
    if not drawn:
        return 0
    entry_of = {k: {"page": k[1], "png": f"{k[0]}-p{k[1]}.png", "dpi": LOW_DPI, "picture": 1, "pictures_on_page": 1,
                    "name_shape": "<source_sha256>-p<page>.png", "redrawn": True} for k in drawn}
    queue_dir = queue_path.parent
    kept: list[dict[str, Any]] = []
    done: set[tuple[str, int]] = set()
    for e in queue:
        key = (str(e["source_sha256"]), int(e["page"]))
        if key not in drawn:
            kept.append(e)
            continue
        (queue_dir / str(e["png"])).unlink(missing_ok=True)
        if key not in done:
            done.add(key)
            kept.append({"source_sha256": key[0], **entry_of[key]})
    for (sha, page), png in drawn.items():
        (queue_dir / f"{sha}-p{page}.png").write_bytes(png)
    queue_path.write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8", newline="\n")
    record_path = intake_path(Path(work))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    for src in record["sources"]:
        sha = str(src.get("sha256"))
        pages = [p for (s, p) in drawn if s == sha]
        if not pages or not src.get("scan_queue"):
            continue
        out: list[dict[str, Any]] = []
        seen: set[int] = set()
        for e in src["scan_queue"]:
            if int(e["page"]) not in pages:
                out.append(e)
            elif int(e["page"]) not in seen:
                seen.add(int(e["page"]))
                out.append(dict(entry_of[(sha, int(e["page"]))]))
        src["scan_queue"] = out
        notes = src.setdefault("notes", {})
        notes["low_res_pages_redrawn"] = notes.get("low_res_pages_redrawn", 0) + len(pages)
    record_path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return len(drawn)


__all__ = ["redraw_low_res"]
