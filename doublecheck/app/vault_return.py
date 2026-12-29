from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from doublecheck.app import builds, vault_cases
from doublecheck.app.vault import Vault
from doublecheck.app.vault_words import VaultRefused

TOOL = "doublecheck-cleared/1"
CLEARED = "cleared"
ORIGINAL = "original"
MAX_ORIGINAL = 100 * 1024 * 1024


def case_dir(vault: Vault, code: str, held_id: int) -> Path:
    return vault._sub(vault_cases.source_name(), f"{code}-{held_id}")


def _ending(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return ".pdf"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise VaultRefused("The original beside that case is not a PDF or a text file, so it was not opened.") from None
    return ".txt"


def open_case(vault: Vault, folder: str) -> dict[str, Any]:
    m = vault_cases.FOLDER.match(folder) if isinstance(folder, str) else None
    if not m:
        raise VaultRefused("That is not a case folder name.")
    code, held_id = m.group(1), int(m.group(2))
    if not any(c["folder"] == folder for c in vault_cases.kept(vault)):
        raise VaultRefused("That case has not been taken into the trainer yet.")
    path = case_dir(vault, code, held_id) / ORIGINAL
    if path.is_symlink() or not path.is_file():
        raise VaultRefused("There is no original beside that case, so it cannot be opened as a document.")
    if path.stat().st_size > MAX_ORIGINAL:
        raise VaultRefused("The original beside that case is too large.")
    data = path.read_bytes()
    meta = vault.drop(f"{folder}{_ending(data)}", data)
    meta = vault.set_record(meta["sha256"], {"client": code}) if meta.get("client_code") != code else vault.meta(meta["sha256"])
    marks, said = case_marks(vault, folder)
    if meta.get("case") != {"code": code, "held_id": held_id} or meta.get("case_marks_text", "") != said \
            or meta.get("case_marks", []) != marks:
        meta["case"] = {"code": code, "held_id": held_id}
        meta.pop("case_marks", None)
        meta.pop("case_marks_text", None)
        if said:
            meta["case_marks"], meta["case_marks_text"] = marks, said
        vault._save_meta(meta["sha256"], meta)
    return meta


def case_marks(vault: Vault, folder: str) -> tuple[list[dict[str, Any]], str]:
    marks: list[dict[str, Any]] = []
    said: list[str] = []
    for c in vault_cases.kept(vault):
        if c["folder"] != folder or c["kind"] != "page" or c.get("mark") == "keep":
            continue
        boxes = [{"by": vault_cases.FIRM_APP, "page": c.get("page"), "mark": c["mark"], **b} for b in c["boxes"]]
        marks += boxes
        if boxes:
            said.append(f"{len(boxes)} box{'es' if len(boxes) > 1 else ''} marked {c['mark']} on page {c.get('page')}")
        spans = c.get("spans", [])
        if spans:
            said.append(f"{len(spans)} word{'s' if len(spans) > 1 else ''} masked in the text of page {c.get('text_page')}")
    return marks, ("Marked in the firm's app: " +"; ".join(said)) if said else ""


def _write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _build(vault: Vault) -> tuple[str | None, dict[str, Any]]:
    code = builds.code_version()
    try:
        build = builds.published(vault._sub(builds.FOLDER))
    except Exception:
        build = None
    ref = build.ref(code) if build else (f"none@{code}" if code else None)
    if ref is not None and "@" not in ref:
        ref = None
    return ref, {"id": build.id if build else "none", "ref": ref, "code_version": code}


def write_cleared(vault: Vault, sha: str, meta: dict[str, Any], run: dict[str, Any], client_code: str, copy: str,
                  statement: dict[str, Any], identity_state: str | None, *, purpose: str = "books") -> dict[str, Any]:
    case = meta["case"]
    if client_code != case["code"]:
        raise ValueError(f"This file is a case for client {case['code']}, not {client_code}, so nothing was sent.")
    folder = case_dir(vault, case["code"], int(case["held_id"])) / CLEARED
    folder.mkdir(parents=True, exist_ok=True)
    from doublecheck.app import adapter, outbox

    text, left_out = outbox.without_second_readings(copy)
    body = text.encode("utf-8")
    stem = sha[:12]
    name = f"{stem}.masked.txt"
    kinds = Counter(str(m.get("kind")) for p in run["pages"] for m in p.get("masks", []))
    row = {"counts_by_type": dict(sorted(kinds.items())), "out_name": name, "out_sha256": hashlib.sha256(body).hexdigest(),
           "refused": None, "src_name": stem}
    ref, info = _build(vault)
    if meta.get("read_build"):
        ref, info = str(meta["read_build"]), {**info, "ref": str(meta["read_build"])}
    pages = len(run["pages"])
    counts = {"files": 1, "inside_zips": 0, "read": 1, "refused": 0, "flags": 0, "held_lines": 0, "scan_pages": 0,
              "scan_pages_to_person": 0, "scan_lines_to_person": 0, "outbox_files": 1, "gate_refused": {}, "amounts_in": 0,
              "amounts_out": 0, "amounts_in_gate_refused": 0, "client_record": identity_state == "used",
              "name_check": adapter.name_check_of(run), "names_held": "", "flagged_pages": [], "stopped": 0,
              "pages": pages, "second_readings_left_out": left_out}
    doc = {"tool": TOOL, "fingerprint": stem, "client_code": case["code"], "held_id": case["held_id"], "state": "cleared",
           "confirmed_at": meta.get("confirmed_at"), "cleared_at": datetime.now().astimezone().isoformat(timespec="seconds"),
           "build": ref, "build_info": info, "why": [], "counts": counts}
    form_csv = adapter.form_boxes_csv(run, purpose)
    if form_csv:
        counts.update(form_boxes=form_csv[1], form_boxes_held=form_csv[2])
    if meta.get("confirmed_by"):
        doc["confirmed_by"] = str(meta["confirmed_by"])
    from doublecheck.app import source_map

    from doublecheck.app import adapter

    forms = adapter.form_rows_for(run, purpose)
    placed = source_map.rows_map(vault.original(sha), run, text, [], sha, forms)
    _write(folder / name, body)
    if form_csv:
        _write(folder / f"{stem}.form-boxes.csv", form_csv[0])
    _write(folder / f"{stem}.map.json", (json.dumps(placed, indent=1) + "\n").encode("utf-8"))
    _write(folder / "run.json", (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    _write(folder / "statements.json", (json.dumps([{"src_name": stem, "out_name": name, "statement": statement}], indent=1,
                                                   sort_keys=True) + "\n").encode("utf-8"))
    _write(folder / "index.json", (json.dumps([row], indent=1) + "\n").encode("utf-8"))
    return {"folder": str(folder), "files": 6 if form_csv else 5}


__all__ = ["CLEARED", "TOOL", "open_case", "write_cleared"]
