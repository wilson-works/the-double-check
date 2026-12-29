from __future__ import annotations

import json
from pathlib import Path


def picture_px(path: Path) -> list[int] | None:
    try:
        from PIL import Image

        with Image.open(path) as img:
            return [int(img.width), int(img.height)]
    except (OSError, ValueError):
        return None


def ink(gray: object, box: object, dark: int = 128) -> tuple[float, float, float, float] | None:
    try:
        import numpy as np

        l, t, r, b = (int(round(float(v))) for v in box)
        cut = gray[max(0, t):max(0, b), max(0, l):max(0, r)] < dark
        rows, cols = np.flatnonzero(cut.any(axis=1)), np.flatnonzero(cut.any(axis=0))
        if not rows.size or not cols.size:
            return tuple(float(v) for v in box)
        l0, t0 = max(0, l), max(0, t)
        got = (float(l0 + cols[0]), float(t0 + rows[0]), float(l0 + cols[-1] + 1), float(t0 + rows[-1] + 1))
        if got[2] - got[0] < 0.3 * (r - l) or got[3] - got[1] < 0.3 * (b - t):
            return tuple(float(v) for v in box)
        return got
    except (TypeError, ValueError, IndexError, AttributeError):
        return tuple(float(v) for v in box) if box else None


def _gray(path: Path) -> object:
    try:
        import numpy as np
        from PIL import Image

        with Image.open(path) as img:
            return np.asarray(img.convert("L"))
    except (OSError, ValueError, ImportError):
        return None


def page_places(pj: object, px: list[int] | None, gray: object = None) -> list[dict[str, object]] | None:
    if not px or px[0] <= 0 or px[1] <= 0:
        return None
    w, h = float(px[0]), float(px[1])

    def share(box: object) -> list[float] | None:
        if not box:
            return None
        b = list(box)
        return [round(max(0.0, min(1.0, v)), 5) for v in (b[0] / w, b[1] / h, b[2] / w, b[3] / h)]

    def place(r: object) -> dict[str, object]:
        if r is None:
            return {"box": None, "figs": []}
        held = {i for i, _why in r.held}
        figs = [{"cents": f.value, "box": share(ink(gray, f.box) if gray is not None else f.box)}
                for i, f in enumerate(r.figs)
                if f.value is not None and f.box and i not in held and i not in r.typed]
        return {"box": share(r.box), "figs": figs}

    rows = pj.rows
    if pj.lines is not None:
        by_line = {j: r for r in rows for j in (r.line_nos or ([r.line_no] if r.line_no >= 0 else []))}
        return ([place(by_line.get(j)) for j in range(len(pj.lines))]
                + [place(r) for r in rows if r.figs and r.line_no < 0])
    return [place(r) for r in rows]


def write_all(work: str | Path) -> int:
    from doublecheck.reader.scan import engine
    from doublecheck.reader.scan import lines as L
    from doublecheck.reader.scan.pair import pages_of

    work = Path(work)
    tdir, qd = work / "scan-text", work / "scan-queue"
    state_dir = Path(str(work) + ".scan-held") / "state"
    try:
        queue = json.loads((qd / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    strips = {f"{e['source_sha256']}-p{e['page']}": s for e, s in pages_of(queue)}
    written = 0
    for p in sorted(state_dir.glob("*.json")) if state_dir.is_dir() else []:
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
            name = f"{st['source_sha256']}-p{st['page']}"
            if st.get("status") != "read" or not (tdir / f"{name}.txt").is_file() or len(strips.get(name, [])) != 1:
                continue
            pj = L.PageJudgment("read", None, [engine._row_of(d) for d in st["rows"]], bool(st.get("statement")), st.get("lines"))
            png = qd / str(strips[name][0]["png"])
            places = page_places(pj, picture_px(png), _gray(png))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if places is not None:
            (tdir / f"{name}.boxes.json").write_text(json.dumps(places) + "\n", encoding="utf-8", newline="\n")
            written += 1
    return written


__all__ = ["page_places", "picture_px", "write_all"]
