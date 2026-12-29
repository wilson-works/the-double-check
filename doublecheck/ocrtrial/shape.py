from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

SHAPE: Final = "double-check-ocrtrial-reads/1"
GUARD: Final = ("on", "off", "not in this build")
_RUN_KEYS: Final = ("reader", "version", "mode", "read_no", "settings", "key_sha256", "machine", "device", "account")


class ShapeError(ValueError):
    ...


@dataclass
class Reads:
    run: dict[str, object]
    pages: dict[str, dict[str, object]] = field(default_factory=dict)
    items: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    unknown_lines: int = 0

    @property
    def label(self) -> str:
        return f"{self.run['reader']} {self.run['mode']}"

    @property
    def guard(self) -> str:
        return str(dict(self.run["settings"]).get("repeat_guard"))


def load(path: Path) -> Reads:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ShapeError("empty reads file")
    run = json.loads(lines[0])
    if run.get("type") != "run" or run.get("shape") != SHAPE:
        raise ShapeError("line 1 is not a run line of shape " + SHAPE)
    missing = [k for k in _RUN_KEYS if k not in run]
    if missing:
        raise ShapeError("run line lacks " + ", ".join(missing))
    if run["mode"] not in ("page", "many") or run["read_no"] not in (1, 2):
        raise ShapeError("mode must be page or many, read_no 1 or 2")
    if dict(run["settings"]).get("repeat_guard") not in GUARD:
        raise ShapeError("settings.repeat_guard must be one of " + ", ".join(GUARD))
    out = Reads(run=run)
    for raw in lines[1:]:
        if not raw.strip():
            continue
        rec = json.loads(raw)
        kind = rec.get("type")
        if kind == "page" and rec.get("status") in ("read", "refused"):
            out.pages[str(rec["page"])] = rec
        elif kind == "item" and isinstance(rec.get("text"), str) and "page" in rec:
            out.items.setdefault(str(rec["page"]), []).append(rec)
        else:
            out.unknown_lines += 1
    return out


def dump(path: Path, run: dict[str, object], pages: list[dict[str, object]], items: list[dict[str, object]]) -> None:
    head = {"type": "run", "shape": SHAPE, **run}
    rows = [head, *({"type": "page", **p} for p in pages), *({"type": "item", **i} for i in items)]
    Path(path).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="")


__all__ = ["GUARD", "SHAPE", "Reads", "ShapeError", "dump", "load"]
