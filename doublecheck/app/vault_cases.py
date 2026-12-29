from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from doublecheck.app import export
from doublecheck.app.vault_words import CLIENT_CODE, VaultRefused, _int

FOLDER_SETTING = "DOUBLECHECK_CASES_FOLDER"
DEFAULT_FROM = "cases-in"
_FROM_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
KEPT = "cases"
FOLDER = re.compile(r"^([A-Z0-9]{1,8})-(\d{1,9})$")
FILE = re.compile(r"^case-(\d{1,4})\.json$")
MAX_BYTES = 8 * 1024
MAX_BOXES = 20
MAX_SPANS = 20
KINDS = ("held-group", "needs-home", "left-out", "page")
CHOICES = ("client", "shop", "person")
MARKS = ("name", "account", "address", "id", "keep", "unreadable", "text-checked")
MARK_KIND = {"name": "NAME", "account": "ACCOUNT", "address": "ADDRESS"}
FIRM_APP = "firm app"
WHY_WORDS = frozenset({"no-last4", "held-lines", "pages", "names-not-checked"})
REVIEW_CODES = frozenset({"dc-check-failed", "dc-file-refused", "dc-parts", "dc-nothing"})
_COMMON = {"case_version", "held_id", "client_code", "dc_build", "kind", "doc_type", "by_person_id", "at", "src"}
_ALLOWED = {"held-group": _COMMON | {"group", "choice"}, "needs-home": _COMMON | {"why", "pick"},
            "left-out": _COMMON | {"why"}, "page": _COMMON | {"page", "mark", "boxes", "text_page", "spans", "result"},
            "page-review": _COMMON | {"why", "pages"}}
_REQUIRED = {"held-group": {"group", "choice"}, "needs-home": {"pick"}, "left-out": set(), "page": {"page", "mark", "boxes"},
             "page-review": {"why", "pages"}}
_BUILD = re.compile(r"^(?:dc-\d{8}-\d{1,4}(?:@[0-9a-f]{7,12})?|none@[0-9a-f]{7,12})$")
DOC_TYPES = frozenset({"W2", "1099", "TB", "PL", "BS", "GL", "PAY", "SALES", "LOAN", "CC", "SAV", "CHK", "DOC"})
_GROUP = re.compile(r"^G[0-9a-f]{4,24}$")
_DOC_KEY = re.compile(r"^[A-Z0-9_-]{1,40}$")
_LAST4 = re.compile(r"^\d{4}$")
_PERIOD = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?(?:Z|[+-]\d{2}:\d{2})$")
_SRC_ID = {"held-group": "held", "needs-home": "dc", "left-out": "dc", "page": "dc"}


def source_name() -> str:
    name = os.environ.get(FOLDER_SETTING, "").strip() or DEFAULT_FROM
    if not _FROM_NAME.match(name):
        raise VaultRefused("The cases folder setting is not a folder name.")
    return name


class CaseRefused(ValueError):
    ...


def _why_ok(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    if value in WHY_WORDS or value in REVIEW_CODES:
        return True
    try:
        from doublecheck.app import adapter

        return isinstance(value, str) and value in adapter._sentences()
    except Exception:
        return False


def _src_ok(c: dict[str, Any], shape: str) -> bool:
    src = c["src"]
    if not isinstance(src, str):
        return False
    if shape == "page-review":
        pages = c["pages"] if isinstance(c["pages"], list) else []
        return src == f"review:{c['held_id']}:{c['why']}:{','.join(str(n) for n in pages)}"
    if shape == "page" and src.startswith("confirm:"):
        return re.fullmatch(rf"confirm:{c['held_id']}:\d{{1,4}}", src) is not None
    return re.fullmatch(rf"{_SRC_ID[shape]}[:]\d{{1,9}}", src) is not None


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1


def validate(raw: bytes, folder_code: str, folder_id: int) -> dict[str, Any]:
    if len(raw) > MAX_BYTES:
        raise CaseRefused("too-big")
    try:
        c = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CaseRefused("not-json") from None
    if not isinstance(c, dict):
        raise CaseRefused("not-an-object")
    kind = c.get("kind")
    if kind not in KINDS:
        raise CaseRefused("bad-kind")
    if kind == "page" and {"why", "pages"} & set(c) and not {"page", "mark", "boxes"} & set(c):
        kind = "page-review"
    allowed = _ALLOWED[kind]
    if set(c) - allowed:
        raise CaseRefused("unknown-field")
    if (_REQUIRED[kind] | {"case_version", "held_id", "client_code", "by_person_id", "at"}) - set(c):
        raise CaseRefused("missing-field")
    if c["case_version"] != 1 or isinstance(c["case_version"], bool):
        raise CaseRefused("wrong-version")
    if not (_int(c["held_id"]) and c["held_id"] == folder_id) or c["client_code"] != folder_code \
            or not CLIENT_CODE.match(str(c["client_code"])):
        raise CaseRefused("wrong-folder")
    bad = (not (c["by_person_id"] is None or (_int(c["by_person_id"]) and 1 <= c["by_person_id"] <= 10 ** 9))
           or ("src" in c and not _src_ok(c, kind))
           or not (isinstance(c["at"], str) and _AT.match(c["at"]))
           or (c.get("dc_build") is not None and not (isinstance(c.get("dc_build"), str) and _BUILD.match(c["dc_build"])))
           or (c.get("doc_type") is not None and not (isinstance(c.get("doc_type"), str) and c["doc_type"] in DOC_TYPES)))
    if not bad:
        try:
            datetime.fromisoformat(c["at"])
        except ValueError:
            bad = True
    if kind == "held-group":
        bad = bad or not (isinstance(c["group"], str) and _GROUP.match(c["group"])) or c["choice"] not in CHOICES
    elif kind == "page-review":
        pages = c["pages"]
        bad = bad or not _why_ok(c["why"]) or not (pages is None or (isinstance(pages, list) and 1 <= len(pages) <= 200 and all(
            _int(n) and 1 <= n <= 9999 for n in pages)))
    elif kind in ("needs-home", "left-out"):
        bad = bad or ("why" in c and c["why"] is not None and not _why_ok(c["why"]))
        if kind == "needs-home":
            p = c["pick"]
            bad = bad or not (isinstance(p, dict) and set(p) <= {"last4", "doc_key", "period"} and "period" in p
                              and isinstance(p["period"], str) and bool(_PERIOD.match(p["period"]))
                              and (p.get("last4") is None or (isinstance(p["last4"], str) and _LAST4.match(p["last4"])))
                              and (p.get("doc_key") is None or (isinstance(p["doc_key"], str) and len(p["doc_key"]) <= 24
                                                                and _DOC_KEY.match(p["doc_key"]))))
    else:
        boxes, spans = c["boxes"], c.get("spans", [])
        bad = bad or not all(c[k] is None or (_int(c[k]) and 1 <= c[k] <= 9999) for k in ("page", "text_page") if k in c) \
            or c["mark"] not in MARKS or not (
            isinstance(boxes, list) and len(boxes) <= MAX_BOXES and all(
                isinstance(b, dict) and set(b) == {"x", "y", "w", "h"} and all(_num(b[k]) for k in b)
                and b["w"] > 0 and b["h"] > 0 and b["x"] + b["w"] <= 1.000001 and b["y"] + b["h"] <= 1.000001
                for b in boxes)) or not (
            isinstance(spans, list) and len(spans) <= MAX_SPANS and all(
                isinstance(s, dict) and set(s) == {"line", "start", "end"} and _int(s["line"]) and _int(s["start"]) and _int(s["end"])
                and 0 <= s["line"] <= 99999 and 0 <= s["start"] < s["end"] <= 99999 for s in spans)) \
            or c.get("result", "confirmed") != "confirmed"
    if bad:
        raise CaseRefused("bad-value")
    return json.loads(json.dumps(c))


def _append(path: Path, record: dict[str, Any]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = _read_rows(path)
    record = {"n": len(rows) + 1, "at": datetime.now().astimezone().isoformat(timespec="seconds"), **record}
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
        f.flush()
    return record


def _read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        raise VaultRefused("The kept cases cannot be read.") from None


def take(vault: Any) -> dict[str, Any]:
    src = vault._sub(source_name())
    dst = vault._sub(KEPT)
    out: dict[str, Any] = {"kept": 0, "already": 0, "refused": [], "ignored": 0}
    log = dst / "refused.jsonl"
    seen_refused = {(r.get("sha256"), r.get("why")) for r in _read_rows(log)}
    for folder in sorted(src.iterdir()) if src.is_dir() else []:
        m = FOLDER.match(folder.name)
        if not m or not folder.is_dir() or folder.is_symlink():
            out["ignored"] += 1
            continue
        code, held_id = m.group(1), int(m.group(2))
        history = dst / folder.name / "history.jsonl"
        have = {r.get("case_sha256") for r in _read_rows(history)}
        for f in sorted(folder.iterdir()):
            if not FILE.match(f.name) or not f.is_file() or f.is_symlink():
                continue
            with f.open("rb") as fh:
                raw = fh.read(MAX_BYTES + 1)
            digest = hashlib.sha256(raw).hexdigest()
            if digest in have:
                out["already"] += 1
                continue
            try:
                case = validate(raw, code, held_id)
            except CaseRefused as why:
                word = str(why)
                out["refused"].append({"folder": folder.name, "file": f.name, "why": word})
                if (digest, word) not in seen_refused:
                    _append(log, {"folder": folder.name, "file": f.name, "sha256": digest, "why": word})
                    seen_refused.add((digest, word))
                continue
            _append(history, {"op": "case", "who": f"case:{case['by_person_id']}" if case["by_person_id"] else "case:none", "file": f.name,
                              "case_sha256": digest, "case": case})
            have.add(digest)
            out["kept"] += 1
    return out


def kept(vault: Any) -> list[dict[str, Any]]:
    root = vault._sub(KEPT)
    rows: list[dict[str, Any]] = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if FOLDER.match(folder.name) and folder.is_dir():
            rows += [{"folder": folder.name, "file": r["file"], "kept_at": r["at"], **r["case"]}
                     for r in _read_rows(folder / "history.jsonl") if r.get("op") == "case"]
    return rows


def listing(vault: Any) -> dict[str, Any]:
    cases = []
    for c in kept(vault):
        shown = {k: v for k, v in c.items() if k != "boxes"}
        if "boxes" in c:
            shown["boxes"] = len(c["boxes"])
        if "spans" in c:
            shown["spans"] = len(c["spans"])
        cases.append(shown)
    return {"cases": cases, "refused": _read_rows(vault._sub(KEPT) / "refused.jsonl")}


def shapes(vault: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in kept(vault):
        if c["kind"] == "page" and c.get("mark") in MARK_KIND:
            out += [export.shape("missed", MARK_KIND[c["mark"]], "", "", "pdf") for _ in (*c["boxes"], *c.get("spans", []))]
    return out
