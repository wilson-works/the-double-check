from __future__ import annotations

import csv
import io
import json
from collections import Counter
from pathlib import Path

from doublecheck.reader import amounts
from doublecheck.reader.convert import amount_digest


def _rows(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"), newline="")))


def source_side(record: dict[str, object], source: Path) -> dict[str, int]:
    import hashlib
    import zipfile

    from doublecheck.reader.convert import kind_of, raw_sites, rule_a_digest

    by_sha: dict[str, bytes] = {}
    for f in sorted(Path(source).rglob("*")):
        if not f.is_file():
            continue
        data = f.read_bytes()
        by_sha[hashlib.sha256(data).hexdigest()] = data
        if data[:4] == b"PK\x03\x04":
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for n in z.namelist():
                        if not n.endswith("/") and z.getinfo(n).file_size < 50_000_000:
                            m = z.read(n)
                            by_sha[hashlib.sha256(m).hexdigest()] = m
            except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
                pass
    out = {"sources_rescanned": 0, "sources_not_found": 0, "sources_scan_differs": 0}
    for src in record["sources"]:
        det = src.get("detected") or {}
        if src.get("status") != "read" or "rule_a_digest" not in det:
            continue
        data = by_sha.get(str(src.get("sha256")))
        if data is None:
            out["sources_not_found"] += 1
            continue
        sites, numbers = raw_sites(str(src.get("kind") or kind_of(data)), data)
        out["sources_rescanned"] += 1
        if rule_a_digest(sites, numbers) != det["rule_a_digest"] or str(len(sites)) != det.get("rule_a_sites"):
            out["sources_scan_differs"] += 1
    return out


def check(intake: Path, outbox: Path, source: Path | None = None) -> dict[str, object]:
    intake, outbox = Path(intake), Path(outbox)
    record = json.loads(intake.read_text(encoding="utf-8"))
    work = intake.parent / intake.name.removesuffix(".intake.json")
    try:
        index = json.loads((outbox / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sources": len(record["sources"]), "why": "the outbox has no readable index.json", "ok": False}
    by_src: dict[str, dict[str, object]] = {}
    for row in index:
        if row.get("src_name"):
            by_src.setdefault(str(row["src_name"]), row)
    sources = record["sources"]
    got: Counter[str] = Counter()
    gate_refused: Counter[str] = Counter()
    named: set[str] = set()
    for src in sources:
        if src.get("status") == "unpacked":
            members = sum(1 for s in sources if s.get("in_zip") == src["n"])
            if members != src.get("members"):
                got["zip_members_missing_from_record"] += 1
        for out in src.get("outputs", []):
            named.add(out["file"])
            got["outputs"] += 1
            got["amounts_in"] += out["amounts"]
            got["sum_in"] += out["sum_cents"]
            row = by_src.get(out["file"])
            if row is None:
                got["outputs_missing_from_outbox"] += 1
                got["amounts_missing"] += out["amounts"]
                continue
            if row.get("refused"):
                gate_refused[str(row["refused"])] += 1
                got["amounts_in_gate_refused_outputs"] += out["amounts"]
                continue
            try:
                w = _rows(work / out["file"])
                o = _rows(outbox / str(row["out_name"]))
            except (OSError, UnicodeDecodeError):
                got["outputs_missing_from_outbox"] += 1
                got["amounts_missing"] += out["amounts"]
                continue
            if out.get("amount_digest") and amount_digest(o, out["amount_cells"]) != out["amount_digest"]:
                got["outputs_changed_since_convert"] += 1
            if len(w) != len(o) or any(len(a) != len(b) for a, b in zip(w, o)):
                got["outputs_reshaped_by_gate"] += 1
                got["amounts_missing"] += out["amounts"]
                continue
            cells = {(r, c) for r, c in out["amount_cells"]}
            n = s = 0
            for r, c in cells:
                before, after = w[r - 1][c - 1], o[r - 1][c - 1]
                if not amounts.is_canonical(before):
                    got["record_and_work_file_disagree"] += 1
                if after == before and amounts.is_canonical(after):
                    n += 1
                    s += amounts.canonical_cents(after)
                else:
                    got["amounts_changed_by_gate"] += 1
            if n != len(cells) or n != out["amounts"]:
                got["outputs_with_count_mismatch"] += 1
            got["amounts_out"] += n
            got["sum_out"] += s
            for r, (wr, orow) in enumerate(zip(w, o), start=1):
                for c, (a, b) in enumerate(zip(wr, orow), start=1):
                    if (r, c) not in cells and amounts.is_canonical(b) and a != b:
                        got["amounts_added"] += 1
    for row in index:
        name = str(row.get("src_name") or "")
        if name and not name.startswith("scan-queue/") and name not in named:
            got["outbox_files_not_in_record"] += 1
        if not row.get("src_name") and not str(row.get("refused") or ""):
            got["outbox_files_not_in_record"] += 1
    listed = {str(row.get("out_name")) for row in index if row.get("out_name")}
    for f in outbox.rglob("*"):
        rel = f.relative_to(outbox).as_posix()
        if f.is_file() and rel not in ("index.json", "mask_log.jsonl") and rel not in listed:
            got["outbox_files_not_in_record"] += 1
    passed_in = got["amounts_in"] - got["amounts_in_gate_refused_outputs"]
    ok = (
        got["amounts_out"] == passed_in
        and got["sum_out"] == got["sum_in"] - _refused_sum(sources, by_src)
        and not any(got[k] for k in ("amounts_changed_by_gate", "amounts_added", "outputs_missing_from_outbox",
                                     "outputs_reshaped_by_gate", "record_and_work_file_disagree", "outputs_changed_since_convert",
                                     "outputs_with_count_mismatch", "outbox_files_not_in_record",
                                     "zip_members_missing_from_record"))
    )
    result: dict[str, object] = {
        "sources": len(sources),
        "outputs": got["outputs"],
        "gate_refused_outputs": dict(sorted(gate_refused.items())),
        "amounts_in": got["amounts_in"],
        "amounts_out": got["amounts_out"],
        "amounts_in_gate_refused": got["amounts_in_gate_refused_outputs"],
        "amounts_changed": got["amounts_changed_by_gate"],
        "amounts_added": got["amounts_added"],
        "sum_holds": got["sum_out"] == got["sum_in"] - _refused_sum(sources, by_src),
        "missing_outputs": got["outputs_missing_from_outbox"] + got["outputs_reshaped_by_gate"],
        "unrecorded_outbox_files": got["outbox_files_not_in_record"],
        "outputs_changed_since_convert": got["outputs_changed_since_convert"],
        "ok": ok,
    }
    if source is not None:
        side = source_side(record, source)
        result.update(side)
        result["ok"] = ok and not side["sources_not_found"] and not side["sources_scan_differs"]
    return result


def _refused_sum(sources: list[dict[str, object]], by_src: dict[str, dict[str, object]]) -> int:
    total = 0
    for src in sources:
        for out in src.get("outputs", []):
            row = by_src.get(out["file"])
            if row is not None and row.get("refused"):
                total += out["sum_cents"]
    return total


__all__ = ["check"]
