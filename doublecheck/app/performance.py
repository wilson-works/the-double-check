from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from doublecheck.app import adapter
from doublecheck.app.vault_words import SHA, is_id

LOG = "performance.jsonl"
NO_MODEL = "No model"
FIELDS = ("finished_at", "sha256", "kind", "pages", "scan_pages", "seconds", "model", "mode", "state", "masks",
          "ids_masked", "names_masked", "pages_to_person", "refused")


def model_label(mode: str | None = None) -> str:
    mode = adapter.scans_mode() if mode is None else mode
    if mode != "pair":
        return NO_MODEL
    try:
        gguf = adapter.model_file()
        return gguf.stem if gguf is not None and gguf.is_file() else NO_MODEL
    except OSError:
        return NO_MODEL


def _int(v: Any) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def line_for(sha: str, kind: str, result: dict[str, Any], seconds: float, model: str, mode: str,
             finished: datetime | None = None) -> dict[str, Any]:
    pages = result.get("pages") or []
    counts = result.get("counts") or {}
    masks = [m for p in pages for m in (p.get("masks") or [])]
    scan_pages = _int(counts.get("scan_pages")) or sum(1 for p in pages if p.get("scanned"))
    return {"finished_at": (finished or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds"),
            "sha256": sha if SHA.match(str(sha)) else "", "kind": str(kind or "other")[:12],
            "pages": len(pages), "scan_pages": scan_pages, "seconds": round(max(0.0, float(seconds)), 2),
            "model": str(model)[:80], "mode": str(mode)[:8], "state": "refused" if result.get("state") == "refused" else "done",
            "masks": len(masks), "ids_masked": sum(1 for m in masks if is_id(m.get("kind"), m.get("rule"))),
            "names_masked": sum(1 for m in masks if str(m.get("kind") or "").upper() == "NAME"),
            "pages_to_person": _int(counts.get("scan_pages_to_person")),
            "refused": result.get("state") == "refused" or bool(result.get("refused"))}


def append(root: Path, line: dict[str, Any]) -> bool:
    try:
        with (Path(root) / LOG).open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({k: line[k] for k in FIELDS}, sort_keys=True) + "\n")
        return True
    except Exception:
        return False


def read(root: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        text = (Path(root) / LOG).read_text(encoding="utf-8")
    except OSError:
        return out
    for raw in text.splitlines():
        try:
            row = json.loads(raw)
            row["_at"] = datetime.fromisoformat(str(row["finished_at"]))
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(row, dict) and row["_at"].tzinfo is not None:
            out.append(row)
    out.sort(key=lambda r: r["_at"])
    return out


def _when(at: Any) -> datetime | None:
    try:
        got = datetime.fromisoformat(str(at))
    except (TypeError, ValueError):
        return None
    return got if got.tzinfo is not None else None


def _edits(vault: Any, reads: list[dict[str, Any]]) -> list[tuple[dict[str, Any], bool]]:
    by_sha: dict[str, list[dict[str, Any]]] = {}
    for r in reads:
        by_sha.setdefault(str(r.get("sha256")), []).append(r)
    out: list[tuple[dict[str, Any], bool]] = []
    for sha, rows in by_sha.items():
        if not SHA.match(sha):
            continue
        try:
            live = vault.effective(vault.history(sha))
        except Exception:
            continue
        for e in live:
            if e.get("op") not in ("add_mask", "remove_mask"):
                continue
            at = _when(e.get("at"))
            before = [r for r in rows if at is not None and r["_at"] <= at]
            out.append(((before or rows)[-1], e["op"] == "add_mask" and is_id(e.get("kind"))))
    return out


def _rate(seconds: float, pages: int) -> float:
    return round(seconds / pages, 2) if pages else 0.0


def summary(vault: Any) -> dict[str, Any]:
    reads = read(vault.root)
    changes: dict[int, list[int]] = {}
    for r, miss in _edits(vault, reads):
        got = changes.setdefault(id(r), [0, 0])
        got[0] += 1
        got[1] += int(miss)
    models: dict[str, dict[str, Any]] = {}
    days: dict[tuple[str, str], dict[str, Any]] = {}
    for r in reads:
        model, (chg, miss) = str(r.get("model") or NO_MODEL), changes.get(id(r), [0, 0])
        m = models.setdefault(model, {"model": model, "reads": 0, "pages": 0, "seconds": 0.0, "ids_masked": 0,
                                      "names_masked": 0, "scan_pages": 0, "pages_to_person": 0, "mask_changes": 0,
                                      "id_misses": 0, "last_used": ""})
        day = r["_at"].astimezone().date().isoformat()
        d = days.setdefault((day, model), {"day": day, "model": model, "reads": 0, "pages": 0, "seconds": 0.0,
                                           "id_misses": 0, "ids_masked": 0, "names_masked": 0, "scan_pages": 0,
                                           "pages_to_person": 0, "mask_changes": 0})
        for row in (m, d):
            row["reads"] += 1
            row["pages"] += _int(r.get("pages"))
            row["seconds"] += float(r.get("seconds") or 0)
            row["id_misses"] += miss
        for k in ("ids_masked", "names_masked", "scan_pages", "pages_to_person"):
            m[k] += _int(r.get(k))
            d[k] += _int(r.get(k))
        m["mask_changes"] += chg
        d["mask_changes"] += chg
        m["last_used"] = max(m["last_used"], str(r["finished_at"]))
    rows = []
    for m in sorted(models.values(), key=lambda m: m["last_used"], reverse=True):
        rows.append({"model": m["model"], "reads": m["reads"], "pages": m["pages"],
                     "seconds_per_page": _rate(m["seconds"], m["pages"]), "ids_masked": m["ids_masked"],
                     "names_masked": m["names_masked"],
                     "to_person_share": round(m["pages_to_person"] / m["scan_pages"], 3) if m["scan_pages"] else 0.0,
                     "mask_changes": m["mask_changes"], "id_misses": m["id_misses"], "last_used": m["last_used"]})
    points = [{"day": d["day"], "model": d["model"], "reads": d["reads"], "pages": d["pages"],
               "seconds_per_page": _rate(d["seconds"], d["pages"]), "id_misses": d["id_misses"],
               "ids_masked": d["ids_masked"], "names_masked": d["names_masked"], "scan_pages": d["scan_pages"],
               "pages_to_person": d["pages_to_person"], "mask_changes": d["mask_changes"]}
              for _, d in sorted(days.items())]
    pages = sum(m["pages"] for m in models.values())
    totals = {"files_read": len({str(r.get("sha256")) for r in reads}), "pages": pages,
              "seconds_per_page": _rate(sum(m["seconds"] for m in models.values()), pages),
              "ids_masked": sum(m["ids_masked"] for m in models.values()),
              "names_masked": sum(m["names_masked"] for m in models.values()),
              "pages_to_person": sum(m["pages_to_person"] for m in models.values()),
              "mask_changes": sum(m["mask_changes"] for m in models.values()),
              "id_misses": sum(m["id_misses"] for m in models.values()),
              "model_reads": sum(1 for r in reads if r.get("model") != NO_MODEL),
              "no_model_reads": sum(1 for r in reads if r.get("model") == NO_MODEL)}
    return {"models": rows, "days": points, "totals": totals}
