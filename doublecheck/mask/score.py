from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Final

from doublecheck.mask.ocr_text import _DIGIT_OF, _LOOKALIKE
from doublecheck.mask.plant import id_plant, no_digit_plant
from doublecheck.mask.rules import MASK_TOKEN, NO_DIGITS

_STRIP: Final = re.compile(r"[\s\-‐-―−]")
_HEX_PREFIX: Final = re.compile(r"^[0-9a-f]{8}-")
_SIDECARS: Final = ("index.json", "mask_log.jsonl")
_ID_KINDS: Final = "(?:" + "|".join(sorted(NO_DIGITS | {"NUM", "ROUTING"})) + ")"


def _flat(text: str) -> str:
    return _STRIP.sub("", MASK_TOKEN.sub(lambda m: "|" + re.sub(r"\D", "", m.group()) + "|", text))


def _segments(out_name: str, text: str) -> list[str]:
    if out_name.endswith(".csv"):
        return [cell for row in csv.reader(io.StringIO(text, newline="")) for cell in row]
    return text.splitlines()


def _clear(segments: list[str], last4: str, lead: str = "", kind: str = "[A-Z]+") -> bool:
    token = re.compile(r"\[" + kind + "-" + last4 + r"\]")
    glued = re.compile(r"[^\W_]" + token.pattern + "|" + token.pattern + r"[^\W_]")
    before = re.compile(r"[A-Za-z]([" + re.escape(_LOOKALIKE) + r"]{2,})[\W_]*" + token.pattern)

    def shows(seg: str) -> bool:
        m = before.search(seg)
        return bool(lead and m and m.group(1).translate(_DIGIT_OF) in lead)

    held = [seg for seg in segments if token.search(seg)]
    return bool(held) and not any(
        re.search(r"\d", token.sub("", seg, count=1)) or glued.search(seg) or shows(seg) for seg in held
    )


def masked_clear(segments: list[str], digits: str, kind: str = "", written: str = "") -> bool:
    if not id_plant(kind) and _clear(segments, digits[-4:], digits[:-4]):
        return True
    if not no_digit_plant(kind, digits, written) or not _clear(segments, "", digits, _ID_KINDS):
        return False
    return digits[-4:] not in _flat("|".join(segments))


def strays(text: str, known: Counter[str]) -> set[str]:
    return set(Counter(re.findall(r"\[[A-Z]+-(\d{4})\]", text)) - known)


def _sidecar_text(outbox: Path, index: list[dict[str, object]], listed: set[str]) -> str:
    rows = [
        {**row, "out_sha256": None, "out_name": _HEX_PREFIX.sub("", str(row["out_name"] or ""))}
        for row in index
    ]
    parts = [json.dumps(rows, sort_keys=True), (outbox / "mask_log.jsonl").read_text(encoding="utf-8")]
    for p in sorted(outbox.rglob("*")):
        rel = p.relative_to(outbox).as_posix()
        if p.is_file() and rel not in listed:
            parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return _flat("\n".join(parts))


def score(plant_dir: Path, outbox: Path) -> dict[str, object]:
    plant_dir, outbox = Path(plant_dir), Path(outbox)
    with (plant_dir / "key.csv").open(encoding="utf-8", newline="") as f:
        key = list(csv.DictReader(f))
    index = json.loads((outbox / "index.json").read_text(encoding="utf-8"))
    outs: dict[str, list[str]] = defaultdict(list)
    refused: set[str] = set()
    for row in index:
        if row["refused"]:
            refused.add(row["src_name"])
        else:
            outs[row["src_name"]].append(row["out_name"])
    listed = set(_SIDECARS) | {o for names in outs.values() for o in names}
    side = _sidecar_text(outbox, index, listed)
    texts = {
        name: "\n".join((outbox / o).read_text(encoding="utf-8") for o in sorted(names))
        for name, names in outs.items()
    }
    flats = {name: _flat(text) for name, text in texts.items()}
    segs = {
        name: [seg for o in sorted(names) for seg in _segments(o, (outbox / o).read_text(encoding="utf-8"))]
        for name, names in outs.items()
    }
    missing = sorted({p["file"] for p in key} - set(outs) - refused)
    last4s: dict[str, Counter[str]] = defaultdict(Counter)
    for p in key:
        last4s[p["file"]][re.sub(r"\D", "", p["value"].translate(_DIGIT_OF) if p["slice"] == "lookalike" else p["value"])[-4:]] += 1
    stray = {name: strays(text, last4s[name]) for name, text in texts.items()}
    cells: dict[tuple[str, str, str], dict[str, object]] = {}
    files_by_path: dict[str, set[str]] = defaultdict(set)
    for p in key:
        cell = cells.setdefault(
            (p["type"], p["path"], p["slice"]),
            {"type": p["type"], "path": p["path"], "slice": p["slice"], "planted": 0, "masked": 0,
             "leaked": 0, "refused_files": set()},
        )
        cell["planted"] += 1
        files_by_path[p["file"].split("/", 1)[0]].add(p["file"])
        digits = re.sub(r"\D", "", p["value"].translate(_DIGIT_OF) if p["slice"] == "lookalike" else p["value"])
        lead = digits[:-4]
        shown = _STRIP.sub("", p["value"])[:-4] if p["slice"] == "lookalike" else ""
        if p["file"] in missing:
            cell["leaked"] += 1
            continue
        if p["file"] not in outs:
            cell["refused_files"].add(p["file"])
        elif (
            not masked_clear(segs[p["file"]], digits, p["type"], p["value"])
            or lead in flats[p["file"]]
            or (shown and shown in flats[p["file"]])
            or any(d in lead for d in stray[p["file"]])
            or digits in side
            or (len(lead) >= 5 and lead in side)
        ):
            cell["leaked"] += 1
        else:
            cell["masked"] += 1
    rows = [
        {
            **c,
            "refused_files": len(c["refused_files"]),
            "proves": "refusal only" if c["masked"] == 0 and c["leaked"] == 0 else "masking",
        }
        for _, c in sorted(cells.items())
    ]
    result: dict[str, object] = {
        "cells": rows,
        "refusal_share_by_path": {
            path: round(sum(1 for f in files if f not in outs) / len(files), 4)
            for path, files in sorted(files_by_path.items())
        },
        "plants": len(key),
        "leaked": sum(r["leaked"] for r in rows),
        "missing_from_index": len(missing),
    }
    (plant_dir / "score.json").write_text(
        json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return result


__all__ = ["masked_clear", "score", "strays"]
