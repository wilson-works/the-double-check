from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from doublecheck.app import plain_marks
from doublecheck.app.vault import LOOK_OVER, Vault, VaultRefused, names_said

ROOT_SETTING = "DOUBLECHECK_OUTBOX_ROOT"
PURPOSES = ("books", "tax-prep", "cost-seg", "copy")
NO_CODE = "No name"
TOOL = "doublecheck-outbox/1"
NOT_CONFIRMED_COPY = ("This copy is not the one the redactions were confirmed for, so nothing was sent. "
                      "Check it and confirm the redactions again.")
_CODE = re.compile(r"[A-Za-z0-9]{1,8}")
_SHA = re.compile(r"[0-9a-f]{64}")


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


def _unreviewed(vault: Vault, sha: str, run: dict[str, Any]) -> list[int]:
    live = vault.effective(vault.history(sha))
    return [int(p.get("picture", 0)) for p in run.get("pages", []) if p.get("flagged")
            and not any(e.get("page") == p["n"] and (e["op"] == "unreadable_page" or (e["op"] == "add_mask" and "box" in e))
                        for e in live)]


SECOND_READING = "-- Second reading, from the page picture --"


def without_second_readings(text: str) -> tuple[str, int]:
    out: list[str] = []
    skipping, typed, left = False, False, 0
    for line in text.split("\n"):
        if line.startswith("[page "):
            skipping, typed = False, False
        elif line == SECOND_READING:
            if typed:
                skipping, left = True, left + 1
                continue
        elif not skipping and line.strip():
            typed = True
        if not skipping:
            out.append(line)
    return "\n".join(out), left


_SHELF = {"tax-prep": "Tax prep", "cost-seg": "Cost seg"}

LAYOUTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "client-year": ("By client, then year", ("code", "year", "kind")),
    "accounting": ("Books and tax", ("code", "shelf", "year", "kind")),
    "legal": ("Legal matters", ("code", "kind", "year")),
    "people": ("People files (HR)", ("code", "kind")),
    "office": ("Office papers (AP/AR)", ("code", "office", "year")),
    "year-month": ("By date", ("year", "month", "kind")),
    "flat": ("Everything in one folder", ()),
}
OFFICE_SHELF = {"bill": "Accounts payable", "invoice": "Accounts receivable", "receipt": "Receipts",
                "bank-statement": "Bank and card statements", "credit-card-statement": "Bank and card statements",
                "loan-statement": "Loans", "mortgage-statement": "Loans", "payroll-report": "Payroll",
                "sales-report": "Sales", "contract": "Contracts", "letter": "Letters"}
TAX_KINDS = frozenset({"w-2", "1099-nec", "1099-misc", "1099-int", "1099-div", "1099-b", "1099-k", "1099", "1098", "k-1",
                       "tax-notice"})


def layout_parts(layout: str, statement: dict[str, Any], period: str | None, code: str, picked_kind: str = "") -> list[str]:
    kind = plain_marks.kind(picked_kind)
    part = {"code": code or NO_CODE, "year": period[:4] if period else "No date",
            "month": period[:7] if period and len(period) >= 7 else "No month", "kind": kind,
            "shelf": "Tax prep" if picked_kind in TAX_KINDS else "Bookkeeping",
            "office": "Tax" if picked_kind in TAX_KINDS else OFFICE_SHELF.get(picked_kind, "Other")}
    return [part[p] for p in LAYOUTS.get(layout, LAYOUTS["client-year"])[1]]


def _place(statement: dict[str, Any], period: str | None, purpose: str, code: str, layout: str = "client-year",
           picked_kind: str = "") -> tuple[list[str], str]:
    if purpose == "copy":
        return layout_parts(layout, statement, period, plain_marks.whose(code), picked_kind), plain_marks.title(statement, period, picked_kind)
    base = str(statement["label"] or f"DOC-{code}")
    kind = "-".join(str(x) for x in (statement["doc_type"], statement["issuer"], statement["account_last4"]) if x)
    if statement["doc_type"] == "DOC" or not period:
        return [code, _SHELF.get(purpose, "Bookkeeping"), "Needs a home"], base
    if purpose in ("tax-prep", "cost-seg"):
        return [code, _SHELF[purpose], period[:4], "-".join(str(x) for x in (statement["doc_type"], statement["issuer"]) if x)], base
    if len(period) == 4:
        return [code, "Bookkeeping", period, "Year", "-".join(str(x) for x in (statement["doc_type"], statement["issuer"]) if x)], base
    return [code, "Bookkeeping", period[:4], period, kind], base


def _landed(folder: Path, written: list[tuple[str, bytes]]) -> None:
    bad = []
    for name, data in written:
        try:
            back = (folder / name).read_bytes()
        except OSError:
            back = None
        if back is None or len(back) != len(data) or hashlib.sha256(back).digest() != hashlib.sha256(data).digest():
            bad.append(name)
    if bad:
        raise ValueError(f"{len(bad)} of {len(written)} files did not land in the send-out folder as written; check the folder.")


def _version(folder: Path, base: str, stem: str, digest: str) -> int:
    try:
        rows = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    mine = re.compile(rf"{re.escape(base)}-V(\d+)\.")
    for r in rows if isinstance(rows, list) else []:
        if (isinstance(r, dict) and r.get("src_name") == stem and r.get("out_sha256") == digest
                and (m := mine.match(str(r.get("out_name", ""))))):
            return int(m.group(1))
    seen = [int(m.group(1)) for p in folder.glob(f"{base}-V*") if (m := mine.match(p.name))] if folder.is_dir() else []
    return max(seen, default=0) + 1


def _same_copy(vault: Vault, sha: str, meta: dict[str, Any]) -> None:
    if meta.get("confirmed_version") != vault.copy_version(sha):
        vault.unconfirm(sha)
        raise ValueError(NOT_CONFIRMED_COPY)


def send(store_root: str | Path, sha: str, client_code: str, purpose: str, *, outbox_root: str | Path | None = None,
         layout: str = "client-year") -> dict[str, Any]:
    if purpose not in PURPOSES:
        raise ValueError("Send it for books, for tax-prep or for cost-seg, or as a clean copy.")
    if purpose == "copy" and client_code == "":
        pass
    elif not isinstance(client_code, str) or not _CODE.fullmatch(client_code):
        raise ValueError("The client code must be 1 to 8 letters or digits.")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ValueError("That is not a document fingerprint.")
    chosen = outbox_root or os.environ.get(ROOT_SETTING, "").strip()
    if not chosen:
        raise ValueError("No send-out folder is set, so nothing was sent.")
    try:
        vault = Vault(store_root)
        meta = vault.meta(sha)
        run = vault.run(sha)
    except VaultRefused as why:
        raise ValueError(str(why)) from None
    if not run or run.get("state") != "done" or not run.get("pages"):
        raise ValueError("This document has no finished read, so there is nothing to send.")
    from doublecheck.app import adapter, home_doors

    held = adapter.names_held(run)
    if held:
        raise ValueError(f"{held}, so nothing was sent.")
    if not meta.get("confirmed_at"):
        raise ValueError("The redactions have not been confirmed in the Review tab, so nothing was sent.")
    _same_copy(vault, sha, meta)
    waiting = _unreviewed(vault, sha, run)
    if waiting:
        pages = ", ".join(str(n) for n in waiting)
        raise ValueError(f"Page{'s' if len(waiting) > 1 else ''} {pages} could not be read and "
                         f"{'have' if len(waiting) > 1 else 'has'} not been marked yet, so nothing was sent.")
    live = vault.effective(vault.history(sha))
    names = vault.names_to_look_over(sha)
    if names:
        raise ValueError(f"{names_said(names)}, so nothing was sent. {LOOK_OVER}.")
    need = vault.pages_needing_text(sha)
    if need:
        pages = ", ".join(str(n) for n in need)
        raise ValueError(f"Page{'s' if len(need) > 1 else ''} {pages} {'have' if len(need) > 1 else 'has'} boxes on the "
                         "picture and no text masked by hand after them, so nothing was sent.")
    root = Path(chosen)
    if vault.root in (root.resolve(), *root.resolve().parents):
        raise ValueError("The send-out folder cannot be inside the vault.")
    stem = sha[:12]
    copy, left_out = vault.corrected_text(sha), 0
    copy, hand_words, _ = adapter.mask_picture_boxes(vault.original(sha), run, live, copy)
    if purpose == "books":
        copy, left_out = without_second_readings(copy)
    from doublecheck.app import identity_swap

    nobody = purpose == "copy" and not client_code and identity_swap.read_unnamed(run)
    held_for_name = "" if nobody else identity_swap.send_refusal(vault, sha, run, client_code, copy, adapter.load_identity)
    if held_for_name:
        raise ValueError(held_for_name)
    statement = adapter.statement_for(copy, client_code, meta.get("statement_edits"),
                                      file_name=str(meta.get("name") or ""))
    _same_copy(vault, sha, meta)
    if meta.get("case"):
        from doublecheck.app import vault_return

        return vault_return.write_cleared(vault, sha, meta, run, client_code, copy, statement, (run.get("identity") or {}).get("state"),
                                          purpose=purpose)
    parts, base = _place(statement, adapter.label_period(copy, statement), purpose, client_code, layout, str(meta.get("doc_kind") or ""))
    folder = root.joinpath(*parts)
    folder.mkdir(parents=True, exist_ok=True)
    rows = adapter.copy_rows(copy) if purpose == "books" else []
    if rows:
        import csv
        import io

        table = io.StringIO()
        writer = csv.writer(table, lineterminator="\n")
        writer.writerow(["date", "description", "amount", "balance", "page", "line"])
        writer.writerows([r["date"], r["description"], r["amount"], r["balance"] or "", r["page"], r["line"]] for r in rows)
        ext, body = ".transactions.csv", table.getvalue().encode("utf-8")
    else:
        ext, body = ".masked.txt", (plain_marks.clean(copy, home_doors.persons(vault)) if purpose == "copy" else copy).encode("utf-8")
    name = f"{base}-V{_version(folder, base, stem, hashlib.sha256(body).hexdigest())}"
    main = (f"{name}{ext}", body)
    written: list[tuple[str, bytes]] = [main]
    form_csv = adapter.form_boxes_csv(run, purpose)
    if form_csv:
        written.append((f"{name}.form-boxes.csv", form_csv[0]))
    from doublecheck.app import source_map

    forms = adapter.form_rows_for(run, purpose)
    placed = source_map.rows_map(vault.original(sha), run, copy, rows, sha, forms)
    if purpose == "copy":
        placed = plain_marks.map_of_clean(placed, source_map._blocks(copy), home_doors.persons(vault))
    written.append((f"{name}.map.json", (json.dumps(placed, indent=1) + "\n").encode("utf-8")))
    tied = None
    if rows:
        from doublecheck.app import tieout

        tied = tieout.tie_out(copy, rows)
        written.append((f"{name}.tieout.csv", tieout.csv_bytes(tied)))
    boxed = {int(p.get("picture", 0)) for p in run["pages"] if p.get("flagged")}
    masked_dir = vault.doc_dir(sha) / "masked"
    for n in sorted(boxed):
        png = masked_dir / f"{n}.png"
        if n and png.is_file() and not png.is_symlink():
            written.append((f"{name}.page-{n}.masked.png", png.read_bytes()))
    kinds = Counter("NOT SURE" if purpose == "copy" and m.get("rule") == plain_marks.NOT_SURE else str(m.get("kind"))
                    for p in run["pages"] for m in p.get("masks", []))
    files = [{"name": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)} for name, data in written]
    record = {"tool": TOOL, "source_sha256": sha, "kind": meta.get("kind"), "client_code": client_code, "purpose": purpose,
              "confirmed_at": meta.get("confirmed_at"), "sent_at": datetime.now().astimezone().isoformat(timespec="seconds"),
              "pages": len(run["pages"]), "pages_marked_by_hand": sorted(boxed), "masks_by_kind": dict(sorted(kinds.items())),
              "second_readings_left_out": left_out, "picture_box_words_masked": hand_words, "rows": len(rows),
              "amount_sign": "as printed",
              "name_check": adapter.name_check_of(run),
              "identity": identity_swap.record_block(vault, run, copy, meta, adapter.load_identity),
              **vault.hand_counts(sha), "files": files}
    if meta.get("confirmed_by"):
        record["confirmed_by"] = meta["confirmed_by"]
    record.update(statement)
    if purpose == "books" and not rows:
        record["text_sent_because_no_rows"] = True
    if form_csv:
        record["form_boxes"], record["form_boxes_held"] = form_csv[1], form_csv[2]
    record["map"] = source_map.counts(placed)
    if tied is not None:
        record["tie_out"] = tieout.counts(tied)
    if purpose == "copy":
        record.pop("client_code")
        record["identity"] = {k: v for k, v in record["identity"].items() if k != "client_code_used"} if isinstance(record["identity"], dict) else record["identity"]
        record["label"], record["papers"] = base, plain_marks.whose(client_code) or NO_CODE
    written.append((f"{name}.record.json", (json.dumps(record, indent=1) + "\n").encode("utf-8")))
    for name, data in written:
        _write(folder / name, data)
    _landed(folder, written)

    index_path = folder / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
        index = index if isinstance(index, list) else []
    except (OSError, ValueError):
        index = []
    index = [r for r in index if not (isinstance(r, dict) and r.get("out_name") == main[0])]
    index.append({"counts_by_type": dict(sorted(kinds.items())), "out_name": main[0],
                  "out_sha256": files[0]["sha256"], "refused": None, "src_name": stem})
    _write(index_path, (json.dumps(index, indent=1) + "\n").encode("utf-8"))
    return {"folder": str(folder), "files": len(written)}


__all__ = ["LAYOUTS", "PURPOSES", "ROOT_SETTING", "layout_parts", "send"]
