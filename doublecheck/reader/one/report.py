from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Final

from doublecheck.reader.model import letters

KIND_WORDS: Final = {
    "pdf": "a PDF", "xls": "a spreadsheet", "xlsx": "a spreadsheet", "xlsm": "a spreadsheet", "xlsb": "a spreadsheet",
    "docx": "a Word document", "zip": "a zip folder", "picture": "a picture", "csv": "a table of text (CSV)",
    "text": "a text file", "ofx": "a bank download",
}


def _kind(kind: object) -> str:
    return KIND_WORDS.get(str(kind or ""), "a file")


def _n(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}"


def _part_name(name: str) -> str:
    first = name.rsplit("/", 1)[-1].split("-", 1)[0]
    return f"File {first.upper()}" if first.isalpha() and first.isascii() and len(first) <= 3 else "A file"


def _cap_words() -> str:
    from doublecheck.mask.gate import TIME_CAP_S

    s = int(TIME_CAP_S)
    return f"{s // 60}-minute" if s % 60 == 0 else f"{s}-second"


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def report_text(*, record: dict[str, object], gate: dict[str, object], index: list[dict[str, object]],
                checked: dict[str, object], held_csv: Path, scan: dict[str, object], scan_refused: Path,
                scan_held: Path, identity: object | None, exit_code: int) -> tuple[str, dict[str, object]]:
    from doublecheck.core.refusals import GATE_CODES

    sources: list[dict[str, object]] = record["sources"]
    top = [s for s in sources if s.get("in_zip") is None]
    inner = len(sources) - len(top)
    read = [s for s in sources if s.get("status") in ("read", "read_and_waits_on_scan", "waits_on_scan")]
    refused = [s for s in sources if s.get("status") == "refused"]
    flags = sum(len(s.get("flags", [])) for s in sources)
    statements = [st for s in sources for st in s.get("statements", [])]
    held = [r for r in _rows(held_csv) if not (r.get("answer") or "").strip()]
    scan_lines = [r for r in _rows(scan_held) if not (r.get("answer") or "").strip()]
    try:
        whole_pages = json.loads(scan_refused.read_text(encoding="utf-8")) if scan_refused.exists() else []
    except ValueError:
        whole_pages = []
    gate_refused = Counter(str(r["refused"]) for r in index if r.get("refused"))
    scan_text_refused = sum(1 for r in index if r.get("refused") and str(r.get("src_name") or "").startswith("scan-queue/"))
    code = str(identity.identity.record.code) if identity is not None else ""

    out: list[str] = ["Intake report", ""]
    if identity is not None:
        out.append(f"Client {code}.")
    out.append(f"Files that came in: {_n(len(top), 'file', 'files')}"
               + (f", and {_n(inner, 'file', 'files')} inside zip folders." if inner else "."))
    out.append(f"Files read: {len(read):,}. Zip folders opened: {sum(1 for s in sources if s.get('status') == 'unpacked'):,}.")
    if refused:
        out.append(f"Files refused: {len(refused):,}. Nothing was guessed from them. For each, do what its sentence says:")
        for s in refused:
            where = f" (inside file {letters(int(s['in_zip'])).upper()})" if s.get("in_zip") else ""
            out.append(f"  - File {letters(int(s['n'])).upper()}{where}, {_kind(s.get('kind'))}: {s.get('why')}")
    else:
        out.append("Files refused: none.")
    if flags:
        out.append(f"Figures left for a person: {flags:,} numbers the reader could not read for certain were not "
                   "counted as amounts. They are listed by place in work.intake.json.")
    if statements:
        ties = sum(1 for st in statements if st.get("ties") is True)
        broken = sum(1 for st in statements if st.get("ties") is False)
        unknown = sum(1 for st in statements if st.get("ties") is None)
        out.append(f"Statements found: {len(statements):,}. They add up: {ties:,}. They do not add up: {broken:,}. "
                   f"Cannot tell: {unknown:,}.")
    if identity is not None:
        out.append("Names: the client's own names, address, phones and emails were swapped for the client's code.")
        out.append(f"Lines held for a person: {len(held):,}, in outbox.held.csv. Answer each one there."
                   if held else "Lines held for a person: none.")
    else:
        out.append("Names: no client record was given, so names and addresses were NOT hidden. Only ID, account, "
                   "card and routing numbers were masked. Do not send this outbox to an AI seat without the record.")
    pages = int(scan.get("pages") or 0)
    if pages:
        out.append(f"Scanned pages: {pages:,}. Read: {int(scan.get('pages_read') or 0):,}. "
                   f"Whole pages for a person: {len(whole_pages):,}, listed in scans/scan-refused.json.")
        if scan_lines or scan.get("lines_to_person"):
            out.append(f"Scan lines for a person: {len(scan_lines):,}, each with its picture, in work.scan-held.csv.")
        by_code = Counter(str(p.get("code")) for p in whole_pages)
        whys = {str(p.get("code")): str(p.get("why")) for p in whole_pages}
        for c in sorted(by_code):
            out.append(f"  - {_n(by_code[c], 'page', 'pages')}: {whys[c]}")
        if scan.get("fallback"):
            out.append(f"  {scan['fallback']}")
        if scan_text_refused:
            out.append(f"  {_n(scan_text_refused, 'scanned page was', 'scanned pages were')} refused by the mask "
                       "after reading; a person must read them.")
    else:
        out.append("Scanned pages: none.")
    passed_out = sum(1 for r in index if r.get("out_name"))
    out.append(f"Masked files in the outbox: {passed_out:,}.")
    capped = [str(n) if n else "" for n in (gate.get("time_capped") or [])]
    if gate_refused:
        out.append(f"Parts the mask refused, kept out of the outbox: {sum(gate_refused.values()):,}.")
        for name in capped:
            out.append(f"  - {_part_name(name)}: the mask took longer than its {_cap_words()} limit, so the whole "
                       "file was kept out. Split it into smaller files (one month each, for example) and run it again, "
                       "or call the program's engineer.")
        for c in sorted(gate_refused):
            rest = gate_refused[c] - (len(capped) if c == "R8" else 0)
            if rest > 0:
                out.append(f"  - {_n(rest, 'part', 'parts')}: {GATE_CODES.get(c, 'refused')}.")
    amounts_in = int(checked.get("amounts_in") or 0)
    amounts_out = int(checked.get("amounts_out") or 0)
    in_refused = int(checked.get("amounts_in_gate_refused") or 0)
    lost_pages = int(scan.get("scan_pages_lost") or 0)
    if checked.get("ok"):
        what = "the amounts the check counts came out unchanged" if lost_pages else             "every amount that went in came out unchanged"
        line = f"Amounts: {what}, {amounts_out:,} of {amounts_in - in_refused:,}."
        if in_refused:
            line += (f" {in_refused:,} more are in the parts the mask refused, which are not in the outbox: do what "
                     "each refused part's sentence above says.")
        if int(scan.get("pages_read") or 0):
            line += (" Figures on scanned pages are not in this count: what the two readers could not prove is a "
                     "line for a person.")
        out.append(line)
    else:
        out.append(f"Amounts: NOT every amount came out as it went in ({amounts_out:,} of {amounts_in - in_refused:,} "
                   "checked). Do not use this outbox; call the program's engineer.")
    if lost_pages:
        lost_figs = int(scan.get("scan_figures_lost") or 0)
        out.append(f"Scanned pages with figures the mask hid as ID numbers: {lost_pages:,} ({lost_figs:,} figures). "
                   "Those pages are not ready: a person reads them from their pictures in scans\\scan-queue\\.")
    missing = sum(gate_refused.values()) + len(refused) + len(whole_pages) + lost_pages
    if exit_code in (0, 4) and passed_out == 0:
        out.append("Result: finished, but nothing is ready: the outbox holds no masked file. Do what the sentences "
                   "above say, then run it again.")
    elif exit_code == 0 and missing:
        gone = _n(missing, "file, part or scanned page was", "files, parts or scanned pages were")
        out.append(f"Result: finished, but the outbox is not complete: {gone} not ready (refused, sent to a "
                   "person whole, or with figures the mask hid). Do what the "
                   "sentences above say before the outbox goes on; what is in it is masked and can be used once the "
                   "held lines and pages are answered.")
    elif exit_code == 0:
        out.append("Result: finished. The outbox is ready for the next step once the held lines and pages are answered.")
    elif exit_code == 1:
        out.append("Result: stopped. The amounts check failed, so the outbox must not be used.")
    else:
        out.append(f"Result: finished with a problem: {scan.get('unexpected') or 'something unexpected happened'}. "
                   "Call the program's engineer.")
    counts: dict[str, object] = {
        "files": len(top), "inside_zips": inner, "read": len(read), "refused": len(refused), "flags": flags,
        "held_lines": len(held), "scan_pages": pages, "scan_pages_to_person": len(whole_pages),
        "scan_lines_to_person": len(scan_lines), "outbox_files": passed_out,
        "gate_refused": dict(sorted(gate_refused.items())), "amounts_in": amounts_in, "amounts_out": amounts_out,
        "amounts_in_gate_refused": in_refused, "check_ok": bool(checked.get("ok")),
        "client_record": identity is not None,
    }
    return "\n".join(out) + "\n", counts


__all__ = ["KIND_WORDS", "report_text"]
