from __future__ import annotations

import hashlib
import json
from typing import Any

from doublecheck.app.vault_words import read_file

HEADER_LINES = 8
HAND_BY_KIND = "hand_masks_by_kind"
HAND_BY_PLACE = "hand_masks_by_place"
COPY_KEYS = ("statement_edits", "text_checked_pages", "text_left_out_pages")


class HandCounts:

    def copy_version(self, sha: str) -> dict[str, Any]:
        def mark(name: str) -> str:
            path = self.doc_dir(sha) / name
            return hashlib.sha256(read_file(path).encode("utf-8")).hexdigest() if path.is_file() else ""

        meta = self.meta(sha)
        kept = json.dumps({k: meta[k] for k in COPY_KEYS if meta.get(k)}, sort_keys=True)
        return {"run_sha256": mark("run.json"), "edits": len(self.history(sha)),
                "history_sha256": mark("history.jsonl"), "record_sha256": hashlib.sha256(kept.encode("utf-8")).hexdigest()}

    def hand_counts(self, sha: str) -> dict[str, Any]:
        run = self.run(sha) or {"pages": []}
        pages = {p["n"]: p for p in run.get("pages", [])}
        by_kind: dict[str, dict[str, int]] = {"text": {}, "picture_box": {}, "unmask": {}}
        by_place: dict[str, dict[str, int]] = {"header": {}, "transaction": {}, "other": {}}
        for e in self.effective(self.history(sha)):
            if e["op"] == "add_mask":
                what, kind = ("text" if "line" in e else "picture_box"), str(e.get("kind") or "NAME")
            elif e["op"] == "remove_mask":
                page = pages.get(e.get("page"), {})
                what = "unmask"
                kind = next((str(m.get("kind")) for m in page.get("masks", [])
                             if m.get("line") == e.get("line") and m.get("start") == e.get("start")), "NAME")
            else:
                continue
            by_kind[what][kind] = by_kind[what].get(kind, 0) + 1
            if "line" not in e:
                continue
            page = pages.get(e.get("page"), {})
            rows = {int(r["line"]) for r in page.get("rows") or [] if "line" in r}
            place = "transaction" if e["line"] in rows else "header" if e["line"] < HEADER_LINES else "other"
            by_place[place][what] = by_place[place].get(what, 0) + 1
        return {HAND_BY_KIND: {k: dict(sorted(v.items())) for k, v in by_kind.items()},
                HAND_BY_PLACE: {k: dict(sorted(v.items())) for k, v in by_place.items()}}
