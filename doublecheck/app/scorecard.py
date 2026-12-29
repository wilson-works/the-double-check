from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

HELD_BACK_EVERY = 5
_SHA = re.compile(r"^[0-9a-f]{64}$")
STORE_VERSION = 1


@dataclass(frozen=True)
class Counts:
    files: int = 0
    id_planted: int = 0
    id_misses: int = 0
    name_planted: int = 0
    name_misses: int = 0
    mask_planted: int = 0
    wrong_masks: int = 0
    amounts_planted: int = 0
    amounts_right: int = 0
    unreadable: int = 0

    @property
    def wrong_mask_rate(self) -> int:
        return self.wrong_masks * 10000 // self.mask_planted if self.mask_planted else 0

    @property
    def amounts_wrong(self) -> int:
        return self.amounts_planted - self.amounts_right


class Card(dict):

    def __init__(self, counts: dict[str, Counts] | None = None, set_id: str = "") -> None:
        super().__init__(counts or {})
        self.set_id = set_id


def set_id_of(fingerprints: Any) -> str:
    shas = sorted(set(fingerprints))
    if not all(_SHA.match(str(s)) for s in shas):
        raise ValueError("a fingerprint is 64 lowercase hex digits")
    return hashlib.sha256(",".join(shas).encode("ascii")).hexdigest()


SET_FIELDS = ("files", "id_planted", "name_planted", "mask_planted", "amounts_planted")
WORSE_WHEN_UP = (("id_misses", "ID misses"), ("name_misses", "name misses"), ("wrong_masks", "wrong masks"),
                 ("amounts_wrong", "amounts wrong"), ("unreadable", "unreadable pages"))


def chosen_held_back(sha256: str) -> bool:
    if not _SHA.match(str(sha256)):
        raise ValueError("a fingerprint is 64 lowercase hex digits")
    return int(sha256[:8], 16) % HELD_BACK_EVERY == 0


def _read(store: Path) -> dict[str, bool]:
    try:
        body = json.loads(Path(store).read_text(encoding="utf-8"))
        decided = body["decided"]
        if not isinstance(decided, dict) or not all(_SHA.match(k) and isinstance(v, bool) for k, v in decided.items()):
            raise ValueError
        return decided
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("the held-back file cannot be read, so nothing was decided") from None


def _write(store: Path, decided: dict[str, bool]) -> None:
    store = Path(store)
    store.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"version": STORE_VERSION, "decided": dict(sorted(decided.items()))}, indent=1) + "\n"
    fd, tmp = tempfile.mkstemp(dir=store.parent, prefix=".heldback.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        os.replace(tmp, store)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def decide(store: Path, sha256: str) -> bool:
    decided = _read(store)
    if sha256 not in decided:
        decided[sha256] = chosen_held_back(sha256)
        _write(store, decided)
    return decided[sha256]


def for_training(store: Path, sha256: str) -> bool:
    return not decide(store, sha256)


def _problem(before: dict[str, Counts], after: dict[str, Counts]) -> str | None:
    ids = (getattr(before, "set_id", ""), getattr(after, "set_id", ""))
    if not all(ids) or ids[0] != ids[1]:
        return "The two scorecards were not made over the same documents, so they are not compared."
    if set(before) != set(after) or "all" not in before:
        return "The two scorecards do not hold the same kinds of document."
    for kind in sorted(before):
        for name in SET_FIELDS:
            if getattr(before[kind], name) != getattr(after[kind], name):
                return "The two scorecards do not measure the same documents, so they are not compared."
    return None


def compare(before: dict[str, Counts], after: dict[str, Counts]) -> dict[str, Any]:
    problem = _problem(before, after)
    if problem:
        return {"verdict": "refused", "allowed": False, "reasons": [problem], "changes": [],
                "why": "different_documents"}
    worse: list[str] = []
    better: list[str] = []
    changes: list[dict[str, Any]] = []
    for kind in sorted(before):
        for name, words in WORSE_WHEN_UP:
            was, now = getattr(before[kind], name), getattr(after[kind], name)
            if now != was:
                direction = "worse" if now > was else "better"
                (worse if now > was else better).append(f"{words} went from {was} to {now} ({kind})")
                changes.append({"what": name, "kind": kind, "was": was, "now": now, "direction": direction})
    if after["all"].id_misses > 0:
        worse.append(f"ID misses are {after['all'].id_misses}, and a change counts only when they are 0 (all)")
        changes.append({"what": "id_misses_not_zero", "kind": "all", "was": after["all"].id_misses,
                        "now": after["all"].id_misses, "direction": "worse"})
    if worse:
        return {"verdict": "worse", "allowed": False, "reasons": worse, "changes": changes}
    if better:
        return {"verdict": "better", "allowed": True, "reasons": better, "changes": changes}
    return {"verdict": "no change", "allowed": False, "reasons": [], "changes": []}


def counts_dict(counts: Counts) -> dict[str, int]:
    return {**{f.name: getattr(counts, f.name) for f in fields(Counts)}, "wrong_mask_rate": counts.wrong_mask_rate}


__all__ = ["Card", "Counts", "HELD_BACK_EVERY", "SET_FIELDS", "chosen_held_back", "compare", "counts_dict", "decide",
           "for_training", "set_id_of"]
