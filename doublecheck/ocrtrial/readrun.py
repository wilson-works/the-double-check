from __future__ import annotations

import ctypes
import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from doublecheck.ocrtrial.draw import picture_path
from doublecheck.ocrtrial.key import key_hash, read_rows
from doublecheck.ocrtrial.shape import dump, load


def free_gb() -> float:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    m = MemoryStatus()
    m.dwLength = ctypes.sizeof(MemoryStatus)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullAvailPhys / 2**30


def picture_dpi(path: Path) -> float:
    from PIL import Image

    with Image.open(path) as im:
        d = im.info.get("dpi")
    return float(round(min(d))) if d else 0.0


def load_rgb(path: Path):
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def run(reader: str, key_dir: Path, pack: Path, out: Path, read_no: int, stop_gb: float = 4.0,
        limit: int | None = None, engine_factory: Callable[[], object] | None = None, mode: str = "page",
        device: str = "cpu", extra: dict[str, object] | None = None, max_wait_s: float = 1800.0,
        resume: Path | None = None) -> list[str]:
    out = Path(out)
    target = out / f"{reader}-read{read_no}.reads.jsonl"
    if target.exists():
        raise FileExistsError(f"{target} exists; each read is made once")
    out.mkdir(parents=True, exist_ok=True)
    from doublecheck.reader.scan import engines

    if engine_factory is None:
        engines.no_network()
    free_start = free_gb()
    t0 = time.perf_counter()
    eng = engine_factory() if engine_factory else engines.engine(reader)
    load_s = round(time.perf_counter() - t0, 2)
    free_loaded = free_gb()
    pics = [p for p in read_rows(key_dir, "pages.csv")]
    pages: list[dict[str, object]] = []
    items: list[dict[str, object]] = []
    lowest, secs, stopped, n_read = min(free_start, free_loaded), [], "", 0
    pauses, paused_s = 0, 0.0
    started = datetime.now().strftime("%Y-%m-%d %H:%M CDT")
    done: set[str] = set()
    if resume is not None:
        prev = load(resume)
        for pid, pg in prev.pages.items():
            if pg.get("status") == "read":
                done.add(pid)
                pages.append({"page": pid, "status": "read", "code": None})
                items += [{kk: v for kk, v in it.items() if kk != "type"} for it in prev.items.get(pid, [])]
        if prev.run.get("seconds_per_page") is not None:
            secs += [float(prev.run["seconds_per_page"])] * int(prev.run.get("pictures_read") or 0)
        lowest = min(lowest, float(prev.run.get("lowest_free_memory_gb") or 99))
        n_read = len(done)
    with (out / f"{reader}-raw-read{read_no}.jsonl").open("a", encoding="utf-8", newline="") as rawf:
        for p in pics:
            pid = p["page"]
            if pid in done:
                continue
            path = picture_path(pack, pid)
            if picture_dpi(path) < 300:
                pages.append({"page": pid, "status": "refused", "code": "below_300_dpi"})
                continue
            if stopped or (limit is not None and n_read >= limit):
                continue
            arr = load_rgb(path)
            t = time.perf_counter()
            got, raw = eng.read(arr)
            sec = time.perf_counter() - t
            secs.append(sec)
            n_read += 1
            pages.append({"page": pid, "status": "read", "code": None})
            items += [{"page": pid, **it} for it in got]
            rawf.write(json.dumps({"picture": path.relative_to(pack).as_posix(), "seconds": round(sec, 3),
                                   "raw": raw}, default=float) + "\n")
            rawf.flush()
            now = free_gb()
            lowest = min(lowest, now)
            if now < stop_gb:
                pauses += 1
                waited = 0.0
                while now < stop_gb + 0.5 and waited < max_wait_s:
                    time.sleep(15)
                    waited += 15
                    now = free_gb()
                paused_s += waited
                if now < stop_gb + 0.5:
                    stopped = (f"stopped: free RAM stayed under {stop_gb + 0.5} GB for {max_wait_s:.0f} s after "
                               f"{n_read} pictures")
    spp = round(sum(secs) / len(secs), 3) if secs else None
    head = {"reader": reader, "version": getattr(eng, "version", reader), "mode": mode, "read_no": read_no,
            "settings": {"repeat_guard": "not in this build", **dict(getattr(eng, "settings", {})), **(extra or {})},
            "key_sha256": key_hash(key_dir), "machine": "this computer", "device": device, "account": "made-up pack",
            "started": started, "ended": datetime.now().strftime("%Y-%m-%d %H:%M CDT"), "seconds_per_page": spp,
            "lowest_free_memory_gb": round(lowest, 2), "free_gb_before_load": round(free_start, 2),
            "free_gb_after_load": round(free_loaded, 2), "load_seconds": load_s, "pictures_read": n_read,
            "stopped": stopped, "memory_pauses": pauses, "paused_seconds": paused_s, "raw": str(out / f"{reader}-raw-read{read_no}.jsonl")}
    dump(target, head, pages, items)
    back = load(target)
    refused = sum(1 for pg in pages if pg["status"] == "refused")
    return [f"READ {reader} read {read_no}: {n_read} pictures read, {refused} refused by dpi, {sum(len(v) for v in back.items.values())} items; "
            f"{spp} s a page; load {load_s} s; free RAM {free_start:.2f} before load, {free_loaded:.2f} after, "
            f"lowest {lowest:.2f} GB; {pauses} memory pauses, {paused_s:.0f} s" +(f"; {stopped}" if stopped else ""), f"-> {target}"]


__all__ = ["free_gb", "load_rgb", "picture_dpi", "run"]
