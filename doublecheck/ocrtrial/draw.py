from __future__ import annotations

import hashlib
from pathlib import Path

from doublecheck.ocrtrial.degrade import apply, plan
from doublecheck.ocrtrial.key import build, font, hash_tables, key_hash, tables


class KeyMismatch(RuntimeError):
    ...


def clean_picture(page):
    from PIL import Image, ImageDraw

    img = Image.new("L", (2550, 3300), 255)
    d = ImageDraw.Draw(img)
    for op, x, y, text, size in page.ink:
        if op == "text":
            d.text((x, y), text, fill=0, font=font(size))
        else:
            x1, y1 = map(int, text.split())
            d.rectangle([x, y, x1, y1], outline=0, width=3)
    return img


def picture_path(pack: Path, page_id: str) -> Path:
    base, variant = page_id.split("@")
    doc, n = base.split("/")
    return Path(pack) / "pages" / variant / doc / f"{n}.png"


def render(key_dir: Path, pack: Path, docs: set[str] | None = None) -> dict[str, int]:
    seed = int((Path(key_dir) / "SEED").read_text(encoding="utf-8").strip())
    k = build(seed)
    if hash_tables(tables(k)) != key_hash(key_dir):
        raise KeyMismatch("the key on disk is not the key seed %d gives" % seed)
    by_page: dict[str, list] = {}
    for f in k.fields:
        by_page.setdefault(f.page, []).append(f)
    counts = {"pages": 0, "pictures": 0, "skipped_handwritten": 0}
    for p in k.pages:
        if docs is not None and p.doc not in docs:
            continue
        if p.hand:
            counts["skipped_handwritten"] += 1
            continue
        fields = by_page.get(p.pid, [])
        clean = clean_picture(p)
        d300 = None
        for v in plan(seed, p, fields):
            img = apply(clean, v, fields, d300)
            if v.name == "d300":
                d300 = img
            target = picture_path(pack, f"{p.pid}@{v.name}")
            if target.exists():
                raise FileExistsError("a pack picture is never redrawn in place")
            target.parent.mkdir(parents=True, exist_ok=True)
            img.save(target, format="PNG", dpi=(v.dpi, v.dpi))
            counts["pictures"] += 1
        counts["pages"] += 1
    return counts


def manifest(pack: Path) -> str:
    pack = Path(pack)
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(pack).as_posix()}"
             for p in sorted(pack.rglob("*.png"))]
    body = ("\n".join(lines) + "\n").encode("utf-8")
    (pack / "MANIFEST.sha256").write_bytes(body)
    return hashlib.sha256(body).hexdigest()


__all__ = ["KeyMismatch", "clean_picture", "manifest", "picture_path", "render"]
