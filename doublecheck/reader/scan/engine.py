from __future__ import annotations

import csv
import json
import os
import re
import socket
import subprocess
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Final

from doublecheck.reader.scan import home as scan_home
from doublecheck.reader.scan import lines as L

START_GB: Final = 6.3
STOP_GB: Final = 4.8
CARD_MB: Final = 4200
CLOSE_FIRST: Final = "Snipping Tool, Copilot, Phone Link or extra Chrome windows"
SWAP_SETTING: Final = "DOUBLECHECK_SCAN_MODEL"


def _swap() -> dict[str, object] | None:
    path = os.environ.get(SWAP_SETTING, "").strip()
    if not path:
        return None
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    sha = dict(d.get("sha256") or {})
    if not all(re.fullmatch(r"[0-9a-f]{64}", str(sha.get(k, ""))) for k in ("gguf", "mmproj")):
        raise ValueError(f"{SWAP_SETTING}: the swap file must give the sha256 of both the gguf and the mmproj")
    gguf, mmproj = Path(str(d["gguf"])), Path(str(d["mmproj"]))
    return {"runner": Path(str(d["runner"])) / ("llama-server.exe" if os.name == "nt" else "llama-server"),
            "dir": gguf.parent, "model": gguf.name, "mmproj": str(mmproj),
            "sha": {gguf.name: sha["gguf"], str(mmproj): sha["mmproj"]}, "ctx": str(int(d.get("ctx") or 4096)),
            "extra": tuple(str(x) for x in d.get("extra_args") or ())}


SWAP: Final = _swap()
RUNNER: Final = scan_home.runner() if SWAP is None else Path(SWAP["runner"])
MODEL_DIR: Final = scan_home.model_dir() if SWAP is None else Path(SWAP["dir"])
MODEL: Final = "Qwen3VL-4B-Instruct-Q4_K_M.gguf" if SWAP is None else str(SWAP["model"])
MMPROJ: Final = "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf" if SWAP is None else str(SWAP["mmproj"])
MODEL_SHA: Final = ({MODEL: "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a",
                     MMPROJ: "30ba2c7dd3127a4561b6cba9d13d0f711c91bdb38742e2f56d73c8cb596bd06d"}
                    if SWAP is None else dict(SWAP["sha"]))
FLAGS: Final = ("-ngl", "99", "-c", "4096" if SWAP is None else str(SWAP["ctx"]), "--parallel", "1", "--threads", "6",
                "-fa", "on", "--cache-type-k", "q8_0",
                "--cache-type-v", "q8_0", "--jinja", "--temp", "0", "--load-mode", "none", "--cache-ram", "0",
                "--no-webui",
                "--image-max-tokens", "1280",
                "--device", "CUDA0") + (() if SWAP is None else tuple(SWAP["extra"]))
_BY_CARD: Final = ("-ngl", "--threads", "--device")
ANY_CARD_FLAGS: Final = tuple(x for i, x in enumerate(FLAGS) if x not in _BY_CARD and (i == 0 or FLAGS[i - 1] not in _BY_CARD))
ANY_CARD_START_GB: Final = 6.0
ANY_CARD_STOP_GB: Final = 1.0
ANY_CARD_ANSWER_S: Final = 1800.0
PORTS: Final = range(8811, 8820)
WHOLE: Final = {
    "S0": "Scans are switched off for this run, so a person must read this page.",
    "S1": "This page was scanned under 300 dpi, so it is too blurred to read safely; please rescan it at 300 dpi.",
    "S4": "A reader failed on this page, so it was not read; a person must read it.",
    "L1": "The readers could not follow this page's lines (its layout), so a person must read it whole.",
    "R1": "The machine ran short of memory before this page was read; run the read again to finish it.",
    "S5": "This page was not read by two scan readers, and only what two readers print alike goes on to an AI seat, "
          "so a person must read it whole.",
    "S6": "A figure on this page could not be kept apart from an ID number the reader hid, so a person must read it "
          "whole.",
    "S7": "A figure on this page was read by one reader only. Read the page from its picture; its figure has no line "
          "here, so check it in the usual close and tell the team the page.",
    "W1": "The two readers did not agree on most of the words on this page, so a person must read it.",
}


def free_gb() -> float:
    from doublecheck.ocrtrial.readrun import free_gb as f

    return f()


def _port_free(port: int) -> bool:
    from doublecheck.reader.scan.engines import _REAL_SOCKET

    s = _REAL_SOCKET(socket.AF_INET, socket.SOCK_STREAM)
    try:
        return s.connect_ex(("127.0.0.1", port)) != 0
    finally:
        s.close()


class Server:

    def __init__(self, log: Path, runner: Path = RUNNER, models: Path = MODEL_DIR, model: str = MODEL,
                 mmproj: str = MMPROJ, sha: dict[str, str] | None = None, any_card: bool = False) -> None:
        self.log, self.runner, self.models = Path(log), Path(runner), Path(models)
        self.model, self.mmproj = model, mmproj
        self.sha = MODEL_SHA if sha is None else sha
        self.proc: subprocess.Popen[bytes] | None = None
        self.port = 0
        self.lowest = 99.0
        self.any_card = any_card
        self.start_gb, self.stop_gb = (ANY_CARD_START_GB, ANY_CARD_STOP_GB) if any_card else (START_GB, STOP_GB)

    def why_not(self, room: bool = True) -> str | None:
        if not self.runner.is_file():
            return "the model runner is not installed: " + scan_home.MISSING
        for f in (self.model, self.mmproj):
            if not (self.models / f).is_file():
                return "the picture model is not installed: " + scan_home.MISSING
        if not self.any_card:
            try:
                got = subprocess.run(["nvidia-smi", "--query-gpu=memory.total,memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=20, check=False)
                tot, used = (int(x) for x in got.stdout.strip().splitlines()[0].split(","))
                if room and tot - used < CARD_MB:
                    return (f"the graphics card had {tot - used:,} MB free and the model needs {CARD_MB:,} MB; close "
                            f"{CLOSE_FIRST} and run the same line again")
            except Exception:
                return "there is no graphics card"
        g = free_gb()
        if room and g < self.start_gb:
            return f"the machine had {g:.2f} GB of memory free and the model needs {self.start_gb:.2f} GB to start"
        return None

    def ready(self, check_hash: bool = True, room: bool = True) -> str | None:
        why = self.why_not(room)
        if why or not check_hash:
            return why
        from doublecheck.reader.scan.engines import sha256

        for f, want in self.sha.items():
            if sha256(self.models / f) != want:
                return "the model file differs from its recorded hash"
        return None

    def start(self, check_hash: bool = True) -> str | None:
        why = self.ready(check_hash)
        if why:
            return why
        self.port = next((p for p in PORTS if _port_free(p)), 0)
        if not self.port:
            return "no free local port for the model"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        out = self.log.open("ab")
        flags = 0x08000000 if os.name == "nt" else 0
        self.proc = subprocess.Popen([str(self.runner), "-m", str(self.models / self.model), "--mmproj",
                                      str(self.models / self.mmproj), "--host", "127.0.0.1", "--port", str(self.port),
                                      *(ANY_CARD_FLAGS if self.any_card else FLAGS)], stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        t0 = time.monotonic()
        while time.monotonic() - t0 < 240:
            if self.proc.poll() is not None:
                self.proc = None
                return "the model server stopped while loading"
            try:
                with opener(f"http://127.0.0.1:{self.port}/health", timeout=5) as r:
                    if r.status == 200:
                        break
            except Exception:
                pass
            time.sleep(1)
            g = free_gb()
            self.lowest = min(self.lowest, g)
            if g < self.stop_gb:
                self.stop()
                return f"free memory fell to {g:.1f} GB while the model loaded"
        else:
            self.stop()
            return "the model server did not answer within four minutes"
        return None

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=30)
            self.proc = None
        if self.port:
            t0 = time.monotonic()
            while not _port_free(self.port) and time.monotonic() - t0 < 30:
                time.sleep(0.5)

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


def band(arr, box: tuple[float, float, float, float], pad: float = 0.6):
    h = box[3] - box[1]
    y0 = max(0, int(box[1] - pad * h))
    y1 = min(arr.shape[0], int(box[3] + pad * h) + 1)
    return arr[y0:y1, :]


def _up(arr, f: float = 2.0):
    from PIL import Image
    import numpy as np

    img = Image.fromarray(arr)
    return np.asarray(img.resize((int(img.width * f), int(img.height * f)), Image.LANCZOS))


def read_page(arr, rapid, model, first: tuple[list[dict[str, object]], list[str] | None] | None = None,
              look_again: bool = True, looks: dict[str, object] | None = None,
              look_key: str = "") -> tuple[L.PageJudgment, dict[str, float]]:
    secs = {"frame": 0.0, "model": 0.0, "second_look": 0.0}
    if first is not None:
        items, mlines = first
    else:
        t = time.perf_counter()
        items = rapid.read(arr)[0]
        secs["frame"] = time.perf_counter() - t
        mlines = None
        if model is not None:
            t = time.perf_counter()
            mlines = [str(i["text"]) for i in model.read(arr)[0]]
            secs["model"] = time.perf_counter() - t
    pj = L.judge(items, mlines)
    if pj.status == "read" and model is not None and look_again:
        t = time.perf_counter()
        changed = False
        for r in pj.rows:
            if r.status != "held" or r.box is None:
                continue
            h = r.box[3] - r.box[1]
            key = f"{look_key}|{max(0, int(r.box[1] - 0.6 * h))}|{int(r.box[3] + 0.6 * h) + 1}"
            if looks is not None and key in looks:
                fitems, mcut = looks[key]
            else:
                cut = band(arr, r.box)
                fitems = rapid.read(_up(cut))[0]
                mcut = [str(i["text"]) for i in model.read(cut)[0]]
                if looks is not None:
                    looks[key] = (fitems, mcut)
            changed |= L.second_look(r, fitems, mcut)
        if changed:
            L.recheck(pj, one_reader=False)
        secs["second_look"] = time.perf_counter() - t
    return pj, secs


def line_id(sha: str, page: object, n: int) -> str:
    return f"{sha[:12]}-p{page}-l{n}"


def field_name(row: L.Row, i: int) -> str:
    amts = [k for k, f in enumerate(row.figs) if f.value is not None]
    if len(amts) >= 2 and i == amts[-1]:
        return "balance"
    if len(amts) >= 2 and i == amts[-2]:
        return "amount"
    return "amount" if len(amts) == 1 else f"figure {amts.index(i) + 1 if i in amts else i + 1}"


def _pools(r: L.Row | None) -> tuple[list[int], list[int]]:
    if r is None:
        return [], []
    held = {h[0] for h in r.held}
    return ([v for i, v in enumerate(L.values(r)) if v is not None and i not in held and i not in r.typed],
            [r.typed[i] for i in sorted(r.typed)])


def _model_line(ln: str, r: L.Row | None, pools: tuple[list[int], list[int]] | None = None,
                doubts: list[str] | None = None) -> str:
    from doublecheck.ocrtrial.amounts import fmt
    from doublecheck.reader.scan import idfence

    kept, typed = pools if pools is not None else _pools(r)
    id_digits = ([re.sub(r"\D", "", f.text) for f in r.figs if f.value is None]
                 if r is not None and r.other is not None else [])
    out, last = [], 0
    for at, f in L.figs_at(ln):
        if f.value is None or at < last:
            continue
        a, b = at, at + len(f.text)
        if f.value in kept:
            kept.remove(f.value)
            new = f.text
        elif (id_digits and not re.search(r"[,.]", f.text) and len(dg := re.sub(r"\D", "", f.text)) >= 4
              and any(dg in d for d in id_digits)):
            new = idfence.HIDDEN
            a, b = _id_run_span(ln, a, b, id_digits, max(last, 0))
            runs = L._BARE_RUN.finditer(r.text)
            if doubts is not None and any(L.edge_of_id(re.sub(r"\D", "", m.group()), dg) for m in runs):
                doubts.append(dg)
        elif typed:
            new = fmt(typed.pop(0))
        else:
            new = "[SCAN-HELD]"
        out += [ln[last:a], new]
        last = b
    out.append(ln[last:])
    return "".join(out)


def _id_run_span(ln: str, a: int, b: int, id_digits: list[str], floor: int) -> tuple[int, int]:
    run = "".join(id_digits)

    def ok(g: str) -> bool:
        return g in run

    while True:
        m = re.search(r"(?<![\d,.\-/\w])(\d+)[ ]{1,3}$", ln[floor:a])
        if not m or not ok(m.group(1)):
            break
        a = floor + m.start(1)
    while True:
        m = re.match(r"[ ]{1,3}(\d+)(?![\d,.\-/\w])", ln[b:])
        if not m or not ok(m.group(1)):
            break
        b += m.end(1)
    return a, b


def page_text(pj: L.PageJudgment, sha: str, page: object) -> str:
    from doublecheck.reader.scan import idfence

    if pj.lines is not None:
        by_line = {j: r for r in pj.rows for j in (r.line_nos or ([r.line_no] if r.line_no >= 0 else []))}
        pools = {id(r): _pools(r) for r in by_line.values()}
        text = [idfence.hide(_model_line(ln, by_line.get(j), pools.get(id(by_line.get(j)))), by_line.get(j))
                for j, ln in enumerate(pj.lines)]
        rest = [r for r in pj.rows if r.figs and r.line_no < 0]
        return "\n".join(text + [_frame_line(r) for r in rest]) + "\n"
    return "\n".join(_frame_line(r) for r in pj.rows) + "\n"


def unlisted_held(pj: L.PageJudgment) -> int:
    if pj.lines is None:
        return 0
    by_line = {j: r for r in pj.rows for j in (r.line_nos or ([r.line_no] if r.line_no >= 0 else []))}
    pools = {id(r): _pools(r) for r in by_line.values()}
    per_row: dict[int, int] = {}
    loose = 0
    for j, ln in enumerate(pj.lines):
        r = by_line.get(j)
        n = _model_line(ln, r, pools.get(id(r))).count("[SCAN-HELD]")
        if r is None:
            loose += n
        else:
            per_row[id(r)] = per_row.get(id(r), 0) + n
    listed = {id(r): sum(1 for i, _w in r.held if r.figs[i].value is not None and i not in r.typed)
              for r in by_line.values()}
    return loose + sum(max(0, n - listed.get(k, 0)) for k, n in per_row.items())


def amount_id_doubts(pj: L.PageJudgment) -> int:
    if pj.lines is None:
        return 0
    by_line = {j: r for r in pj.rows for j in (r.line_nos or ([r.line_no] if r.line_no >= 0 else []))}
    pools = {id(r): _pools(r) for r in by_line.values()}
    doubts: list[str] = []
    for j, ln in enumerate(pj.lines):
        _model_line(ln, by_line.get(j), pools.get(id(by_line.get(j))), doubts)
    return len(doubts)


def _figures_swallowed(rows: list[L.Row], text: str) -> bool:
    from collections import Counter

    from doublecheck.ocrtrial.amounts import fmt

    want: Counter[str] = Counter()
    for r in rows:
        held = {h[0] for h in r.held}
        for i, f in enumerate(r.figs):
            if i in r.typed:
                want[fmt(r.typed[i])] += 1
            elif f.value is not None and i not in held:
                want[f.text] += 1
    return any(len(re.findall(r"(?<![\d.,])" + re.escape(t) + r"(?![\d])", text)) < n for t, n in want.items())


def _frame_line(r: L.Row) -> str:
    from doublecheck.reader.scan import idfence

    s = r.text
    if r.figs:
        held = {h[0] for h in r.held}
        pos = 0
        for i, f in enumerate(r.figs):
            at = s.find(f.orig, pos)
            if at < 0:
                if i in held:
                    s = "[SCAN-HELD]"
                    break
                continue
            if i in held:
                new = "[SCAN-HELD]"
            elif i in r.typed:
                from doublecheck.ocrtrial.amounts import fmt

                new = fmt(r.typed[i])
            else:
                new = f.text
            s = s[:at] + new + s[at + len(f.orig):]
            pos = at + len(new)
    return idfence.hide(s, r)


def _row_dict(r: L.Row) -> dict[str, object]:
    d = asdict(r)
    d["held"] = [list(h) for h in r.held]
    d["typed"] = {str(k): v for k, v in r.typed.items()}
    d["id_unsure"] = sorted(r.id_unsure)
    return d


def _row_of(d: dict[str, object]) -> L.Row:
    figs = [L.Fig(f["text"], f["value"], tuple(f["box"]) if f["box"] else None, f["orig"]) for f in d["figs"]]
    other = None if d["other"] is None else [L.Fig(f["text"], f["value"]) for f in d["other"]]
    return L.Row(n=int(d["n"]), text=str(d["text"]), figs=figs, box=tuple(d["box"]) if d["box"] else None,
                 other=other, other_text=d.get("other_text"), line_no=int(d.get("line_no", -1)),
                 line_nos=[int(x) for x in d.get("line_nos") or []],
                 status=str(d["status"]), held=[tuple(h) for h in d["held"]], proved=bool(d["proved"]),
                 second=str(d["second"]), typed={int(k): int(v) for k, v in dict(d["typed"]).items()},
                 id_unsure=set(d.get("id_unsure") or []))


def _load_pictures(qd: Path, strips: list[dict[str, object]]):
    import numpy as np

    from doublecheck.ocrtrial.readrun import load_rgb

    arrs = [load_rgb(qd / str(s["png"])) for s in strips]
    if len(arrs) == 1:
        return arrs[0]
    w = max(a.shape[1] for a in arrs)
    return np.vstack([np.pad(a, ((0, 0), (0, w - a.shape[1]), (0, 0)), constant_values=255) for a in arrs])


def read_scans(work: str | Path, mode: str = "off", *, client_code: str = "", look_again: bool = True,
               runner: Path = RUNNER, models: Path = MODEL_DIR, hybrid: bool = False,
               review_text: bool = False, ocria: bool = True, alone: bool = False) -> dict[str, object]:
    from doublecheck.ocrtrial.readrun import picture_dpi
    from doublecheck.reader.scan import engines
    from doublecheck.reader.scan.pair import pages_of

    if mode not in ("off", "cpu", "pair"):
        raise ValueError("mode is off, cpu or pair")
    work = Path(work)
    qd = work / "scan-queue"
    queue = json.loads((qd / "queue.json").read_text(encoding="utf-8"))
    side = Path(str(work) + ".scan-held")
    state_dir = side / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    from doublecheck.reader.scan import phased

    t_all = time.perf_counter()
    groups = {f"{e['source_sha256']}-p{e['page']}": (e, s) for e, s in pages_of(queue)}
    readable = []
    for name, (_e, strips) in groups.items():
        dpi = min(float(s.get("dpi") or picture_dpi(qd / str(s["png"]))) for s in strips)
        if mode != "off" and round(dpi) >= 300:
            readable.append(name)
    info: dict[str, object] = {"mode_used": mode, "fallback": None, "lowest_free_ram_gb": round(free_gb(), 2),
                               "seconds": {}, "model_unread": []}
    kept = phased.Store(side / "readings" / "model.jsonl") if mode == "pair" else None
    model_left = kept is not None and any(n not in kept for n in readable)
    own: dict[str, bool] = {"any_card": True} if alone else {}
    why = Server(side / "server.log", runner, models, **own).ready(room=False) if model_left else None
    if why:
        info.update(mode_used="cpu", fallback=phased.not_started(why), model_unread=list(readable))
    elif mode == "pair" and readable:
        engines.no_network()
        info = phased.run(readable, lambda n: _load_pictures(qd, groups[n][1]), mode, side / "readings",
                          free_gb=free_gb, start_gb=ANY_CARD_START_GB if alone else START_GB,
                          stop_gb=ANY_CARD_STOP_GB if alone else STOP_GB,
                          server_factory=lambda: Server(side / "server.log", runner, models, **own), look_again=look_again,
                          hybrid=hybrid, ocria=ocria and (not alone or _ocria_here()),
                          **({"answer_s": ANY_CARD_ANSWER_S} if alone else {}))
    used, fallback = str(info["mode_used"]), info["fallback"]
    unread = set(info["model_unread"])
    stores = [phased.Store(side / "readings" / f) for f in ("frame.jsonl", "model.jsonl", "mcut.jsonl", "fcut.jsonl", "ocria.jsonl")]
    n_unread = 0
    for name, (e, strips) in groups.items():
        st: dict[str, object] = {"source_sha256": e["source_sha256"], "page": e["page"]}
        if mode == "off":
            st.update(status="whole", code="S0", mode="off")
        elif name not in readable:
            st.update(status="whole", code="S1", mode=mode)
        elif mode == "cpu" or used != "pair" or name in unread:
            st.update(status="whole", code="S5", mode="cpu")
            n_unread += 1 if mode == "pair" else 0
            if review_text:
                st["review_lines"] = _review_lines(name, stores)
        else:
            pmode = "pair"
            pj = phased.judge(name, stores[0], stores[1] if pmode == "pair" else None, stores[2], stores[3],
                              look_again, hybrid=hybrid, ocria=stores[4])
            st["mode"] = pmode
            if pj.status != "read":
                st.update(status="whole", code=pj.code)
                if review_text:
                    st["review_lines"] = _review_lines(name, stores)
            else:
                st.update(status="read", code=None, statement=pj.statement, rows=[_row_dict(r) for r in pj.rows],
                          lines=pj.lines)
                if review_text:
                    st["review_lines"] = _review_lines(name, stores)
                held = [r for r in pj.rows if r.status == "held" and r.box is not None]
                if held:
                    arr = _load_pictures(qd, strips)
                    for r in held:
                        _save_cut(arr, r.box, side / f"{line_id(str(e['source_sha256']), e['page'], r.n)}.png")
        p = state_dir / f"{name}.json"
        if p.is_file() and json.loads(p.read_text(encoding="utf-8")).get("answered"):
            continue
        tmp = state_dir / f"{name}.json.part"
        tmp.write_text(json.dumps(st) + "\n", encoding="utf-8", newline="\n")
        tmp.replace(p)
    lowest = float(info["lowest_free_ram_gb"])
    res = assemble(work, client_code, review_text=review_text)
    res["pass_seconds"] = {k: round(v, 1) for k, v in dict(info["seconds"]).items()}
    res["model_unread"] = n_unread
    res.update(mode_asked=mode, mode_used=used, fallback=fallback, lowest_free_ram_gb=round(lowest, 2),
               seconds=round(time.perf_counter() - t_all, 1), ocria_note=info.get("ocria"))
    res["summary"] = (f"Scans: {res['pages']} pages, {res['pages_read']} read line by line, {res['pages_to_person']} "
                      f"for a person to read whole, {res['lines_to_person']} lines for a person to type one figure."
                      + (f" {fallback}" if fallback else ""))
    rec = json.loads((work / "scan-read.json").read_text(encoding="utf-8"))
    rec.update({k: res[k] for k in ("mode_asked", "mode_used", "fallback", "lowest_free_ram_gb", "seconds", "ocria_note")})
    rec["client_code"] = client_code
    (work / "scan-read.json").write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8", newline="\n")
    return res


def _ocria_here() -> bool:
    from doublecheck.reader.scan.engines import OCRIA_SHA

    return all((scan_home.ocria_dir() / f).is_file() for f in OCRIA_SHA)


def _review_lines(name: str, stores: list[object]) -> list[str]:
    frames, models = stores[0], stores[1]
    if name in models and models[name]:
        return [str(x) for x in models[name]]
    if name in frames and frames[name]:
        return [str(it["text"]) for it in frames[name]]
    return []


def _save_cut(arr, box, path: Path) -> None:
    from PIL import Image

    img = Image.fromarray(band(arr, box, 0.5))
    if img.width > 2400:
        f = 2400 / img.width
        img = img.resize((2400, max(1, int(img.height * f))), Image.LANCZOS)
    img.save(path, format="PNG")


COLUMNS: Final = ("client_code", "source_file", "place", "original_line", "why_held", "answer", "line_id", "picture",
                  "field", "readings")


def assemble(work: Path, client_code: str = "", review_text: bool = False) -> dict[str, object]:
    work = Path(work)
    side = Path(str(work) + ".scan-held")
    states = sorted((side / "state").glob("*.json"))
    tdir = work / "scan-text"
    tdir.mkdir(exist_ok=True)
    record, whole, held_rows = [], [], []
    typed = kept = 0
    for p in states:
        st = json.loads(p.read_text(encoding="utf-8"))
        sha, page = str(st["source_sha256"]), st["page"]
        name = f"{sha}-p{page}"
        rec = {"source_sha256": sha, "page": page, "status": st["status"], "code": st.get("code"),
               "mode": st.get("mode"), "seconds": st.get("seconds"), "steps": st.get("steps", {})}
        lines = st.get("review_lines") or []
        if review_text and st["status"] != "read" and st["code"] not in ("S0", "S1") and any(str(x).strip() for x in lines):
            (tdir / f"{name}.txt").write_text(chr(10).join(str(x) for x in lines) + chr(10), encoding="utf-8", newline=chr(10))
            rec.update(status="read", review_code=st["code"])
            record.append(rec)
            continue
        if st["status"] != "read":
            whole.append({"source_sha256": sha, "page": page, "code": st["code"], "why": WHOLE[str(st["code"])]})
            record.append(rec)
            continue
        rows = [_row_of(d) for d in st["rows"]]
        pj = L.PageJudgment("read", None, rows, bool(st.get("statement")), st.get("lines"))
        text = page_text(pj, sha, page)
        if _figures_swallowed(rows, text) or amount_id_doubts(pj):
            if review_text:
                (tdir / f"{name}.txt").write_text(text, encoding="utf-8", newline=chr(10))
                rec.update(status="read", review_code="S6")
                record.append(rec)
                continue
            whole.append({"source_sha256": sha, "page": page, "code": "S6", "why": WHOLE["S6"]})
            rec.update(status="whole", code="S6")
            record.append(rec)
            continue
        if unlisted_held(pj):
            if review_text:
                (tdir / f"{name}.txt").write_text(text, encoding="utf-8", newline=chr(10))
                rec.update(status="read", review_code="S7")
                record.append(rec)
                continue
            whole.append({"source_sha256": sha, "page": page, "code": "S7", "why": WHOLE["S7"]})
            rec.update(status="whole", code="S7")
            record.append(rec)
            continue
        (tdir / f"{name}.txt").write_text(text, encoding="utf-8", newline="\n")
        fr = [r for r in rows if r.figs]
        n_held = 0
        for r in fr:
            hi = {h[0]: h[1] for h in r.held}
            kept += sum(1 for i, f in enumerate(r.figs) if f.value is not None and i not in hi and i not in r.typed)
            typed += len(r.typed)
            if not hi:
                continue
            n_held += 1
            lid = line_id(sha, page, r.n)
            shown = r.text
            for i, f in enumerate(r.figs):
                if i in hi:
                    o = r.other[i].text if r.other is not None and len(r.other) == len(r.figs) else ""
                    shown = shown.replace(f.orig, "{?" + f.text + "|" + o + "?}", 1)
            for i, why in sorted(hi.items()):
                o = r.other[i].text if r.other is not None and len(r.other) == len(r.figs) else ""
                held_rows.append({"client_code": client_code, "source_file": sha[:12], "place": f"p{page} line {r.n}",
                                  "original_line": shown, "why_held": L.WHY[why], "answer": "", "line_id": lid,
                                  "picture": f"{side.name}/{lid}.png", "field": field_name(r, i),
                                  "readings": f"{r.figs[i].text}|{o}"})
        rec.update(rows=len(fr), rows_held=n_held, statement=bool(st.get("statement")),
                   second_look_kept=sum(1 for r in fr if r.second == "kept"), typed_by_person=sum(len(r.typed) for r in fr))
        record.append(rec)
    (work / "scan-refused.json").write_text(json.dumps(whole, indent=1) + "\n", encoding="utf-8", newline="\n")
    (work / "scan-read.json").write_text(json.dumps({"client_code": client_code, "pages": record}, indent=1) + "\n", encoding="utf-8", newline="\n")
    tmp = Path(str(work) + ".scan-held.csv.part")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(held_rows)
    tmp.replace(Path(str(work) + ".scan-held.csv"))
    return {"pages": len(record), "pages_read": sum(1 for r in record if r["status"] == "read"),
            "pages_to_person": len(whole), "lines_to_person": len({h["line_id"] for h in held_rows}),
            "figures_to_person": len(held_rows), "amounts_kept": kept, "typed_by_person": typed}


def apply_answers(work: str | Path) -> dict[str, int]:
    from doublecheck.ocrtrial.amounts import strict

    work = Path(work)
    side = Path(str(work) + ".scan-held")
    with Path(str(work) + ".scan-held.csv").open(encoding="utf-8", newline="") as f:
        every = list(csv.DictReader(f))
    client_code = next((r["client_code"] for r in every if r.get("client_code")), "") or str(
        json.loads((work / "scan-read.json").read_text(encoding="utf-8")).get("client_code") or "")
    got = [r for r in every if (r.get("answer") or "").strip()]
    taken = bad = 0
    by_page: dict[str, list[dict[str, str]]] = {}
    for a in got:
        lid = a["line_id"]
        sha12, rest = lid.split("-p", 1)
        by_page.setdefault(sha12 + "|" + rest.rsplit("-l", 1)[0], []).append(a)
    for p in sorted((side / "state").glob("*.json")):
        st = json.loads(p.read_text(encoding="utf-8"))
        key = str(st["source_sha256"])[:12] + "|" + str(st["page"])
        if key not in by_page or st["status"] != "read":
            continue
        rows = [_row_of(d) for d in st["rows"]]
        for a in by_page[key]:
            n = int(a["line_id"].rsplit("-l", 1)[1])
            r = next((x for x in rows if x.n == n), None)
            v = strict(a["answer"])
            if r is None or v is None:
                bad += 1
                continue
            idx = [i for i, _w in r.held if field_name(r, i) == a["field"]]
            if not idx:
                bad += 1
                continue
            r.typed[idx[0]] = v
            taken += 1
        pj = L.PageJudgment("read", None, rows, bool(st.get("statement")), st.get("lines"))
        L.recheck(pj, one_reader=st.get("mode") != "pair")
        st["rows"] = [_row_dict(r) for r in rows]
        st["answered"] = True
        p.write_text(json.dumps(st) + "\n", encoding="utf-8", newline="\n")
    res = assemble(work, client_code)
    return {"typed_taken": taken, "typed_refused": bad, "lines_still_held": int(res["lines_to_person"])}


__all__ = ["COLUMNS", "START_GB", "STOP_GB", "Server", "WHOLE", "apply_answers", "assemble", "read_page", "read_scans"]
