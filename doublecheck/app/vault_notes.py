from __future__ import annotations

import json
from typing import Any

from doublecheck.app.vault_words import NOTE_KINDS, NOTE_MAX, VaultRefused, _box, _int, _now, read_file


class Notes:

    def findings(self, sha: str) -> list[dict[str, Any]]:
        path = self.doc_dir(sha) / "findings.json"
        if not path.is_file():
            return []
        try:
            items = json.loads(read_file(path))
        except (OSError, ValueError):
            raise VaultRefused("The notes cannot be read.") from None
        return items if isinstance(items, list) else []

    def _save_findings(self, sha: str, items: list[dict[str, Any]]) -> None:
        self._write(self.doc_dir(sha) / "findings.json", (json.dumps(items, indent=1) + "\n").encode("utf-8"))

    def finding(self, sha: str, change: dict[str, Any], who: str) -> list[dict[str, Any]]:
        self.meta(sha)
        items = self.findings(sha)
        op = change.get("op")
        if op == "add":
            kind, note = change.get("kind"), str(change.get("note") or "").strip()
            if kind not in NOTE_KINDS:
                raise VaultRefused("Pick what kind of problem it is.")
            if not note and kind == "other":
                raise VaultRefused("Write a few words about the problem.")
            if len(note) > NOTE_MAX:
                raise VaultRefused("That note is too long.")
            run = self.run(sha) or {"pages": [], "pictures": 0}
            picture, page = change.get("picture"), change.get("page")
            if picture is not None and not (_int(picture) and 1 <= picture <= max(int(run.get("pictures", 0)),
                                                                              len(run["pages"]))):
                raise VaultRefused("There is no such page.")
            if page is not None and not (_int(page) and any(p["n"] == page for p in run["pages"])):
                raise VaultRefused("There is no such page.")
            box = None
            if change.get("box") is not None:
                box = _box(change["box"])
                if box is None or picture is None:
                    raise VaultRefused("That box is not on the picture.")
            edit = self._edit_for_note(sha, change, items) if kind == "wrong_mask" else None
            item = {"id": max((i["id"] for i in items), default=0) + 1, "at": _now(), "who": who, "kind": kind,
                    "note": note, "picture": picture, "page": page, "box": box, "status": "open", "fixed_at": None,
                    "saved_at": None, **({"edit": edit} if edit is not None else {})}
            items.append(item)
            self._save_findings(sha, items)
            if change.get("teach", True) is True and note:
                lesson = {"text": note, "from": f"{sha}:{picture or page or 0}", "note": item["id"]}
                self._learn(sha, "notes", {**lesson, **({"edit": edit} if edit is not None else {})})
            return items
        target = next((i for i in items if i["id"] == change.get("id")), None) if _int(change.get("id")) else None
        if target is None:
            raise VaultRefused("There is no such note.")
        if op in ("fixed", "open"):
            target["status"], target["fixed_at"] = op, (_now() if op == "fixed" else None)
        elif op == "remove":
            items.remove(target)
        else:
            raise VaultRefused("That is not something a note can do.")
        self._save_findings(sha, items)
        return items

    def _edit_for_note(self, sha: str, change: dict[str, Any], items: list[dict[str, Any]]) -> int | None:
        history = self.history(sha)
        live = {e["n"] for e in self.effective(history)}
        if change.get("edit") is not None:
            if not (_int(change["edit"]) and change["edit"] in live):
                raise VaultRefused("There is no such change.")
            return change["edit"]
        last = history[-1] if history else None
        if last and last["op"] == "remove_mask" and last["n"] in live and not any(i.get("edit") == last["n"] for i in items):
            return last["n"]
        return None

    def _notes_follow(self, sha: str, n: int, record: dict[str, Any], reopen: bool) -> None:
        items, changed = self.findings(sha), False
        for i in (i for i in items if i.get("edit") == n):
            if not reopen and i["status"] == "open":
                why = "taken back" if record["op"] == "take_back" else "undone"
                i.update(status="fixed", fixed_at=_now(), closed_by=record["n"], closed_who=record["who"],
                         closed_why=f"Closed: the change this note was about was {why}.")
                changed = True
            elif reopen and i.get("closed_by") is not None:
                i.update(status="open", fixed_at=None, reopened_by=record["n"])
                for k in ("closed_by", "closed_who", "closed_why"):
                    i.pop(k, None)
                changed = True
        if changed:
            self._save_findings(sha, items)

    def findings_all(self) -> list[dict[str, Any]]:
        out = []
        for meta in self.docs():
            items = self.findings(meta["sha256"])
            if items:
                out.append({"sha256": meta["sha256"], "name": meta.get("name", ""), "doc_kind": meta.get("doc_kind", ""),
                            "doc_kind_label": meta.get("doc_kind_label", ""), "client_code": meta.get("client_code", ""),
                            "counts": (self.run(meta["sha256"]) or {}).get("counts", {}),
                            "flagged": len((self.run(meta["sha256"]) or {}).get("flagged", [])), "items": items})
        return out

    def mark_saved(self, sha: str, ids: list[int], at: str) -> None:
        items = self.findings(sha)
        for i in items:
            if i["id"] in ids:
                i["saved_at"] = at
        self._save_findings(sha, items)
