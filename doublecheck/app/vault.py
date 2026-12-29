from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from doublecheck.app import export, scorecard, vault_cases

from doublecheck.app.vault_counts import HandCounts
from doublecheck.app.vault_delete import Deleting
from doublecheck.app.vault_library import Library
from doublecheck.app.vault_notes import Notes
from doublecheck.app.vault_words import (CLIENT_CODE, DOC_KINDS, KIND_SLUG, LEARN_LISTS, NOTE_KINDS,
                                                      NOTE_MAX, SHA, VaultNotOpened, VaultRefused, _box, _int, _now,
                                                      TAUGHT_WORDS, is_id, kind_slug, picture_of, read_file, replace_file,
                                                      two_decimals)

KIND_BY_EXT = {".csv": "csv", ".xlsx": "xlsx", ".xls": "xls", ".txt": "txt", ".pdf": "pdf", ".docx": "docx"}
PICTURES = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png"}
MAX_BYTES = 100 * 1024 * 1024
TEXT_CHECKED = "text_checked_pages"
TEXT_LEFT_OUT = "text_left_out_pages"
AMOUNT_VALUE = re.compile(r"^-?\d{1,12}(?:\.\d{1,2})?$")
OPS = ("add_mask", "remove_mask", "fix_amount", "unreadable_page")
ALIAS = {"add": "add_mask", "remove": "remove_mask", "fix": "fix_amount", "unreadable": "unreadable_page"}


def _shown(page: dict[str, Any], run: dict[str, Any] | None) -> int:
    pic = picture_of(page)
    return pic if 0 < pic <= int((run or {}).get("pictures") or 0) else int(page["n"])


_MARKERS = re.compile(r"\[(?:HELD LINE \d+|page \d+)\]")


_OWN_TOKEN = re.compile(r"\[[A-Z0-9][A-Z0-9_-]*\]")


LEFT_OUT = "[this page's text is left out of the copy]"
LOOK_OVER = "Look over every word there, mask any name, and tick that the page's text has nothing private"


def names_said(pages: list[int]) -> str:
    return (f"The text is what is sent, and no model checked the names on page{'s' if len(pages) > 1 else ''} "
            f"{', '.join(str(n) for n in pages)}")


_BOXED = re.compile(r"\[[A-Z_]+-HAND\]")


def _columns(text: str, put: list[tuple[int, int, str]], line: str) -> list[int | None]:
    made = ""
    at: list[int | None] = []
    k = 0
    for start, end, new in [*put, (len(text), len(text), "")]:
        made += text[k:start] + new
        at += [*range(k, start), *[None] * len(new)]
        k = end
    if made == line:
        return at
    fit = re.fullmatch(r"\S+?".join(f"({re.escape(x)})" for x in _BOXED.split(line)), made)
    if fit is None:
        return []
    out = at[fit.start(1):fit.end(1)]
    for g, token in enumerate(_BOXED.findall(line), start=2):
        out += [*[None] * len(token), *at[fit.start(g):fit.end(g)]]
    return out


def _inside_a_repo(root: Path) -> bool:
    return any((p / ".git").exists() for p in (root, *root.parents))


class Vault(Notes, Library, Deleting, HandCounts):
    def __init__(self, root: str | Path) -> None:
        root = Path(root)
        if not root.is_dir():
            raise VaultRefused("The vault folder is not there. It is made by a person, never by this tool.")
        self.root = root.resolve()
        try:
            os.listdir(self.root)
            fd, probe = tempfile.mkstemp(dir=self.root, prefix=".open-check-")
            os.close(fd)
            os.unlink(probe)
            (self.root / "work").mkdir(exist_ok=True)
        except PermissionError:
            raise VaultNotOpened("This account cannot open the vault folder.") from None
        if _inside_a_repo(self.root):
            raise VaultRefused("The vault folder is inside a repository. Choose a folder outside every repository.")
        self._sweep_deleted()

    def _sub(self, *parts: str) -> Path:
        path = self.root.joinpath(*parts)
        if os.path.abspath(path) != str(path.resolve()) and path.exists():
            raise VaultRefused("A folder in the vault is a link, so nothing was written.")
        if self.root not in (path.resolve(), *path.resolve().parents):
            raise VaultRefused("That is outside the vault, so nothing was written.")
        return path

    def doc_dir(self, sha: str) -> Path:
        if not SHA.match(str(sha)):
            raise VaultRefused("That is not a document fingerprint.")
        return self._sub("docs", sha)

    @property
    def heldback(self) -> Path:
        return self._sub("heldback.json")

    @property
    def export_dir(self) -> Path:
        return self._sub("export")

    def _write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            replace_file(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    pictures = False

    def _kinds(self) -> dict[str, str]:
        return {**KIND_BY_EXT, **(PICTURES if self.pictures else {})}

    def drop(self, name: str, data: bytes) -> dict[str, Any]:
        ext = Path(str(name)).suffix.lower()
        if ext not in self._kinds():
            raise VaultRefused("That kind of file is not taken here.")
        if not data or len(data) > MAX_BYTES:
            raise VaultRefused("The file is empty or too large.")
        sha = hashlib.sha256(data).hexdigest()
        folder = self.doc_dir(sha)
        meta_path = folder / "meta.json"
        if meta_path.is_file():
            return self.meta(sha)
        self._write(folder / f"original{ext}", data)
        meta = {"sha256": sha, "kind": self._kinds()[ext], "ext": ext, "bytes": len(data),
                "name": " ".join(str(name).replace("\\", "/").rsplit("/", 1)[-1].split())[:120],
                "held_back": scorecard.decide(self.heldback, sha),
                "dropped_at": datetime.now().astimezone().isoformat(timespec="microseconds")}
        self._write(meta_path, (json.dumps(meta, indent=1) + "\n").encode("utf-8"))
        return meta

    def take_inbox(self) -> list[dict[str, Any]]:
        inbox = self._sub("inbox")
        taken = []
        for path in sorted(inbox.iterdir()) if inbox.is_dir() else []:
            if path.is_file() and not path.is_symlink() and path.suffix.lower() in self._kinds():
                taken.append(self.drop(path.name, path.read_bytes()))
        return taken

    def inbox_waiting(self) -> int:
        inbox = self._sub("inbox")
        cache = self.__dict__.setdefault("_inbox_seen", {})
        waiting = 0
        try:
            paths = sorted(inbox.iterdir()) if inbox.is_dir() else []
        except OSError:
            return 0
        for path in paths:
            try:
                if not path.is_file() or path.is_symlink() or path.suffix.lower() not in self._kinds():
                    continue
                st = path.stat()
                key = (path.name, st.st_size, st.st_mtime_ns)
                if key not in cache:
                    cache[key] = hashlib.sha256(path.read_bytes()).hexdigest()
                if not (self._sub("docs") / cache[key]).is_dir():
                    waiting += 1
            except OSError:
                continue
        return waiting

    def meta(self, sha: str) -> dict[str, Any]:
        try:
            return json.loads(read_file(self.doc_dir(sha) / "meta.json"))
        except (OSError, ValueError):
            raise VaultRefused("There is no such document.") from None

    def docs(self) -> list[dict[str, Any]]:
        folder = self._sub("docs")
        found = []
        for p in sorted(folder.iterdir()) if folder.is_dir() else []:
            if p.is_dir() and SHA.match(p.name):
                try:
                    found.append(self.meta(p.name))
                except VaultRefused:
                    continue
        return found

    def picture(self, sha: str, n: int) -> Path | None:
        run = self.run(sha)
        if run is None or not 1 <= n <= int(run.get("pictures", 0)):
            return None
        path = self.doc_dir(sha) / "pictures" / f"{n}.png"
        return path if path.is_file() and not path.is_symlink() else None

    def original(self, sha: str) -> Path:
        return self.doc_dir(sha) / f"original{self.meta(sha)['ext']}"

    def save_run(self, sha: str, run: dict[str, Any]) -> None:
        for page in run.get("pages", []):
            page.setdefault("read_by", "rules")
        unread = {_shown(p, run) for p in run.get("pages", []) if p.get("names_unread")}
        if unread and (self.doc_dir(sha) / "meta.json").is_file():
            meta = self.meta(sha)
            if unread & set(meta.get(TEXT_CHECKED, [])):
                self._save_meta(sha, {**meta, TEXT_CHECKED: sorted(set(meta[TEXT_CHECKED]) - unread)})
        self._write(self.doc_dir(sha) / "run.json", (json.dumps(run, indent=1) + "\n").encode("utf-8"))
        self.unconfirm(sha, pages_too=True)
        self._corrected(sha)

    def run(self, sha: str) -> dict[str, Any] | None:
        try:
            return json.loads(read_file(self.doc_dir(sha) / "run.json"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise VaultRefused("The last run cannot be read.") from None

    def history(self, sha: str) -> list[dict[str, Any]]:
        path = self.doc_dir(sha) / "history.jsonl"
        if not path.is_file():
            return []
        try:
            return [json.loads(line) for line in read_file(path).splitlines() if line.strip()]
        except ValueError:
            raise VaultRefused("The edit history cannot be read.") from None

    def _append(self, sha: str, record: dict[str, Any]) -> dict[str, Any]:
        path = self.doc_dir(sha) / "history.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"n": len(self.history(sha)) + 1,
                  "at": datetime.now().astimezone().isoformat(timespec="seconds"), **record}
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return record

    @staticmethod
    def effective(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        active: dict[int, dict[str, Any]] = {}
        undone: list[int] = []
        for r in history:
            if r["op"] == "undo":
                active.pop(r["of"], None)
                undone.append(r["of"])
            elif r["op"] == "redo":
                n = r["of"]
                original = next(h for h in history if h["n"] == n)
                active[n] = original
                undone.remove(n)
            elif r["op"] == "take_back":
                active.pop(r["of"], None)
            else:
                active[r["n"]] = r
                undone.clear()
        return [active[n] for n in sorted(active)]

    def edit(self, sha: str, change: dict[str, Any], who: str, kinds: list[str]) -> dict[str, Any]:
        history = self.history(sha)
        change = {**change, "op": ALIAS.get(change.get("op"), change.get("op"))}
        op = change["op"]
        if op in ("undo", "redo"):
            if op == "undo":
                live = self.effective(history)
                if not live:
                    raise VaultRefused("There is nothing to undo.")
                of = live[-1]["n"]
            else:
                stack = self._redo_stack(history)
                if not stack:
                    raise VaultRefused("There is nothing to redo.")
                of = stack[-1]
            record = self._append(sha, {"op": op, "of": of, "who": who})
        elif op == "take_back":
            record = self._append(sha, {"op": op, "of": self._to_take_back(history, change.get("of")), "who": who})
        elif op in OPS:
            record = self._append(sha, {"op": op, "who": who, **self._valid(sha, change, kinds)})
            self._anchor(sha, record)
        else:
            raise VaultRefused("That is not an edit this tool takes.")
        self.lessons_follow(sha, record)
        self.unconfirm(sha)
        self._corrected(sha)
        return record

    def _anchor(self, sha: str, record: dict[str, Any]) -> None:
        if record["op"] not in ("add_mask", "fix_amount") or "line" not in record:
            return
        run = self.run(sha)
        page = next((p for p in (run or {"pages": []})["pages"] if p["n"] == record["page"]), None)
        if page is None:
            return
        got = self._anchors(sha)
        got[str(record["n"])] = page["lines"][record["line"]][record["start"]:record["end"]]
        self._write(self.doc_dir(sha) / "anchors.json", json.dumps(got).encode("utf-8"))

    def _anchors(self, sha: str) -> dict[str, str]:
        try:
            got = json.loads(read_file(self.doc_dir(sha) / "anchors.json"))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _where(line: str, e: dict[str, Any], anchor: str | None, taken: list[tuple[int, int]],
               masks: list[tuple[int, int]]) -> tuple[int, int] | None:
        start, end = e["start"], e["end"]
        if anchor is None:
            return start, end
        if line[start:end] == anchor and not any(start < b and a < end for a, b in taken):
            return start, end
        guarded = [m.span() for m in _MARKERS.finditer(line)] + masks + taken
        spots = [(m.start(), m.end()) for m in re.finditer(re.escape(anchor), line) if anchor
                 and not any(m.start() < b and a < m.end() for a, b in guarded)]
        if not spots:
            return None
        return min(spots, key=lambda s: abs(s[0] - start))

    @staticmethod
    def _redo_stack(history: list[dict[str, Any]]) -> list[int]:
        undone: list[int] = []
        for r in history:
            if r["op"] == "undo":
                undone.append(r["of"])
            elif r["op"] == "redo":
                undone.remove(r["of"])
            elif r["op"] != "take_back":
                undone.clear()
        return undone

    @staticmethod
    def _to_take_back(history: list[dict[str, Any]], of: Any) -> int:
        if not _int(of) or not any(h["n"] == of and h["op"] in OPS for h in history):
            raise VaultRefused("There is no such change.")
        if any(h["op"] == "take_back" and h["of"] == of for h in history):
            raise VaultRefused("That change is already taken back.")
        if of not in {e["n"] for e in Vault.effective(history)}:
            raise VaultRefused("That change is undone, so there is nothing to take back.")
        return of

    def _valid(self, sha: str, c: dict[str, Any], kinds: list[str]) -> dict[str, Any]:
        run = self.run(sha)
        if run is None:
            raise VaultRefused("Run the document before marking it.")
        if c["op"] == "add_mask" and c.get("box") is not None and not {"line", "start", "end"} & set(c):
            return self._box_miss(run, c, kinds)
        page = next((p for p in run["pages"] if p["n"] == c.get("page")), None)
        if page is None:
            raise VaultRefused("There is no such page.")
        out: dict[str, Any] = {"page": page["n"]}
        if c["op"] == "unreadable_page":
            return out
        line, start, end = (c.get(k) for k in ("line", "start", "end"))
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (line, start, end)) \
                or not 0 <= line < len(page["lines"]) or not 0 <= start < end <= len(page["lines"][line]):
            raise VaultRefused("That place is not on the page.")
        out.update(line=line, start=start, end=end)
        box = c.get("box")
        if box is not None:
            if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and not
                                                                      isinstance(v, bool) and 0 <= v <= 1e6 for v in box)):
                raise VaultRefused("That box is not four numbers.")
            out["box"] = box
        if c["op"] == "add_mask":
            if c.get("kind") not in kinds:
                raise VaultRefused("That is not a kind this tool masks.")
            out["kind"] = c["kind"]
        elif c["op"] == "remove_mask":
            if not any(m["line"] == line and m["start"] == start and m["end"] == end for m in page["masks"]):
                raise VaultRefused("There is no mask there to remove.")
        else:
            if not isinstance(c.get("value"), str) or not AMOUNT_VALUE.fullmatch(c["value"]):
                raise VaultRefused("An amount is a number such as 1234.56.")
            out["value"] = two_decimals(c["value"])
        return out

    @staticmethod
    def _box_miss(run: dict[str, Any], c: dict[str, Any], kinds: list[str]) -> dict[str, Any]:
        page, box, want = c.get("page"), c.get("box"), c.get("picture")
        found = next((p for p in run["pages"] if p["n"] == page), None) if _int(page) else None
        if found:
            picture = picture_of(found)
        elif page is None and _int(want):
            picture = want
        else:
            picture = 0
        if (want is not None and want != picture) or not (_int(picture) and 1 <= picture <= int(run.get("pictures", 0))):
            raise VaultRefused("There is no such picture.")
        numbers = isinstance(box, list) and len(box) == 4 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)
        if not numbers or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
            raise VaultRefused("That box is not on the picture.")
        if c.get("kind") not in kinds:
            raise VaultRefused("That is not a kind this tool masks.")
        return {"page": page if found else None, "picture": picture, "box": [float(v) for v in box], "kind": c["kind"]}

    def corrected_text(self, sha: str) -> str:
        run = self.run(sha)
        live = self.effective(self.history(sha))
        out: list[str] = []
        anchors, lost = self._anchors(sha), 0
        flagged = [p for p in (run or {"pages": []})["pages"] if p.get("flagged")]
        if flagged:
            hand = [p for p in flagged if any(e["op"] == "add_mask" and "box" in e and e.get("page") == p["n"] for e in live)]
            out.append("[Pages Double Check could not read: " + ", ".join(str(p["picture"]) for p in flagged)
                       + ". Marked by hand: " + (", ".join(str(p["picture"]) for p in hand) or "none") + ".]")
        left_out = set(self.meta(sha).get(TEXT_LEFT_OUT, [])) if (self.doc_dir(sha) / "meta.json").is_file() else set()
        for page in (run or {"pages": []})["pages"]:
            if not page.get("flagged") and _shown(page, run) in left_out:
                out.append(f"[page {page['n']}]")
                out.append(LEFT_OUT)
                continue
            if not (page["lines"] and page["lines"][0].startswith("[page ")):
                out.append(f"[page {page['n']}]")
            edits = [e for e in live if e.get("page") == page["n"]]
            if page.get("flagged"):
                out.append(page["lines"][0])
                for i, e in enumerate((e for e in edits if e["op"] == "add_mask" and "box" in e), start=1):
                    out.append(f"[{e['kind']}-] (by hand, box {i} on page {page['picture']})")
                if any(e["op"] == "unreadable_page" for e in edits):
                    out.append("[marked unreadable]")
                continue
            for i, text in enumerate(page["lines"]):
                put, gone = self._line_edits(page, i, edits, anchors)
                lost += gone
                for start, end, new in reversed(put):
                    text = text[:start] + new + text[end:]
                out.append(text)
            boxes = sum(1 for e in edits if e["op"] == "add_mask" and "box" in e and "line" not in e)
            if boxes:
                out.append(f"[{boxes} box(es) masked by hand on the picture of this page]")
            if any(e["op"] == "unreadable_page" for e in edits):
                out.append("[marked unreadable]")
        loose = sum(1 for e in live if e["op"] == "add_mask" and "box" in e and e.get("page") is None)
        if loose:
            out.append(f"[{loose} box(es) masked by hand on page pictures the reading has no text page for]")
        if lost:
            out.append(f"[{lost} hand mask(s) could not be placed after the document was read again; check the copy]")
        removed = sum(1 for e in live if e["op"] == "remove_mask")
        if removed:
            out.append(f"[{removed} mask(s) marked wrong; the original text is not kept in this copy]")
        return "\n".join(out) + "\n"

    def _line_edits(self, page: dict[str, Any], i: int, edits: list[dict[str, Any]],
                    anchors: dict[str, str]) -> tuple[list[tuple[int, int, str]], int]:
        text = page["lines"][i]
        taken: list[tuple[int, int]] = []
        spans = [(m["start"], m["end"]) for m in page["masks"] if m["line"] == i
                 and _OWN_TOKEN.fullmatch(text[m["start"]:m["end"]])]
        put: list[tuple[int, int, str]] = []
        lost = 0
        for e in (e for e in edits if e.get("line") == i and e["op"] in ("add_mask", "fix_amount")):
            at = self._where(text, e, anchors.get(str(e["n"])), taken, spans)
            if at is None:
                lost += 1
                continue
            taken.append(at)
            put.append((at[0], at[1], f"[{e['kind']}-]" if e["op"] == "add_mask" else two_decimals(e["value"])))
        return sorted(put), lost

    def copy_places(self, sha: str, copy: list[str]) -> dict[int, tuple[int, int, list[int | None]]]:
        run = self.run(sha) or {"pages": []}
        live, anchors = self.effective(self.history(sha)), self._anchors(sha)
        got: dict[int, tuple[int, int, list[int | None]]] = {}
        cursor = 0
        for page in run["pages"]:
            own = page["lines"]
            inside = bool(own and own[0].startswith("[page "))
            head = own[0] if inside else f"[page {page['n']}]"
            if head not in copy[cursor:]:
                continue
            at = copy.index(head, cursor) + (0 if inside else 1)
            cursor = at + 1
            if page.get("flagged") or copy[at:at + 1] == [LEFT_OUT] or len(copy) < at + len(own):
                continue
            edits = [e for e in live if e.get("page") == page["n"]]
            for i, text in enumerate(own):
                got[at + i] = (page["n"], i, _columns(text, self._line_edits(page, i, edits, anchors)[0], copy[at + i]))
            cursor = at + len(own)
        return got

    def sent_text(self, sha: str) -> str:
        from doublecheck.app import adapter

        text = self.corrected_text(sha)
        run = self.run(sha)
        if run is None:
            return text
        return adapter.mask_picture_boxes(self.original(sha), run, self.effective(self.history(sha)), text)[0]

    def hand_words(self, sha: str) -> dict[str, list[dict[str, Any]]]:
        from doublecheck.app import adapter

        run = self.run(sha)
        if run is None:
            return {}
        out: dict[str, list[dict[str, Any]]] = {}
        pages = {p["n"]: p for p in run["pages"] if not p.get("flagged") and not p.get("scanned")}
        for e in self.effective(self.history(sha)):
            if e["op"] == "add_mask" and "box" in e and "line" not in e and e.get("page") in pages:
                page = pages[e["page"]]
                words = adapter.box_words(self.original(sha), int(page.get("pic") or page["n"]), list(e["box"]))
                out.setdefault(str(page["n"]), []).append({"n": e["n"], "kind": e.get("kind") or "NAME", "words": words})
        return out

    def _corrected(self, sha: str) -> None:
        self._write(self.doc_dir(sha) / "corrected.txt", self.sent_text(sha).encode("utf-8"))
        self._masked_pictures(sha)
        if (self.doc_dir(sha) / "meta.json").is_file():
            self._save_meta(sha, {**self.meta(sha), **self.hand_counts(sha)})

    def _masked_pictures(self, sha: str) -> None:
        run = self.run(sha)
        live = self.effective(self.history(sha))
        folder = self.doc_dir(sha) / "masked"
        if folder.is_dir():
            for old in folder.glob("*.png"):
                old.unlink()
        pages = {p["n"]: p for p in (run or {"pages": []})["pages"]}
        by_picture: dict[int, list[list[float]]] = {}
        for e in live:
            if e["op"] != "add_mask" or "box" not in e or "line" in e:
                continue
            n = e.get("picture") or (picture_of(pages[e["page"]]) if e.get("page") in pages else 0)
            if n:
                by_picture.setdefault(int(n), []).append(e["box"])
        for n, boxes in sorted(by_picture.items()):
            source = self.picture(sha, n)
            if source is None:
                continue
            from PIL import Image, ImageDraw

            try:
                with Image.open(source) as image:
                    masked = image.convert("RGB")
            except (OSError, ValueError):
                continue
            draw = ImageDraw.Draw(masked)
            w, h = masked.size
            for x0, y0, x1, y1 in boxes:
                draw.rectangle([round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h)], fill=(0, 0, 0))
            folder.mkdir(exist_ok=True)
            masked.save(folder / f"{n}.png", format="PNG")

    def _save_meta(self, sha: str, meta: dict[str, Any]) -> None:
        self._write(self.doc_dir(sha) / "meta.json", (json.dumps(meta, indent=1) + "\n").encode("utf-8"))

    def set_record(self, sha: str, change: dict[str, Any]) -> dict[str, Any]:
        meta = self.meta(sha)
        if "kind" in change:
            kind = change["kind"]
            if kind in DOC_KINDS:
                meta["doc_kind"], meta["doc_kind_label"] = kind, DOC_KINDS[kind]
            elif kind == "other":
                words = " ".join(str(change.get("other", "")).split())[:40]
                slug = kind_slug(words)
                if not slug or not KIND_SLUG.match(slug):
                    raise VaultRefused("Type the kind of document in a few words.")
                meta["doc_kind"], meta["doc_kind_label"] = slug, DOC_KINDS.get(slug, words)
            elif kind in ("", None):
                meta.pop("doc_kind", None)
                meta.pop("doc_kind_label", None)
            else:
                raise VaultRefused("That is not a kind of document this tool knows.")
        if "client" in change:
            code = "".join(str(change.get("client") or "").split()).upper()
            if code and not CLIENT_CODE.match(code):
                raise VaultRefused("A client code is letters and digits only, at most 8, never a name.")
            if code:
                meta["client_code"] = code
            else:
                meta.pop("client_code", None)
        self._save_meta(sha, meta)
        return meta

    def unconfirm(self, sha: str, pages_too: bool = False) -> None:
        try:
            meta = self.meta(sha)
        except VaultRefused:
            return
        keys = ("confirmed_at", "confirmed_version") + (("checked_pages",) if pages_too else ())
        if any(k in meta for k in keys):
            for k in keys:
                meta.pop(k, None)
            self._save_meta(sha, meta)

    def pages_needing_text(self, sha: str) -> list[int]:
        from doublecheck.app import adapter

        run = self.run(sha) or {"pages": []}
        meta = self.meta(sha)
        cleared = set(meta.get(TEXT_CHECKED, [])) | set(meta.get(TEXT_LEFT_OUT, []))
        live = self.effective(self.history(sha))
        pages = {p["n"]: p for p in run["pages"]}
        need = set(adapter.picture_boxes_need_text(run, live))
        pictures = int(run.get("pictures") or 0)
        loose = [p for p in run["pages"] if not p.get("flagged") and not 0 < picture_of(p) <= pictures]
        boxes = [e for e in live if e["op"] == "add_mask" and "box" in e and "line" not in e and e.get("page") is None]
        if loose and boxes:
            last = max(e["n"] for e in boxes)
            if not any(e["op"] == "add_mask" and "line" in e and e.get("page") in {p["n"] for p in loose} and e["n"] > last
                       for e in live):
                need.update(p["n"] for p in loose)
        shown = {_shown(pages[n], run) for n in need if n in pages}
        return sorted((shown - cleared) | set(self.names_to_look_over(sha)))

    def names_to_look_over(self, sha: str) -> list[int]:
        run, meta = self.run(sha) or {"pages": []}, self.meta(sha)
        return sorted({_shown(p, run) for p in run["pages"] if p.get("names_unread")}
                      - set(meta.get(TEXT_CHECKED, [])) - set(meta.get(TEXT_LEFT_OUT, [])))

    def set_page_text(self, sha: str, picture: Any, checked: Any = None, left_out: Any = None) -> dict[str, Any]:
        run = self.run(sha) or {"pages": []}
        if not _int(picture) or picture not in {_shown(p, run) for p in run["pages"]}:
            raise VaultRefused("There is no such page.")
        meta = self.meta(sha)
        for key, on in ((TEXT_CHECKED, checked), (TEXT_LEFT_OUT, left_out)):
            if on is None:
                continue
            pages = set(meta.get(key, []))
            (pages.add if on is True else pages.discard)(picture)
            meta[key] = sorted(pages)
        meta.pop("confirmed_at", None)
        meta.pop("confirmed_version", None)
        self._save_meta(sha, meta)
        self._corrected(sha)
        return meta

    def unmarked_flagged(self, sha: str) -> list[int]:
        run = self.run(sha) or {"pages": []}
        live = self.effective(self.history(sha))
        return [picture_of(p) or p["n"] for p in run["pages"] if p.get("flagged") and not any(
            e.get("page") == p["n"] and (e["op"] == "unreadable_page" or (e["op"] == "add_mask" and "box" in e)) for e in live)]

    def mark_sent(self, sha: str, purpose: str) -> dict[str, Any]:
        meta = self.meta(sha)
        meta["sent"] = [*meta.get("sent", []), {"purpose": purpose, "at": _now()}]
        self._save_meta(sha, meta)
        return meta

    def confirm(self, sha: str) -> dict[str, Any]:
        version = self.copy_version(sha)
        run = self.run(sha)
        if run is None or not run.get("pages"):
            raise VaultRefused("Read the document before confirming its redactions.")
        meta = self.meta(sha)
        left = self.unmarked_flagged(sha)
        if left:
            many = len(left) > 1
            raise VaultRefused(f"Double Check could not read page{'s' if many else ''} {', '.join(str(n) for n in left)}. "
                               f"Box anything private on {'them' if many else 'it'}, or mark {'them' if many else 'it'} "
                               "can't be read, first.")
        names = self.names_to_look_over(sha)
        if names:
            raise VaultRefused(f"{names_said(names)}. {LOOK_OVER}, first.")
        need = self.pages_needing_text(sha)
        if need:
            many = len(need) > 1
            raise VaultRefused(f"The text is what is sent. Mask the words you boxed in the text of page{'s' if many else ''} "
                               f"{', '.join(str(n) for n in need)}, or tick that its text has nothing private, first.")
        from doublecheck.app import adapter, identity_swap

        left = identity_swap.checks_left(self, sha, adapter.load_identity)
        if left:
            many = len(left) > 1
            raise VaultRefused(f"Page{'s' if many else ''} {', '.join(str(n) for n in left)} may still show the client's "
                               "name. Mask those words, or tick that page's text as checked, first.")
        meta["confirmed_at"] = _now()
        meta["confirmed_version"] = version
        self._save_meta(sha, meta)
        return meta

    def _cards(self) -> list[Path]:
        folder = self._sub("scores")
        return sorted(p for p in folder.glob("card-????.json") if p.is_file()) if folder.is_dir() else []

    def save_card(self, card: scorecard.Card) -> int:
        set_id = getattr(card, "set_id", "")
        if not re.fullmatch(r"[0-9a-f]{64}", str(set_id)):
            raise VaultRefused("A scorecard needs the set id of the documents it measured.")
        kinds = {k: scorecard.counts_dict(v) for k, v in card.items()}
        body = {"version": 1, "made_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "set_id": set_id, "kinds": kinds}
        export.check_score({"state": "one", "set_id": set_id, "after": kinds})
        n = len(self._cards()) + 1
        self._write(self._sub("scores") / f"card-{n:04d}.json", (json.dumps(body, indent=1) + "\n").encode("utf-8"))
        return n

    def mark_in_use(self, n: int) -> None:
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(self._cards()):
            raise VaultRefused("There is no such scorecard.")
        self._write(self._sub("scores") / "in-use.json", (json.dumps({"card": n}) + "\n").encode("utf-8"))

    def _card(self, path: Path) -> scorecard.Card:
        body = json.loads(path.read_text(encoding="utf-8"))
        return scorecard.Card({k: scorecard.Counts(**{f: v[f] for f in scorecard.Counts.__dataclass_fields__})
                               for k, v in body["kinds"].items()}, body["set_id"])

    def score_view(self) -> dict[str, Any]:
        cards = self._cards()
        if not cards:
            return {"state": "not_built", "why": export.SCORE_NOT_BUILT}
        try:
            after = self._card(cards[-1])
            marked = json.loads((self._sub("scores") / "in-use.json").read_text(encoding="utf-8"))["card"] \
                if (self._sub("scores") / "in-use.json").is_file() else 1
            before = self._card(cards[marked - 1])
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            raise VaultRefused("The scorecards cannot be read.") from None
        as_dicts = lambda card: {k: scorecard.counts_dict(v) for k, v in card.items()}
        if cards[marked - 1] == cards[-1]:
            body: dict[str, Any] = {"state": "one", "set_id": after.set_id, "after": as_dicts(after)}
        else:
            verdict = scorecard.compare(before, after)
            body = {"state": "ready", "set_id": after.set_id, "before": as_dicts(before), "after": as_dicts(after),
                    "verdict": verdict["verdict"], "allowed": "yes" if verdict["allowed"] else "no",
                    "changes": verdict["changes"]}
            if "why" in verdict:
                body["why"] = verdict["why"]
        export.check_score(body)
        return body

    def export_shapes(self) -> tuple[Path, dict[str, Any]]:
        shapes: list[dict[str, Any]] = []
        documents = 0
        for meta in self.docs():
            if meta["held_back"]:
                continue
            run = self.run(meta["sha256"])
            live = self.effective(self.history(meta["sha256"]))
            if run is None or not live:
                continue
            documents += 1
            page_kind = "pdf_low_res" if any(p.get("read_by") == "model-low-res" for p in run["pages"]) else meta["kind"]
            for e in live:
                if e["op"] == "add_mask" and "line" not in e:
                    shapes.append(export.shape("missed", e["kind"], "", "", page_kind))
                    continue
                page = next(p for p in run["pages"] if p["n"] == e["page"])
                if e["op"] == "unreadable_page":
                    shapes.append(export.shape("unreadable_page", "NAME", "", "", page_kind))
                    continue
                line = page["lines"][e["line"]]
                kind = e.get("kind", "AMOUNT")
                miss = {"add_mask": "missed", "remove_mask": "wrong_mask", "fix_amount": "wrong_amount"}[e["op"]]
                if e["op"] == "remove_mask":
                    kind = next((m["kind"] for m in page["masks"] if m["line"] == e["line"] and m["start"] == e["start"]),
                                "NAME")
                    kind = kind if kind in export.KINDS else "NAME"
                shapes.append(export.shape(miss, kind, line[e["start"]:e["end"]], line, page_kind))
        shapes += vault_cases.shapes(self)
        body = export.report(shapes, documents)
        return export.write(self.export_dir, body), body
