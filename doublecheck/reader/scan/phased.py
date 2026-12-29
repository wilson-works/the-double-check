from __future__ import annotations

import gc
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final

from doublecheck.reader.scan import lines as L, ocria as O, turn


def _door(server: object) -> str:
    sha = getattr(server, "sha", None)
    return str(sha.get(getattr(server, "model", ""), "")) if isinstance(sha, dict) else ""


FRAME_GB: Final = 5.0
UP: Final = 2.0


class Store:

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.d: dict[str, object] = {}
        if self.path.is_file():
            for ln in self.path.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    try:
                        rec = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    self.d[rec["k"]] = rec["v"]

    def __contains__(self, k: str) -> bool:
        return k in self.d

    def __getitem__(self, k: str) -> object:
        return self.d[k]

    def put(self, k: str, v: object) -> None:
        self.d[k] = v
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"k": k, "v": v}) + "\n")


WAIT_S: Final = 900.0
POLL_S: Final = 5.0


def _paused(waited: list, carried: bool = True) -> str:
    if not waited[1]:
        return ""
    mins = round(float(waited[0]) / 60)
    span = "less than a minute" if float(waited[0]) < 60 else f"{max(1, mins)} minute{'s' if max(1, mins) != 1 else ''}"
    if not carried:
        return f" It waited {span} for free memory first (at most 15)."
    times = "once" if waited[1] == 1 else f"{waited[1]} times"
    return f" The picture model paused {times} to wait for free memory ({span} in all, at most 15) and carried on by itself."


def not_started(why: str) -> str:
    return (f"The second scan reader could not start, because {why}; so the pages go to a person whole (what one "
            "reader prints never goes on).")


def _end(oc: O.Pass | None, out: dict[str, object]) -> None:
    if oc is not None:
        oc.start()
        out["ocria"] = oc.wait() or None


def cut_key(page: str, r: L.Row) -> str:
    h = r.box[3] - r.box[1]
    return f"{page}|{max(0, int(r.box[1] - 0.6 * h))}|{int(r.box[3] + 0.6 * h) + 1}"


def held_rows(pj: L.PageJudgment) -> list[L.Row]:
    return [r for r in pj.rows if r.status == "held" and r.box is not None]


def sum_proved(frames: Store, page: str) -> bool:
    if frames[page] is None:
        return False
    pj = L.judge(frames[page], None)
    return pj.status == "read" and pj.statement and not held_rows(pj) and \
        not any(r.status == "held" for r in pj.rows)


def judge(page: str, frames: Store, models: Store | None, mcuts: Store | None, fcuts: Store | None,
          look_again: bool = True, hybrid: bool = False, ocria: Store | None = None) -> L.PageJudgment:
    if frames[page] is None:
        return L.PageJudgment("whole", "S4", [])
    if hybrid and sum_proved(frames, page):
        return L.judge(frames[page], None)
    mlines = models[page] if models is not None and page in models else None
    pj = O.judge(frames[page], ocria[page] if ocria is not None and page in ocria else None, mlines)
    if mlines is None:
        return pj
    if pj.status != "read" or not look_again:
        return pj
    changed = False
    for r in held_rows(pj):
        k = cut_key(page, r)
        if mcuts is not None and fcuts is not None and k in mcuts and k in fcuts:
            c = L.row_centre(r)
            centre = None if c is None else (c - int(k.split("|")[-2])) * UP
            changed |= L.second_look(r, fcuts[k], mcuts[k], centre)
    if changed:
        L.recheck(pj, one_reader=False)
    return pj


def run(pages: list[str], load: Callable[[str], object], mode: str, store: Path, *, free_gb: Callable[[], float],
        start_gb: float, stop_gb: float, server_factory: Callable[[], object] | None,
        look_again: bool = True, hybrid: bool = False, wait_s: float | None = None, ocria: bool = False,
        answer_s: float = 300.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic) -> dict[str, object]:
    from doublecheck.reader.scan import engine as E, engines

    store = Path(store)
    frames = Store(store / "frame.jsonl")
    models, mcuts, fcuts = Store(store / "model.jsonl"), Store(store / "mcut.jsonl"), Store(store / "fcut.jsonl")
    out: dict[str, object] = {"mode_used": mode, "fallback": None, "lowest_free_ram_gb": round(free_gb(), 2),
                              "seconds": {"frame": 0.0, "model": 0.0, "model_cuts": 0.0, "second_look": 0.0},
                              "model_unread": []}
    secs: dict[str, float] = out["seconds"]

    def low() -> float:
        g = free_gb()
        out["lowest_free_ram_gb"] = round(min(float(out["lowest_free_ram_gb"]), g), 2)
        return g

    limit = WAIT_S if wait_s is None else float(wait_s)
    spent = [0.0]
    waited = [0.0, 0]

    def left(t0: float) -> float:
        return limit - spent[0] - (clock() - t0)

    def wait_for_memory(t0: float) -> bool:
        while low() < start_gb:
            if left(t0) <= 0:
                return False
            sleep(max(0.0, min(POLL_S, left(t0))))
        return left(t0) > 0

    def start(server: object, t0: float | None = None) -> str | None:
        began = t0
        try:
            while True:
                why = server.start()
                if not why or "memory" not in why:
                    return why
                if began is None:
                    began = clock()
                    waited[1] += 1
                if left(began) <= 0 or not wait_for_memory(began):
                    return why
                sleep(max(0.0, min(POLL_S, left(began))))
                if left(began) <= 0:
                    return why
        finally:
            if began is not None:
                spent[0] += clock() - began
                waited[0] = spent[0]

    todo = [p for p in pages if p not in frames]
    if todo:
        rapid = engines.Rapid()
        for p in todo:
            t = time.perf_counter()
            try:
                frames.put(p, rapid.read(load(p))[0])
            except Exception:
                frames.put(p, None)
            secs["frame"] += time.perf_counter() - t
            low()
        del rapid
        gc.collect()
    oc = O.Pass(pages, load, Store(store / "ocria.jsonl"), secs) if ocria and mode == "pair" else None
    if mode != "pair":
        return out
    need = []
    for p in pages:
        if frames[p] is None or (hybrid and sum_proved(frames, p)):
            continue
        if p not in models:
            need.append(p)
        elif look_again and any(cut_key(p, r) not in mcuts
                                for r in held_rows(L.judge(frames[p], models[p]))):
            need.append(p)
    need.sort(key=lambda p: p in models)
    if need:
        server = server_factory() if server_factory else None
        engines.loopback_only()
        held = None
        if server is not None:
            t_turn = clock()
            held = turn.take(left(t_turn), sleep=sleep, clock=clock)
            spent[0] += clock() - t_turn
        try:
            why = (turn.BUSY if held is None else start(server)) if server is not None else "there is no model server on this machine"
        except BaseException:
            if held is not None:
                held.release()
            raise
        if why:
            if held is not None:
                held.release()
            out.update(mode_used="cpu", fallback=not_started(why) + _paused(waited, carried=False))
            out["model_unread"] = [p for p in pages if p not in models]
            _end(oc, out)
            return out
        try:
            engines.loopback_only()
            if oc is not None:
                oc.start()
            from doublecheck.reader.scan.model import ModelReader

            waits = {} if answer_s == 300.0 else {"timeout": answer_s}
            m = ModelReader(server.port, "qwen3vl-4b", "Qwen3-VL-4B-Instruct Q4_K_M", door=_door(server), **waits)
            engines.loopback_only()
            for p in need:
                g = low()
                if g < stop_gb:
                    server.stop()
                    t0 = clock()
                    waited[1] += 1
                    if wait_for_memory(t0):
                        why = start(server, t0)
                    else:
                        spent[0] += clock() - t0
                        waited[0] = spent[0]
                        why = f"free memory stayed under {start_gb:.1f} GB"
                    if why:
                        out["fallback"] = (f"The model was stopped part way, because free memory fell to {g:.1f} GB "
                                           f"({why}); the pages it did not read go to a person whole. Free memory "
                                           "and run the same line again: it reads only those pages.")
                        break
                    m = ModelReader(server.port, "qwen3vl-4b", "Qwen3-VL-4B-Instruct Q4_K_M", door=_door(server), **waits)
                    engines.loopback_only()
                arr = load(p)
                if p not in models:
                    t = time.perf_counter()
                    try:
                        got, raw = m.read(arr)
                        if any(isinstance(x, dict) and x.get("finish") == "length" for x in raw or []):
                            got = ModelReader(server.port, "qwen3vl-4b", "Qwen3-VL-4B-Instruct Q4_K_M", tiles=3,
                                              door=_door(server), **waits).read(arr)[0]
                        models.put(p, [str(i["text"]) for i in got])
                    except Exception:
                        continue
                    secs["model"] += time.perf_counter() - t
                if not look_again:
                    continue
                for r in held_rows(L.judge(frames[p], models[p])):
                    k = cut_key(p, r)
                    if k in mcuts:
                        continue
                    t = time.perf_counter()
                    try:
                        mcuts.put(k, [str(i["text"]) for i in m.read(E.band(arr, r.box))[0]])
                    except Exception:
                        pass
                    secs["model_cuts"] += time.perf_counter() - t
                    if low() < stop_gb:
                        break
        finally:
            try:
                server.stop()
            finally:
                held.release()
            out["lowest_free_ram_gb"] = round(min(float(out["lowest_free_ram_gb"]),
                                                  getattr(server, "lowest", 99.0)), 2)
    out["model_unread"] = [p for p in pages if frames[p] is not None and p not in models
                           and not (hybrid and sum_proved(frames, p))]
    if out["model_unread"] and not out["fallback"]:
        out["fallback"] = "The model could not read some pages, so they go to a person whole."
    if waited[1] and not str(out["fallback"] or "").startswith("The model was stopped"):
        note = _paused(waited).strip()
        out["fallback"] = f"{out['fallback']} {note}" if out["fallback"] else note
    if oc is not None:
        oc.start()
    if look_again:
        cuts = [(p, r) for p in pages if frames[p] is not None and p in models
                for r in held_rows(L.judge(frames[p], models[p])) if cut_key(p, r) in mcuts
                and cut_key(p, r) not in fcuts]
        if cuts:
            rapid = engines.Rapid()
            last, arr = None, None
            for p, r in cuts:
                if p != last:
                    arr, last = load(p), p
                t = time.perf_counter()
                try:
                    fcuts.put(cut_key(p, r), rapid.read(E._up(E.band(arr, r.box), UP))[0])
                except Exception:
                    pass
                secs["second_look"] += time.perf_counter() - t
                low()
            del rapid
            gc.collect()
    _end(oc, out)
    return out


__all__ = ["FRAME_GB", "POLL_S", "Store", "WAIT_S", "cut_key", "held_rows", "judge", "not_started", "run"]
