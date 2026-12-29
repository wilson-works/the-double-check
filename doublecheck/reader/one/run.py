from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from doublecheck.reader.model import letters, refuse

EXIT: Final = {"ok": 0, "check_failed": 1, "refused_to_start": 2, "unexpected": 3, "nothing_ready": 4}
TOOL: Final = "double-check-run/1"
MARK: Final = ".intake-run-partial"
SCAN_MODES: Final = ("off", "cpu", "pair")
SCAN_FILES: Final = ("scan-read.json", "scan-refused.json", "scan-progress.jsonl")
OFF_WHY: Final = "Scans were not read in this run (scans were switched off), so a person must read this page."
NO_READER_WHY: Final = "The scan readers could not start on this computer, so a person must read this page."


class StartRefused(Exception):
    ...


@dataclass
class RunResult:
    exit: int
    report: str
    out: Path
    already_done: bool = False
    sources: list[object] = field(default_factory=list)
    counts: dict[str, object] = field(default_factory=dict)


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fingerprint(in_dir: Path, scans: str, record: Path | None) -> str:
    return _digest(papers_fingerprint(in_dir, scans), record)


def _fp_key(scans: str, keep_names: bool, redraw_low_res: bool = False, review_text: bool = False, alone: bool = False) -> str:
    return scans + ("/names" if keep_names else "") + ("/redraw" if redraw_low_res else "") + ("/review" if review_text else "") + (
        "/alone" if alone else "")


def _digest(papers_fp: str, record: Path | None) -> str:
    got = f"{papers_fp}\nrecord={_sha_file(record) if record else '-'}\n"
    return hashlib.sha256(got.encode()).hexdigest()


def papers_fingerprint(in_dir: Path, scans: str) -> str:
    from doublecheck.mask.gate import files_under

    h = hashlib.sha256(f"{TOOL}\nscans={scans}\n".encode())
    for p, link in files_under(in_dir):
        rel = p.relative_to(in_dir).as_posix()
        h.update(hashlib.sha256(rel.encode("utf-8", "surrogatepass")).digest())
        h.update(b"L" if link else bytes.fromhex(_sha_file(p)))
    return h.hexdigest()


def _inside(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or a.is_relative_to(b)


def _clear(p: Path) -> None:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    elif p.exists() or p.is_symlink():
        p.unlink()


def read_scans(work: Path, mode: str, client_code: str = "", review_text: bool = False, alone: bool = False) -> dict[str, object]:
    try:
        from doublecheck.reader.scan import read_scans as scan_reader
    except ImportError:
        try:
            from doublecheck.reader.scan.engine import read_scans as scan_reader
        except ImportError:
            scan_reader = None
    queue = json.loads((work / "scan-queue" / "queue.json").read_text(encoding="utf-8"))
    pages = sorted({(str(e["source_sha256"]), int(e["page"])) for e in queue})
    got: dict[str, object] = {"mode_asked": mode, "mode_used": mode, "fallback": None, "pages": len(pages),
                              "pages_read": 0, "pages_to_person": len(pages), "lines_to_person": 0,
                              "unexpected": None}
    if scan_reader is not None:
        try:
            extra = {"review_text": True} if review_text else {}
            if alone:
                extra = {"alone": True}
            res = dict(scan_reader(work, mode, client_code=client_code, **extra) if client_code else scan_reader(work, mode, **extra))
        except Exception:
            for name in SCAN_FILES:
                _clear(work / name)
            _clear(work / "scan-text")
            _whole_pages(work, pages, "S4", NO_READER_WHY)
            got["unexpected"] = "the scan readers could not start"
            return got
        res.setdefault("unexpected", None)
        return res
    if mode == "pair":
        got["mode_used"] = "cpu"
        got["fallback"] = "The model pair is not in this build yet, so the two CPU readers read the scans."
    if got["mode_used"] == "off":
        _whole_pages(work, pages, "S0", OFF_WHY)
        return got
    from doublecheck.reader.scan.pair import read_queue

    try:
        read_queue(work, ["doctr-tiled", "rapidocr"])
    except Exception:
        for name in SCAN_FILES:
            _clear(work / name)
        _clear(work / "scan-text")
        _whole_pages(work, pages, "S4", NO_READER_WHY)
        got["unexpected"] = "the scan readers could not start"
        return got
    record = json.loads((work / "scan-read.json").read_text(encoding="utf-8"))
    got["pages_read"] = sum(1 for p in record["pages"] if p["status"] == "read")
    got["pages_to_person"] = len(pages) - int(got["pages_read"])
    return got


def _model_unread(out: Path) -> int:
    try:
        return int(json.loads((out / "scans" / "scan-result.json").read_text(encoding="utf-8")).get("model_unread") or 0)
    except (OSError, ValueError, TypeError):
        return 0


def _reopen_scans(part: Path) -> None:
    work, scans = part / "work", part / "scans"
    _clear(work / "scan-queue")
    os.replace(scans / "scan-queue", work / "scan-queue")
    _clear(scans)


def _whole_pages(work: Path, pages: list[tuple[str, int]], code: str, why: str) -> None:
    refused = [{"source_sha256": s, "page": p, "code": code, "why": why} for s, p in pages]
    (work / "scan-refused.json").write_text(json.dumps(refused, indent=1) + "\n", encoding="utf-8", newline="\n")


PAGE_MARK = "dcpagemark"
_DIGIT_LETTERS = "abcdefghij"


def page_marker(page: int) -> str:
    return PAGE_MARK + "".join(_DIGIT_LETTERS[int(d)] for d in str(int(page))) + PAGE_MARK


def page_of_marker(line: str) -> int | None:
    m = re.fullmatch(PAGE_MARK + r"([a-j]+)" + PAGE_MARK, line.strip())
    return int("".join(str(_DIGIT_LETTERS.index(c)) for c in m.group(1))) if m else None


def _move_scans(part: Path, record: dict[str, object], marked: bool = False) -> list[dict[str, object]]:
    work, scans = part / "work", part / "scans"
    scans.mkdir(exist_ok=True)
    letter_of = {str(s["sha256"]): letters(int(s["n"])) for s in record["sources"]}
    if (work / "scan-queue" / "queue.json").is_file():
        os.replace(work / "scan-queue", scans / "scan-queue")
    for name in SCAN_FILES:
        if (work / name).exists():
            os.replace(work / name, scans / name)
    texts: list[dict[str, object]] = []
    if (work / "scan-text").is_dir():
        _clear(scans / "scan-text")
        os.replace(work / "scan-text", scans / "scan-text")
        _clear(work / "scan-queue")
    src_dir = scans / "scan-text"
    if src_dir.is_dir():
        (work / "scan-queue").mkdir(exist_ok=True)
        pages: dict[str, list[tuple[int, Path]]] = {}
        for t in sorted(src_dir.glob("*.txt")):
            sha, _, page = t.stem.rpartition("-p")
            if sha not in letter_of or not page.isdigit():
                continue
            pages.setdefault(sha, []).append((int(page), t))
        for sha, got in sorted(pages.items(), key=lambda kv: letter_of[kv[0]]):
            name = f"{letter_of[sha]}-pages.txt"
            body = [(page_marker(p) + chr(10) if marked else "") + t.read_text(encoding="utf-8") for p, t in sorted(got)]
            (work / "scan-queue" / name).write_text("".join(b if b.endswith("\n") else b + "\n" for b in body),
                                                    encoding="utf-8", newline="")
            texts += [{"gate_name": f"scan-queue/{name}", "source_sha256": sha, "page": p} for p, _ in sorted(got)]
    return texts


def run_intake(in_dir: Path, out: Path, *, record: Path | None = None, scans: str = "off",
               keep_names: bool = False, redraw_low_res: bool = False, review_text: bool = False,
               alone: bool = False) -> RunResult:
    in_dir, out = Path(in_dir), Path(out)
    if scans not in SCAN_MODES:
        raise StartRefused("The scans setting must be off, cpu or pair.")
    if not in_dir.is_dir():
        raise StartRefused("The in-folder is not a folder.")
    part = out.parent / f"{out.name}.partial"
    if _inside(out, in_dir) or _inside(in_dir, out) or _inside(in_dir, part):
        raise StartRefused("The out-folder must not be inside the in-folder, nor the in-folder inside it.")
    ident = None
    if record is not None:
        from doublecheck.reader.privacy.gate_hook import from_record
        from doublecheck.reader.privacy.identity import RecordError

        try:
            ident = from_record(str(record))
        except RecordError as e:
            raise StartRefused(f"The client record was not used: {e}.") from None
    digest = fingerprint(in_dir, _fp_key(scans, keep_names, redraw_low_res, review_text, alone), record)
    if out.exists() and not out.is_dir():
        raise StartRefused("The out-folder is a file, not a folder.")
    if part.exists():
        try:
            mark = (part / MARK).read_text(encoding="utf-8").strip()
        except OSError:
            raise StartRefused("A folder named like this run's working folder is in the way; move it.") from None
        if mark != digest and (part / "run.json").exists():
            raise StartRefused("An update of this out-folder stopped half way; run it again with the same record.")
        if mark != digest:
            shutil.rmtree(part)
    if out.is_dir() and any(out.iterdir()):
        try:
            prev = json.loads((out / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise StartRefused("The out-folder is not empty and holds no finished intake run; give a new folder.") from None
        unread = _model_unread(out) if scans == "pair" else 0
        if prev.get("fingerprint") == digest and not (out / "work" / "scan-text").is_dir() and not unread:
            return RunResult(int(prev["exit"]), (out / "REPORT.txt").read_text(encoding="utf-8"), out, True,
                             counts=dict(prev.get("counts", {})))
        same_papers = prev.get("papers_fingerprint") == papers_fingerprint(in_dir, _fp_key(scans, keep_names, redraw_low_res, review_text, alone))
        same_client = prev.get("client_code") in ("", client_code_of(ident))
        newer = ident is not None or prev.get("fingerprint") == digest
        if not (same_papers and same_client and newer) or part.exists():
            raise StartRefused("The out-folder holds a run of other files or other settings; give a new folder.")
        os.replace(out, part)
        if unread:
            _reopen_scans(part)
    part.mkdir(parents=True, exist_ok=True)
    (part / MARK).write_text(digest + "\n", encoding="utf-8")
    try:
        return _stages(in_dir, out, part, ident, scans, digest, keep_names=keep_names, redraw_low_res=redraw_low_res, review_text=review_text,
                       alone=alone)
    except Exception as e:
        what = type(e).__name__
        return RunResult(EXIT["unexpected"], f"The intake stopped before it finished ({what}). Nothing in the "
                         "out-folder is finished; run the same command again, and if it stops again, call the "
                         "program's engineer.\n", out)


def client_code_of(ident: object | None) -> str:
    return "" if ident is None else str(ident.identity.record.code)


KEEP_NAMES_PLAIN: Final = object()


def _keep_names(in_dir: Path, work: Path, record: dict[str, object], keep: object) -> dict[str, object]:
    from doublecheck.mask.gate import files_under
    from doublecheck.reader.convert import intake_path

    rels = [p.relative_to(in_dir).as_posix() for p, _ in files_under(in_dir)]
    tops = [s for s in record["sources"] if s.get("in_zip") is None]
    taken = {p.name.lower() for p in work.iterdir()}
    for rel, src in zip(rels, tops):
        outs = src.get("outputs", [])
        if "/" in rel or not outs:
            continue
        stem = Path(rel).stem
        if keep is not KEEP_NAMES_PLAIN:
            stem, _ = keep.safe_name(stem, int(src["n"]))
        for o in outs:
            new = f"{stem}.csv" if len(outs) == 1 else f"{stem}-{letters(int(o['part']))}.csv"
            if new.lower() in taken or not re.fullmatch(r"[^\\/:*?\"<>|]+", new):
                continue
            os.replace(work / str(o["file"]), work / new)
            taken.add(new.lower())
            o["file"] = new
    record["names"] = "kept"
    intake_path(work).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return record


def _join_pdf_pages(work: Path, record: dict[str, object]) -> None:
    from doublecheck.reader.convert import amount_digest

    summary = record.get("summary")
    for src in record["sources"]:
        outs = src.get("outputs") or []
        if src.get("kind") != "pdf" or src.get("status") == "refused" or len(outs) < 2:
            continue
        try:
            tables: list[list[list[str]]] = []
            for o in outs:
                if o.get("hidden") or o.get("hidden_cols") or o.get("part_kind") != "lines":
                    raise ValueError("part is not plain page text")
                rows = list(csv.reader(io.StringIO((work / str(o["file"])).read_text(encoding="utf-8"), newline="")))
                width = {len(r) for r in rows}
                if len(rows) != o["rows"] or len(width) != 1 or amount_digest(rows, o["amount_cells"]) != o["amount_digest"]:
                    raise ValueError("part is not what the record says")
                if any(c >= next(iter(width)) for _, c in o["amount_cells"]):
                    raise ValueError("an amount in the position column")
                tables.append(rows)
            wide = max(len(t[0]) for t in tables)
            joined = [r[:-1] + [""] * (wide - len(r)) + r[-1:] for t in tables for r in t]
            cells_at: list[list[int]] = []
            at = 0
            for o, t in zip(outs, tables):
                cells_at += [[r + at, c] for r, c in o["amount_cells"]]
                at += len(t)
            buf = io.StringIO(newline="")
            csv.writer(buf, lineterminator="\n").writerows(joined)
            first = dict(outs[0], rows=len(joined), cells=sum(int(o["cells"]) for o in outs), amount_cells=cells_at,
                         amounts=sum(int(o["amounts"]) for o in outs), sum_cents=sum(int(o["sum_cents"]) for o in outs),
                         amount_digest=amount_digest(joined, cells_at))
            tmp = work / f"{first['file']}.joining"
            tmp.write_bytes(buf.getvalue().encode("utf-8"))
            for o in outs[1:]:
                (work / str(o["file"])).unlink()
            os.replace(tmp, work / str(first["file"]))
            src["outputs"] = [first]
            for f in src.get("flags", []):
                if f.get("part") is not None:
                    f["part"] = 1
            if isinstance(summary, dict):
                summary["outputs"] = int(summary.get("outputs", 0)) - len(outs) + 1
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError, StopIteration, csv.Error):
            for o in outs:
                (work / str(o["file"])).unlink(missing_ok=True)
                (work / f"{o['file']}.joining").unlink(missing_ok=True)
            lost = int(src["controls"]["amounts"])
            src.update({"status": "refused", "code": "I9", "why": refuse("I9").why, "outputs": [], "flags": [],
                        "controls": {"rows": 0, "cells": 0, "amounts": 0, "sum_cents": 0}})
            if isinstance(summary, dict):
                refused = summary.setdefault("refused", {})
                refused["I9"] = refused.get("I9", 0) + 1
                summary["read"] = int(summary.get("read", 0)) - 1
                summary["outputs"] = int(summary.get("outputs", 0)) - len(outs)
                summary["amounts"] = int(summary.get("amounts", 0)) - lost


def prepare(in_dir: Path, part: Path, scans: str, client_code: str = "", keep_names: object | None = None,
            redraw_low_res: bool = False, review_text: bool = False,
            alone: bool = False) -> tuple[list[object], dict[str, object], dict[str, object]]:
    from doublecheck.reader.convert import convert_all, intake_path

    work = part / "work"
    sources: list[object] = []
    scan_done = part / "scans" / "scan-result.json"
    if (part / "scans").exists() and not scan_done.exists():
        for p in (work, intake_path(work), part / "scans", part / "work.scan-held.csv", part / "work.scan-held"):
            _clear(p)
    if not intake_path(work).exists():
        _clear(work)
        _, sources = convert_all(in_dir, work)
        if redraw_low_res:
            from doublecheck.reader.redraw import redraw_low_res as redraw

            redraw(in_dir, work)
        if alone:
            from doublecheck.reader.photos import make_ready

            make_ready(in_dir, work)
    record = json.loads(intake_path(work).read_text(encoding="utf-8"))
    if any(len(x.get("outputs") or []) > 1 and x.get("kind") == "pdf" for x in record["sources"]):
        _join_pdf_pages(work, record)
        intake_path(work).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    if keep_names is not None and record.get("names") != "kept":
        record = _keep_names(in_dir, work, record, keep_names)
    if not scan_done.exists():
        result: dict[str, object] = {"mode_asked": scans, "mode_used": scans, "fallback": None, "pages": 0,
                                     "pages_read": 0, "pages_to_person": 0, "lines_to_person": 0,
                                     "unexpected": None}
        if (work / "scan-queue" / "queue.json").exists():
            result = read_scans(work, scans, client_code, review_text, **({"alone": True} if alone else {}))
        texts = _move_scans(part, record, marked=review_text)
        (part / "scans" / "texts.json").write_text(json.dumps(texts, indent=1) + "\n", encoding="utf-8",
                                                   newline="\n")
        keep = ("mode_asked", "mode_used", "fallback", "pages", "pages_read", "pages_to_person", "lines_to_person",
                "unexpected", "model_unread", "ocria_note")
        scan_done.write_text(json.dumps({k: result.get(k) for k in keep}, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8", newline="\n")
    return sources, record, json.loads(scan_done.read_text(encoding="utf-8"))


_MONEY: Final = re.compile(r"(?<![\d.,])-?\$?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![\d])")


def _scan_figures_lost(work: Path, outbox: Path, index: list[dict[str, object]]) -> dict[str, int]:
    pages = figures = 0
    for row in index:
        src, out_name = str(row.get("src_name") or ""), row.get("out_name")
        if not src.startswith("scan-queue/") or not out_name:
            continue
        try:
            before = (work / src).read_text(encoding="utf-8").split("\n")
            after = (outbox / str(out_name)).read_text(encoding="utf-8").split("\n")
        except OSError:
            continue
        lost = sum(max(0, len(_MONEY.findall(a)) - len(_MONEY.findall(b))) for a, b in zip(before, after))
        if len(before) != len(after):
            lost = max(lost, 1)
        if lost:
            pages += 1
            figures += lost
    return {"scan_pages_lost": pages, "scan_figures_lost": figures}


def finish(in_dir: Path, part: Path, outbox: Path, summary: dict[str, object], ident: object | None,
           record: dict[str, object], scan: dict[str, object], *, empty_held_list: bool = True
           ) -> tuple[int, str, dict[str, object]]:
    from doublecheck.reader.check import check
    from doublecheck.reader.convert import intake_path
    from doublecheck.reader.one.report import report_text
    from doublecheck.reader.privacy.gate_hook import HELD_COLUMNS, held_path

    held = Path(str(held_path(outbox)))
    if empty_held_list and not held.exists():
        held.write_bytes((",".join(HELD_COLUMNS) + "\r\n").encode("utf-8"))
    checked = check(intake_path(part / "work"), outbox, in_dir)
    index = json.loads((outbox / "index.json").read_text(encoding="utf-8"))
    scan = dict(scan, **_scan_figures_lost(part / "work", outbox, index))
    exit_code = EXIT["ok"] if checked["ok"] else EXIT["check_failed"]
    if scan.get("unexpected") and exit_code == EXIT["ok"]:
        exit_code = EXIT["unexpected"]
    if exit_code == EXIT["ok"] and not any(r.get("out_name") for r in index):
        exit_code = EXIT["nothing_ready"]
    text, counts = report_text(
        record=record, gate=summary, index=index, checked=checked, held_csv=held, scan=scan,
        scan_refused=part / "scans" / "scan-refused.json", scan_held=part / "work.scan-held.csv",
        identity=ident, exit_code=exit_code,
    )
    (part / "REPORT.txt").write_text(text, encoding="utf-8", newline="\n")
    return exit_code, text, counts


def _write_statements(part: Path, outbox: Path, client_code: str = "") -> None:
    from doublecheck.reader.statement_facts import statement_facts

    rows = json.loads((outbox / "index.json").read_text(encoding="utf-8"))
    entries = []
    for r in rows:
        if not r.get("out_name"):
            continue
        try:
            text = (outbox / str(r["out_name"])).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        facts = statement_facts(text, client_code)
        name = str(r.get("src_name") or "")
        if name and "period_start" in facts and not (facts.get("period_start") or facts.get("period_end")):
            facts = statement_facts(text, client_code, name)
        entries.append({"src_name": r.get("src_name"), "out_name": r["out_name"], "statement": facts})
    (part / "statements.json").write_text(json.dumps(entries, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                                          newline="\n")


def refresh(out: Path, record: Path) -> RunResult:
    from doublecheck.reader.privacy.gate_hook import from_record
    from doublecheck.reader.privacy.identity import RecordError

    out, record = Path(out), Path(record)
    part = out.parent / f"{out.name}.partial"
    try:
        ident = from_record(str(record))
    except RecordError as e:
        raise StartRefused(f"The client record was not used: {e}.") from None
    here = out if (out / "run.json").exists() else part
    try:
        prev = json.loads((here / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StartRefused("The out-folder holds no finished intake run.") from None
    digest = _digest(str(prev["papers_fingerprint"]), record)
    if prev.get("client_code") not in ("", client_code_of(ident)):
        raise StartRefused("The client record is another client's.")
    if here == out:
        if prev.get("fingerprint") == digest and not (out / "work" / "scan-text").is_dir():
            return RunResult(int(prev["exit"]), (out / "REPORT.txt").read_text(encoding="utf-8"), out, True,
                             counts=dict(prev.get("counts", {})))
        if part.exists():
            raise StartRefused("A folder named like this run's working folder is in the way; move it.")
        os.replace(out, part)
    elif (part / MARK).read_text(encoding="utf-8").strip() != digest:
        raise StartRefused("An update of this out-folder stopped half way; run it again with the same record.")
    (part / MARK).write_text(digest + "\n", encoding="utf-8")
    scans = str(json.loads((part / "scans" / "scan-result.json").read_text(encoding="utf-8"))["mode_asked"])
    try:
        return _stages(None, out, part, ident, scans, digest, str(prev["papers_fingerprint"]))
    except Exception as e:
        return RunResult(EXIT["unexpected"], f"The intake stopped before it finished ({type(e).__name__}). Run the "
                         "same step again, and if it stops again, call the program's engineer.\n", out)


def _repick_scans(part: Path, record: dict[str, object], scan: dict[str, object]) -> dict[str, object]:
    texts = _move_scans(part, record)
    (part / "scans" / "texts.json").write_text(json.dumps(texts, indent=1) + "\n", encoding="utf-8", newline="\n")
    try:
        pages = json.loads((part / "scans" / "scan-read.json").read_text(encoding="utf-8"))["pages"]
        scan = {**scan, "pages_read": sum(1 for p in pages if p.get("status") == "read")}
        scan["pages_to_person"] = int(scan.get("pages") or 0) - int(scan["pages_read"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    (part / "scans" / "scan-result.json").write_text(json.dumps(scan, indent=1, sort_keys=True) + "\n",
                                                     encoding="utf-8", newline="\n")
    return scan


def _stages(in_dir: Path | None, out: Path, part: Path, ident: object | None, scans: str, digest: str,
            papers_fp: str | None = None, keep_names: bool = False, redraw_low_res: bool = False,
            review_text: bool = False, alone: bool = False) -> RunResult:
    from doublecheck.mask.gate import ledger_path, run as gate_run
    from doublecheck.reader.convert import intake_path
    from doublecheck.reader.privacy.gate_hook import held_path

    if in_dir is None and not (intake_path(part / "work").exists() and (part / "scans" / "scan-result.json").exists()):
        raise FileNotFoundError("no finished convert to refresh")
    keep = (ident or KEEP_NAMES_PLAIN) if keep_names else None
    sources, record, scan = prepare(in_dir, part, scans, client_code_of(ident), keep,
                                    redraw_low_res, review_text, alone)
    if (part / "work" / "scan-text").is_dir():
        scan = _repick_scans(part, record, scan)
    outbox = part / "outbox"
    for p in (outbox, ledger_path(outbox), Path(str(held_path(outbox)))):
        _clear(p)
    summary = gate_run(part / "work", outbox, isolate=True, identity=ident)
    exit_code, text, counts = finish(in_dir, part, outbox, summary, ident, record, scan)
    _write_statements(part, outbox, client_code_of(ident))
    (part / "run.json").write_text(json.dumps({"tool": TOOL, "fingerprint": digest, "exit": exit_code,
                                               "papers_fingerprint": papers_fp or papers_fingerprint(
                                                   in_dir, _fp_key(scans, keep_names, redraw_low_res, review_text, alone)),
                                               "client_code": client_code_of(ident), "counts": counts},
                                              indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    (part / MARK).unlink()
    if out.is_dir():
        out.rmdir()
    os.replace(part, out)
    return RunResult(exit_code, text, out, False, sources, counts)


__all__ = ["EXIT", "RunResult", "SCAN_MODES", "StartRefused", "finish", "fingerprint", "prepare", "read_scans",
           "refresh", "run_intake"]
