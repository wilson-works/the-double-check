from __future__ import annotations

import base64
import hashlib
import io
import json
import time
import urllib.request
from typing import Final

from doublecheck.reader.scan import engines

MAX_PIXELS: Final = 1_310_720
MAX_SIDE: Final = 1568
OVERLAP: Final = 120
PROMPT: Final = ("Transcribe every line of text on this scanned page, top to bottom, exactly as printed. Keep every "
                 "number, sign, parenthesis, comma and decimal point exactly as printed. Put each printed line on its "
                 "own line, with the parts of a table row separated by two spaces. Print only the transcription, "
                 "nothing else.")

def _scaled_png(img) -> bytes:
    from PIL import Image

    w, h = img.size
    f = min(1.0, (MAX_PIXELS / (w * h)) ** 0.5, MAX_SIDE / max(w, h))
    if f < 1.0:
        img = img.resize((max(1, int(w * f)), max(1, int(h * f))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def strips(img, n: int):
    w, h = img.size
    step = h / n
    return [img.crop((0, max(0, int(i * step) - (OVERLAP if i else 0)), w,
                      min(h, int((i + 1) * step) + (OVERLAP if i < n - 1 else 0)))) for i in range(n)]


def merge_lines(parts: list[list[str]]) -> list[str]:
    out: list[str] = []
    for part in parts:
        best = 0
        for k in range(min(len(out), len(part), 6), 0, -1):
            if [x.strip() for x in out[-k:]] == [x.strip() for x in part[:k]]:
                best = k
                break
        out += part[best:]
    return out


DOOR_KEEP_DAYS: Final = 90


def door_line(model_sha: str, png: bytes, text: str, outcome: str, ms: int) -> None:
    from doublecheck.reader.scan import home as scan_home

    folder = scan_home.home() / "door-log"
    line = (f"{time.strftime('%Y-%m-%d %H:%M')} CDT | caller double-check | job scan-pair | model sha256:{model_sha} | "
            f"in sha256:{hashlib.sha256(png).hexdigest()} | out sha256:{hashlib.sha256(text.encode()).hexdigest()} | "
            f"outcome {outcome} | {ms} ms\n")
    try:
        folder.mkdir(exist_ok=True)
        with (folder / f"{time.strftime('%Y-%m-%d')}.log").open("a", encoding="utf-8") as f:
            f.write(line)
        cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - DOOR_KEEP_DAYS * 86400))
        for old in folder.glob("????-??-??.log"):
            if old.stem < cutoff:
                old.unlink()
    except OSError:
        pass


class ModelReader:
    def __init__(self, port: int, name: str, version: str, tiles: int = 1, max_tokens: int = 3000, prompt: str = "",
                 timeout: float = 300.0, door: str = "") -> None:
        self.door = door
        self.prompt = prompt or PROMPT
        engines.loopback_only()
        self.url = f"http://127.0.0.1:{port}/v1/chat/completions"
        self.name, self.tiles, self.max_tokens, self.timeout = name, tiles, max_tokens, timeout
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        self.version = version
        self.settings = {"port": port, "tiles": tiles, "overlap_px": OVERLAP if tiles > 1 else 0,
                         "max_pixels": MAX_PIXELS, "max_side": MAX_SIDE, "temperature": 0, "max_tokens": max_tokens,
                         "prompt_sha256": __import__("hashlib").sha256(self.prompt.encode()).hexdigest(), "prompt": self.prompt[:40]}

    def _ask(self, png: bytes) -> tuple[str, dict[str, object]]:
        body = {"model": self.name, "temperature": 0, "top_k": 1, "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
                    {"type": "text", "text": self.prompt}]}]}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        t0 = time.monotonic()
        try:
            with self._open(req, timeout=self.timeout) as r:
                got = json.loads(r.read().decode("utf-8"))
            text = str(got["choices"][0]["message"].get("content") or "")
        except Exception:
            if self.door:
                door_line(self.door, png, "", "error", int((time.monotonic() - t0) * 1000))
            raise
        if self.door:
            door_line(self.door, png, text, "ok", int((time.monotonic() - t0) * 1000))
        return text, {"finish": got["choices"][0].get("finish_reason"), "usage": got.get("usage", {})}

    def read(self, arr) -> tuple[list[dict[str, object]], object]:
        from PIL import Image

        img = Image.fromarray(arr)
        pieces = strips(img, self.tiles) if self.tiles > 1 else [img]
        parts, raw = [], []
        for p in pieces:
            text, meta = self._ask(_scaled_png(p))
            parts.append([ln for ln in text.splitlines() if ln.strip()])
            raw.append({"text": text, **meta})
        lines = merge_lines(parts)
        return [{"text": ln, "box": None, "conf": None} for ln in lines], raw


__all__ = ["MAX_PIXELS", "ModelReader", "PROMPT", "door_line", "merge_lines", "strips"]
