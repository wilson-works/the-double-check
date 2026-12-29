from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

import numpy as np

if TYPE_CHECKING:
    from PIL.Image import Image

    from doublecheck.ocrtrial.key import Field, Page

LEVELS: Final = ("clean", "d300", "d200", "d150")
EFFECTS: Final = ("low_contrast", "fax_noise", "stamp", "two_columns", "phone_warp", "highlighter", "punch_holes")
_W, _H = 2550, 3300


@dataclass
class Variant:
    name: str
    dpi: int
    size: tuple[int, int]
    seed: int
    effects: list[str] = field(default_factory=list)
    h: list[float] = field(default_factory=lambda: [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0])
    stamped: str = ""
    angle: float = 0.0
    warp: list[float] = field(default_factory=list)
    band: str = ""


def _seed(seed: int, pid: str) -> int:
    return int(hashlib.sha256(f"{seed}:{pid}".encode()).hexdigest()[:12], 16)


def homography(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> np.ndarray:
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst, strict=True):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b += [u, v]
    sol = np.linalg.solve(np.array(a, dtype=float), np.array(b, dtype=float))
    return np.append(sol, 1.0).reshape(3, 3)


def apply_h(h: list[float] | np.ndarray, x: float, y: float) -> tuple[float, float]:
    m = np.asarray(h, dtype=float).reshape(3, 3)
    u, v, w = m @ np.array([x, y, 1.0])
    return u / w, v / w


def map_box(h: list[float], box: tuple[int, int, int, int]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    pts = [apply_h(h, x, y) for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def plan(seed: int, page: "Page", fields: list["Field"]) -> list[Variant]:
    s = _seed(seed, page.pid)
    rng = random.Random(s)
    angle = rng.uniform(1.0, 5.0) * rng.choice((-1, 1))
    effects = ["skew", *sorted(rng.sample(EFFECTS, k=rng.randint(2, 3)))]
    amounts = [f for f in fields if f.ftype == "amount"]
    stamped = rng.choice(amounts).fid if "stamp" in effects and amounts else ""
    band = rng.choice(amounts).row if "highlighter" in effects and amounts else ""
    t = math.radians(angle)
    cx, cy = _W / 2, _H / 2
    rot = np.array([[math.cos(t), -math.sin(t), cx - cx * math.cos(t) + cy * math.sin(t)],
                    [math.sin(t), math.cos(t), cy - cx * math.sin(t) - cy * math.cos(t)], [0, 0, 1]])
    m, size = rot, (_W, _H)
    if "two_columns" in effects:
        k = 0.647
        m = np.array([[k, 0, 0], [0, k, 200], [0, 0, 1]]) @ m
        size = (_H, _W)
    warp: list[float] = []
    if "phone_warp" in effects:
        w, hh = size
        corners = [(0, 0), (w, 0), (w, hh), (0, hh)]
        j = [rng.uniform(0, 0.03) for _ in range(8)]
        warp = j
        dst = [(0 + j[0] * w, 0 + j[1] * hh), (w - j[2] * w, 0 + j[3] * hh), (w - j[4] * w, hh - j[5] * hh),
               (0 + j[6] * w, hh - j[7] * hh)]
        m = homography(corners, dst) @ m
    out = [Variant("clean", 300, (_W, _H), s)]
    for name, dpi in (("d300", 300), ("d200", 200), ("d150", 150)):
        sc = dpi / 300
        mm = np.array([[sc, 0, 0], [0, sc, 0], [0, 0, 1]]) @ m
        mm = mm / mm[2, 2]
        out.append(Variant(name, dpi, (round(size[0] * sc), round(size[1] * sc)), s, list(effects),
                           [float(x) for x in mm.reshape(-1)], stamped, angle, warp, band))
    return out


def apply(clean: "Image", v: Variant, fields: list["Field"], d300: "Image | None" = None) -> "Image":
    from PIL import Image, ImageDraw

    from doublecheck.ocrtrial.key import font

    if v.name == "clean":
        return clean
    if v.name != "d300":
        base = d300 if d300 is not None else apply(clean, Variant("d300", 300, v.size, v.seed, v.effects,
                                                                  _rescale(v.h, 300 / v.dpi), v.stamped,
                                                                  v.angle, v.warp, v.band), fields)
        return base.resize(v.size, Image.Resampling.LANCZOS)
    rng = np.random.default_rng(v.seed)
    inv = np.linalg.inv(np.asarray(v.h, dtype=float).reshape(3, 3))
    inv = inv / inv[2, 2]
    img = clean.transform(v.size, Image.Transform.PERSPECTIVE, tuple(inv.reshape(-1)[:8]),
                          resample=Image.Resampling.BILINEAR, fillcolor=255)
    draw = ImageDraw.Draw(img)
    by_id = {f.fid: f for f in fields}
    if "two_columns" in v.effects:
        words = ("ledger", "notice", "account", "terms", "branch", "member", "please", "review", "service")
        r = random.Random(v.seed)
        for i in range(30):
            line = " ".join(r.choice(words) for _ in range(5))
            draw.text((1760, 220 + i * 70), line, fill=40, font=font(30))
        draw.line([(1700, 150), (1700, v.size[1] - 150)], fill=90, width=3)
    if v.stamped:
        f = by_id[v.stamped]
        x0, y0, x1, y1 = map_box(v.h, f.box)
        stamp = Image.new("L", (520, 170), 0)
        sd = ImageDraw.Draw(stamp)
        sd.rectangle([4, 4, 515, 165], outline=255, width=10)
        sd.text((40, 35), "PAID 10/31", fill=255, font=font(80))
        stamp = stamp.rotate(float(rng.uniform(-20, 20)), expand=True)
        cx, cy = int((x0 + x1) / 2 - stamp.size[0] / 2), int((y0 + y1) / 2 - stamp.size[1] / 2)
        img.paste(Image.new("L", stamp.size, 70), (cx, cy), stamp)
    if "punch_holes" in v.effects:
        for frac in (0.18, 0.5, 0.82):
            y = v.size[1] * frac
            draw.ellipse([30, y - 45, 120, y + 45], fill=0)
    arr = np.asarray(img, dtype=np.float32)
    if "low_contrast" in v.effects:
        arr = 110 + arr * (90 / 255)
    if "fax_noise" in v.effects:
        arr = np.where(arr < 170, 0.0, 255.0)
        flip = rng.random(arr.shape) < 0.015
        arr[flip] = 255 - arr[flip]
    if v.band:
        row = [f for f in fields if f.row == v.band]
        x0, y0, x1, y1 = map_box(v.h, (100, min(f.box[1] for f in row) - 8, 2450, max(f.box[3] for f in row) + 8))
        sl = (slice(max(int(y0), 0), max(int(y1), 0)), slice(max(int(x0), 0), max(int(x1), 0)))
        arr[sl] = np.where(arr[sl] > 150, 205.0, arr[sl])
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def _rescale(h: list[float], k: float) -> list[float]:
    m = np.array([[k, 0, 0], [0, k, 0], [0, 0, 1]]) @ np.asarray(h, dtype=float).reshape(3, 3)
    return [float(x) for x in (m / m[2, 2]).reshape(-1)]


__all__ = ["EFFECTS", "LEVELS", "Variant", "apply", "apply_h", "homography", "map_box", "plan"]
