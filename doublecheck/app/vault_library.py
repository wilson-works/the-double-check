from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from doublecheck.app.vault_words import (DOC_KINDS, KIND_SLUG, LEARN_LISTS, VaultRefused, _int, _now,
                                                      is_id, picture_of, read_file)


class Library:

    def _learned_file(self, kind: str) -> Path:
        if not KIND_SLUG.match(str(kind)):
            raise VaultRefused("That is not a kind of document this tool knows.")
        return self._sub("learned", f"{kind}.json")

    def _library_of(self, kind: str) -> dict[str, Any]:
        path = self._learned_file(kind)
        try:
            body = json.loads(read_file(path))
        except FileNotFoundError:
            body = {}
        except (OSError, ValueError):
            raise VaultRefused("What Double Check was taught cannot be read.") from None
        return {"kind": kind, **{k: list(body.get(k, [])) for k in LEARN_LISTS}}

    def learned_path(self, sha: str) -> Path | None:
        kind = self.meta(sha).get("doc_kind")
        if not kind:
            return None
        path = self._learned_file(kind)
        return path if path.is_file() else None

    def _learn(self, sha: str, into: str, entry: dict[str, Any]) -> bool:
        meta = self.meta(sha)
        if meta.get("held_back"):
            return False
        kind = meta.get("doc_kind")
        if not kind or not entry.get("text"):
            return False
        body = self._library_of(kind)
        body[into].append({**entry, "at": _now()})
        self._write(self._learned_file(kind), (json.dumps(body, indent=1) + "\n").encode("utf-8"))
        return True

    def teach(self, sha: str, record: dict[str, Any]) -> str:
        if record["op"] not in ("add_mask", "remove_mask") or "line" not in record:
            return "box"
        if self.meta(sha).get("held_back"):
            return "held_back"
        if not self.meta(sha).get("doc_kind"):
            return "no_kind"
        run = self.run(sha) or {"pages": []}
        page = next((p for p in run["pages"] if p["n"] == record["page"]), None)
        if page is None:
            return "no_words"
        at = f"{sha}:{picture_of(page) or page['n']}"
        if record["op"] == "add_mask":
            text = page["lines"][record["line"]][record["start"]:record["end"]]
            entry = {"text": text, "label": record["kind"], "from": at, "edit": record["n"]}
            return "taught" if self._learn(sha, "mask", entry) else "no_words"
        mask = next((m for m in page["masks"] if m["line"] == record["line"] and m["start"] == record["start"]), {})
        if is_id(mask.get("kind"), mask.get("rule")):
            return "id_stays_hidden"
        text = self._words_under(sha, page, record)
        return "taught" if self._learn(sha, "keep", {"text": text, "from": at, "edit": record["n"]}) else "no_words"

    def withdrawals(self, sha: str) -> list[dict[str, Any]]:
        path = self.doc_dir(sha) / "withdrawn.jsonl"
        if not path.is_file():
            return []
        try:
            return [json.loads(line) for line in read_file(path).splitlines() if line.strip()]
        except ValueError:
            raise VaultRefused("The record of withdrawn lessons cannot be read.") from None

    def _log_withdrawal(self, sha: str, rows: list[dict[str, Any]]) -> None:
        path = self.doc_dir(sha) / "withdrawn.jsonl"
        with path.open("a", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(json.dumps(row, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def lessons_follow(self, sha: str, record: dict[str, Any]) -> None:
        if record["op"] not in ("undo", "take_back", "redo"):
            return
        back = record["op"] == "redo"
        (self._restore if back else self._withdraw)(sha, record)
        self._notes_follow(sha, record["of"], record, reopen=back)

    def _withdraw(self, sha: str, record: dict[str, Any]) -> None:
        n = record["of"]
        folder = self._sub("learned")
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            if not KIND_SLUG.match(path.stem):
                continue
            body = self._library_of(path.stem)
            mine = lambda e: e.get("edit") == n and str(e.get("from", "")).startswith(sha + ":")
            gone = [(k, e) for k in LEARN_LISTS for e in body[k] if mine(e)]
            if not gone:
                continue
            self._log_withdrawal(sha, [{"op": "withdraw", "edit": n, "by": record["n"], "who": record["who"], "at": _now(),
                                        "kind": path.stem, "list": k, "lesson": e} for k, e in gone])
            kept = {k: [e for e in body[k] if not mine(e)] for k in LEARN_LISTS}
            self._write(path, (json.dumps({"kind": path.stem, **kept}, indent=1) + "\n").encode("utf-8"))

    def _restore(self, sha: str, record: dict[str, Any]) -> None:
        n = record["of"]
        if self.meta(sha).get("held_back"):
            return
        mine = [r for r in self.withdrawals(sha) if r.get("edit") == n]
        last = max((i for i, r in enumerate(mine) if r["op"] == "restore"), default=-1)
        same = lambda a, b: {k: v for k, v in a.items() if k != "at"} == {k: v for k, v in b.items() if k != "at"}
        for r in [r for r in mine[last + 1:] if r["op"] == "withdraw"]:
            body = self._library_of(r["kind"])
            if any(same(e, r["lesson"]) for e in body[r["list"]]):
                continue
            self._log_withdrawal(sha, [{**r, "op": "restore", "by": record["n"], "who": record["who"], "at": _now()}])
            body[r["list"]].append({**r["lesson"], "at": _now()})
            self._write(self._learned_file(r["kind"]), (json.dumps(body, indent=1) + "\n").encode("utf-8"))

    def _words_under(self, sha: str, page: dict[str, Any], record: dict[str, Any]) -> str:
        key = f"{record['line']}:{record['start']}"
        cover = next((c for c in page.get("covers", []) if c.get("key") == key), None)
        if cover is None or self.meta(sha).get("ext") != ".pdf":
            return ""
        try:
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(str(self.original(sha)))
            try:
                sheet = pdf[int(cover["pic"]) - 1]
                left, bottom, right, top = sheet.get_bbox()
                w, h = right - left, top - bottom
                x0, y0, x1, y1 = cover["box"]
                text = sheet.get_textpage().get_text_bounded(left=left + x0 * w, bottom=top - y1 * h,
                                                             right=left + x1 * w, top=top - y0 * h)
            finally:
                pdf.close()
        except Exception:
            return ""
        return " ".join(str(text).split())[:200]

    def known_texts(self, sha: str, most: int = 400) -> list[str]:
        got: list[str] = [t for t in self._anchors(sha).values() if isinstance(t, str)]
        kind = self.meta(sha).get("doc_kind")
        if kind and KIND_SLUG.match(kind):
            got += [str(e.get("text", "")) for e in self._library_of(kind)["mask"]]
        for page in (self.run(sha) or {"pages": []})["pages"]:
            for m in page.get("masks", []):
                if len(got) >= most:
                    break
                if any(c.get("key") == f"{m['line']}:{m['start']}" for c in page.get("covers", [])):
                    got.append(self._words_under(sha, page, {"line": m["line"], "start": m["start"]}))
        return sorted({" ".join(t.split()) for t in got if t and t.strip()}, key=len, reverse=True)

    def library(self) -> list[dict[str, Any]]:
        folder = self._sub("learned")
        out = []
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            if KIND_SLUG.match(path.stem):
                body = self._library_of(path.stem)
                body["label"] = DOC_KINDS.get(path.stem, path.stem.replace("-", " "))
                out.append(body)
        return out

    def unlearn(self, kind: str, into: str, index: Any) -> dict[str, Any]:
        if into not in LEARN_LISTS:
            raise VaultRefused("That is not a list in the library.")
        body = self._library_of(kind)
        if not _int(index) or not 0 <= index < len(body[into]):
            raise VaultRefused("There is no such item.")
        body[into].pop(index)
        self._write(self._learned_file(kind), (json.dumps(body, indent=1) + "\n").encode("utf-8"))
        return body

    def _forget(self, sha: str) -> None:
        folder = self._sub("learned")
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            if not KIND_SLUG.match(path.stem):
                continue
            body = self._library_of(path.stem)
            kept = {k: [e for e in body[k] if not str(e.get("from", "")).startswith(sha + ":")] for k in LEARN_LISTS}
            if kept != {k: body[k] for k in LEARN_LISTS}:
                self._write(path, (json.dumps({"kind": path.stem, **kept}, indent=1) + "\n").encode("utf-8"))
