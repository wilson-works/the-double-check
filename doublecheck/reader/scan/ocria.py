from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from typing import Final

from doublecheck.reader.scan import lines as L


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) / max(1.0, min(a[1] - a[0], b[1] - b[0]))


def _on_band(items: list[dict[str, object]], band: tuple[float, float, float, float]) -> list[dict[str, object]]:
    return [it for it in items if it.get("box") is not None and _overlap((float(it["box"][1]), float(it["box"][3])),
                                                                         (band[1], band[3])) >= 0.5]


def voter(other: list[dict[str, object]], amounts: bool = False) -> Callable[[list[L.Row]], None]:

    def vote(rows: list[L.Row]) -> None:
        for r in rows:
            if not r.figs or r.box is None:
                continue
            printed = [f for it in _on_band(other, r.box) for f in L.figs_of(str(it["text"]))]
            vals = [f.value for f in printed if f.value is not None]
            ids = [re.sub(r"\D", "", f.text) for f in printed if f.value is None]
            held = {h[0] for h in r.held}
            for i, f in enumerate(r.figs):
                if f.value is None:
                    mine = re.sub(r"\D", "", f.text)
                    if ids and mine and not any(mine in d or d in mine for d in ids):
                        r.id_unsure.add(i)
                elif amounts and i not in held and vals and f.value not in vals:
                    r.held.append((i, "differ"))
            r.held.sort()

    return vote


FORM: Final = re.compile(r"\bW-?\s?2\b.{0,12}Wage\s+and\s+Tax|\bForm\s+(?:1099|1098|1095|5498|W-?\s?[29]|1040)\b|"
                         r"(?<![\w-])1099\s?-\s?[A-Z]{2,4}\b|\bSchedule\s+K-?\s?1\b", re.I)
HEAD_WORDS: Final = 16


def is_form(items: list[dict[str, object]]) -> bool:
    return bool(FORM.search(" ".join(str(it["text"]) for it in items[:HEAD_WORDS])))


def _kept(pj: L.PageJudgment) -> int:
    return sum(1 for r in pj.rows for i, f in enumerate(r.figs) if f.value is not None and i not in {h[0] for h in r.held})


def judge(frame: list[dict[str, object]], ocr: list[dict[str, object]] | None,
          model_lines: list[str] | None) -> L.PageJudgment:
    if not ocr or model_lines is None:
        return L.judge(frame, model_lines)
    pj = L.judge(frame, model_lines, third=voter(ocr))
    if is_form(ocr):
        alt = L.judge(ocr, model_lines, third=voter(frame, amounts=True))
        if alt.status == "read" and _kept(alt) > _kept(pj):
            return alt
    return pj


class Pass:

    def __init__(self, pages: list[str], load: Callable[[str], object], store: object, seconds: dict[str, float]) -> None:
        self.pages, self.load, self.store, self.seconds = pages, load, store, seconds
        self.note = ""
        self.started = False
        self.thread: threading.Thread | None = None

    def start(self) -> Pass:
        todo = [p for p in self.pages if p not in self.store]
        if todo and not self.started:
            self.started = True
            self.seconds.setdefault("ocria", 0.0)
            self.thread = threading.Thread(target=self._run, args=(todo,), name="ocria", daemon=True)
            self.thread.start()
        return self

    def _run(self, todo: list[str]) -> None:
        from doublecheck.reader.scan import engines

        try:
            eng = engines.OCRia()
        except Exception as e:
            why = re.sub(r"^OCRia (?:cannot start|was not started): ", "", str(e).split("; missing:")[0])
            self.note = f"OCRia, the third scan reader, did not start because {why}, so the pages were read by the other two readers."
            return
        for p in todo:
            t = time.perf_counter()
            try:
                self.store.put(p, eng.read(self.load(p))[0])
            except Exception:
                self.store.put(p, None)
            self.seconds["ocria"] += time.perf_counter() - t

    def wait(self) -> str:
        if self.thread is not None:
            self.thread.join()
            self.thread = None
        return self.note


__all__ = ["Pass", "is_form", "judge", "voter"]
