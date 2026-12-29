from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from doublecheck.reader import docs
from doublecheck.reader.convert import intake_path

LETTER_INCHES = 11
SHARP = 300


def sharpness(size: tuple[int, int], said: object) -> int:
    told = round(float(said[0])) if said else 0
    return told if told >= SHARP else round(max(size) / LETTER_INCHES)


def make_ready(in_dir: Path, work: Path) -> int:
    from PIL import Image, ImageOps

    queue_dir, record_path = Path(work) / "scan-queue", intake_path(Path(work))
    if not (queue_dir / "queue.json").is_file():
        return 0
    queue = json.loads((queue_dir / "queue.json").read_text(encoding="utf-8"))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    photos = {str(s["sha256"]) for s in record["sources"] if s.get("kind") == "picture" and s.get("in_zip") is None}
    raw = {hashlib.sha256(data).hexdigest(): data for p in sorted(Path(in_dir).rglob("*"))
           if p.is_file() and not p.is_symlink() for data in [p.read_bytes()]} if photos else {}
    done, second = {}, set()
    for e in queue:
        sha = str(e["source_sha256"])
        if sha not in photos or sha not in raw:
            continue
        with Image.open(io.BytesIO(raw[sha])) as img:
            if img.format == "MPO" and int(e["page"]) > 1:
                second.add(e["png"])
                (queue_dir / e["png"]).unlink()
                continue
            img.seek(int(e["page"]) - 1)
            upright = ImageOps.exif_transpose(img)
            e["dpi"] = sharpness(upright.size, img.info.get("dpi"))
            (queue_dir / e["png"]).write_bytes(docs._png(upright))
            done[e["png"]] = e["dpi"]
    if not done and not second:
        return 0
    queue = [e for e in queue if e["png"] not in second]
    (queue_dir / "queue.json").write_text(json.dumps(queue, indent=1) + "\n", encoding="utf-8", newline="\n")
    for src in record["sources"]:
        if src.get("scan_queue"):
            src["scan_queue"] = [{**e, "dpi": done.get(e["png"], e["dpi"])} for e in src["scan_queue"] if e["png"] not in second]
    record_path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return len(done)


__all__ = ["make_ready", "sharpness"]
