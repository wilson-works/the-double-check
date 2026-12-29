from __future__ import annotations

import inspect
import json
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from doublecheck.app import adapter, export, identity_swap, performance, review_map
from doublecheck.app import home_doors, plain_marks, ready, seam_doors
from doublecheck.app import vault as vault_mod
from doublecheck.app.vault import SHA, MAX_BYTES, Vault, VaultRefused

HOST = "127.0.0.1"
PAGE = Path(__file__).parent / "page"
JSON_LIMIT = 64 * 1024
RECORD = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".woff2": "font/woff2",
         ".woff": "font/woff", ".json": "application/json"}
ASSET = re.compile(r"^/((?!api(?:/|$))[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)$")
FALLBACK = (b"<!doctype html><meta charset=utf-8><title>Double Check review</title>"
            b"<p>The review server is running. The page is not installed.</p>")
CSP = "default-src 'self'"
SECOND_LOOK = "The local model checks names while the run reads the document"
SECOND_LOOK_FAILED = "The local model's name check did not run: the run stopped"
SECOND_LOOK_UNSAID = "The local model's name check did not run: this run did not report it"


def _names_state(state: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    held = adapter.names_held(run)
    unread = sum(1 for p in run.get("pages", []) if p.get("names_unread"))
    state = {**state, "names_unread": unread} if unread else state
    return {**state, "names_held": held, "second_look": held} if held else state


READING_MARK = "reading.json"
CUT_OFF = "the reading was cut off; press Read again"


_SCAN_KEY = re.compile(r'^\{"k": "[0-9a-f]{64}-p(\d+)"')


def _keys(path: Path) -> list[int]:
    pages: list[int] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                m = _SCAN_KEY.match(line)
                if m and int(m.group(1)) not in pages:
                    pages.append(int(m.group(1)))
    except OSError:
        pass
    return pages


def watch(work: Path) -> dict[str, Any]:
    got: dict[str, Any] = {"step": "typed", "page_now": None, "scan_pages": 0, "model": "off", "reader_done": [],
                           "model_done": []}
    try:
        queue = next((q for q in work.rglob("queue.json") if q.parent.name == "scan-queue"), None)
        side = next((d for d in work.rglob("*.scan-held") if d.is_dir()), None)
        done = any(work.rglob("index.json"))
    except OSError:
        return got
    pages: list[int] = []
    if queue is not None:
        try:
            pages = sorted({int(e["page"]) for e in json.loads(queue.read_text(encoding="utf-8"))})
        except (OSError, ValueError, KeyError, TypeError):
            pages = []
    got["scan_pages"] = len(pages)
    frame = _keys(side / "readings" / "frame.jsonl") if side else []
    model = _keys(side / "readings" / "model.jsonl") if side else []
    started = bool(side and (side / "server.log").is_file())
    got["reader_done"], got["model_done"] = frame, model
    if done:
        got["step"] = "names"
    elif not pages:
        got["step"] = "typed"
    elif started and len(model) < len(frame):
        got["step"] = "model" if model else "model_start"
        got["model"] = "on" if model else "starting"
        got["page_now"] = next((n for n in frame if n not in model), None)
    elif frame and len(frame) >= len(pages) or model:
        got["step"] = "check"
    else:
        got["step"] = "reader"
        got["page_now"] = next((n for n in pages if n not in frame), None)
    return got


def _model_state() -> dict[str, Any]:
    f = adapter.model_file()
    try:
        here = bool(f and f.is_file())
    except OSError:
        here = False
    return {"file": f.stem if f else "", "installed": here, "mode": adapter.scans_mode(), "ocria": _ocria_here()}


def _added(before: dict[str, Any], now: dict[str, Any]) -> list[str]:
    return [w for w, k in (("qwen", "installed"), ("ocria", "ocria")) if now[k] and not before[k]]


def _ocria_here() -> bool:
    return adapter.ocria_ready()


class Runs:

    def __init__(self, vault: Vault, runner: Callable[..., dict[str, Any]],
                 renderer: Callable[[Path, Path], int] = adapter.render_pictures) -> None:
        self.vault, self.runner, self.renderer = vault, runner, renderer
        self._state: dict[str, dict[str, Any]] = {}
        self._work: dict[str, tuple[Path, float]] = {}
        self._line: list[tuple[str, Path | None]] = []
        self._current: str | None = None
        self._lock = threading.Lock()
        try:
            self._learns = "learned_path" in inspect.signature(runner).parameters
        except (TypeError, ValueError):
            self._learns = False

    def _now(self, sha: str, state: dict[str, Any]) -> dict[str, Any]:
        if state.get("state") == "queued":
            with self._lock:
                at = next((i for i, (k, _) in enumerate(self._line) if k == sha), None)
                return {**state, "place": (at or 0) + 1, "of": len(self._line)} if at is not None else state
        if state.get("state") != "running" or sha not in self._work:
            return state
        work, began = self._work[sha]
        return {**state, "live": {**watch(work), "seconds": int(time.monotonic() - began), "mode": adapter.scans_mode()}}

    def feed(self) -> list[dict[str, Any]]:
        with self._lock:
            items = dict(self._state)
        kept = {m["sha256"]: self._kept(m["sha256"]) for m in self.vault.docs() if m["sha256"] not in items}
        items.update({sha: s for sha, s in kept.items() if s["state"] != "waiting"})
        return [{"sha256": sha, "second_look": SECOND_LOOK, **self._now(sha, s)} for sha, s in sorted(items.items())]

    def of(self, sha: str) -> dict[str, Any]:
        with self._lock:
            state = self._state.get(sha)
        if state is None:
            state = self._kept(sha)
        return {"second_look": SECOND_LOOK, **self._now(sha, state)}

    def _kept(self, sha: str) -> dict[str, Any]:
        if self.cut_off(sha):
            return {"state": "error", "why": CUT_OFF}
        try:
            run = self.vault.run(sha)
        except VaultRefused:
            run = None
        if not run or run.get("state") not in ("done", "refused"):
            return {"state": "waiting"}
        pages = len(run.get("pages", []))
        state = {"state": run["state"], "page": pages, "pages": pages, "pages_left": 0, "seconds_per_page": 0.0,
                 "refused": run.get("refused", []), "words": run.get("words", {}), "counts": run.get("counts", {}),
                 "flagged": len(run.get("flagged", []))}
        if run.get("second_look"):
            state["second_look"] = str(run["second_look"])
        return _names_state(state, run)

    def running(self, sha: str | None = None) -> bool:
        with self._lock:
            return any(s.get("state") == "running" for k, s in self._state.items() if sha is None or k == sha)

    def forget(self, sha: str) -> None:
        with self._lock:
            self._line = [(k, r) for k, r in self._line if k != sha]
            self._state.pop(sha, None)

    def _marker(self, sha: str) -> Path:
        return self.vault.doc_dir(sha) / READING_MARK

    def cut_off(self, sha: str) -> bool:
        try:
            return self._marker(sha).is_file()
        except VaultRefused:
            return False

    def _record(self, sha: str, record: str | None) -> Path | None:
        if record is None:
            return None
        if not RECORD.match(record) or not (self.vault.root / "records" / f"{record}.json").is_file():
            with self._lock:
                self._state[sha] = {"state": "error", "why": "no such name list"}
            raise VaultRefused("There is no such name list in the vault.")
        return self.vault.root / "records" / f"{record}.json"

    def start(self, sha: str, record: str | None = None) -> None:
        self.vault.meta(sha)
        record_path = self._record(sha, record)
        with self._lock:
            if self._state.get(sha, {}).get("state") == "running":
                raise VaultRefused("That document is already running.")
            if any(k == sha for k, _ in self._line):
                return
            self._line.append((sha, record_path))
            self._state[sha] = {"state": "queued"}
            self._next()

    def _next(self) -> None:
        while self._current is None and self._line:
            sha, record_path = self._line.pop(0)
            try:
                meta = self.vault.meta(sha)
                if record_path is None:
                    record_path = identity_swap.record_for(self.vault, meta)
                original = self.vault.original(sha)
                pages = adapter._pdf_page_count(original) if meta.get("ext") == ".pdf" else 0
                self.vault.unconfirm(sha, pages_too=True)
                self.vault._write(self._marker(sha), (json.dumps({"began": datetime.now().astimezone().isoformat(
                    timespec="seconds")}) + "\n").encode("utf-8"))
            except Exception:
                if (self.vault.root / "docs" / sha).is_dir():
                    self._state[sha] = {"state": "error", "why": "the reading could not start; press Read again"}
                else:
                    self._state.pop(sha, None)
                continue
            work = self.vault.root / "work" / uuid.uuid4().hex
            self._state[sha] = {"state": "running", "page": 0, "pages": pages, "pages_left": pages, "seconds_per_page": 0.0}
            self._work[sha] = (work, time.monotonic())
            self._current = sha
            threading.Thread(target=self._read, args=(sha, original, record_path, work), daemon=True).start()

    def was_read(self, sha: str) -> bool:
        try:
            return self.vault.run(sha) is not None
        except VaultRefused:
            return True

    def resume(self) -> int:
        joined = 0
        for meta in sorted(self.vault.docs(), key=lambda m: str(m.get("dropped_at", ""))):
            sha = meta["sha256"]
            if self.cut_off(sha) or self.was_read(sha):
                continue
            self.start(sha)
            joined += 1
        return joined

    def _read(self, sha: str, original: Path, record: Path | None, work: Path) -> None:
        began = time.monotonic()
        try:
            mode = adapter.scans_mode()
            model = performance.model_label(mode)
        except Exception:
            mode, model = "", performance.NO_MODEL
        state: dict[str, Any] = {"state": "error", "why": "the run stopped", "second_look": SECOND_LOOK_FAILED}
        try:
            if self._learns:
                result = self.runner(original, record, work, learned_path=self.vault.learned_path(sha))
            else:
                result = self.runner(original, record, work)
            try:
                result["pictures"] = self.renderer(original, self.vault.doc_dir(sha) / "pictures")
            except Exception:
                result["pictures"] = 0
            self.vault.save_run(sha, result)
            pages = len(result["pages"])
            took = time.monotonic() - began
            state = {"state": result["state"], "page": pages, "pages": pages, "pages_left": 0,
                     "seconds_per_page": round(took / pages, 2) if pages else 0.0, "seconds": int(took),
                     "refused": result.get("refused", []), "words": result.get("words", {}),
                     "counts": result.get("counts", {}),
                     "flagged": len(result.get("flagged", [])),
                     "second_look": str(result.get("second_look") or SECOND_LOOK_UNSAID)}
            state = _names_state(state, result)
            self._log(sha, result, took, model, mode)
        except Exception:
            pass
        finally:
            shutil.rmtree(work, ignore_errors=True)
            try:
                self._marker(sha).unlink(missing_ok=True)
            except (OSError, VaultRefused):
                pass
            with self._lock:
                if (self.vault.root / "docs" / sha).is_dir():
                    self._state[sha] = state
                self._work.pop(sha, None)
                self._current = None
                self._next()

    def _log(self, sha: str, result: dict[str, Any], took: float, model: str, mode: str) -> None:
        try:
            if result.get("state") in ("done", "refused"):
                if self.vault.pictures:
                    result = {**result, "pages": [{**p, "masks": [m for m in p.get("masks") or [] if m.get("rule") != plain_marks.NOT_SURE]}
                                                 for p in result.get("pages") or []]}
                kind = str(self.vault.meta(sha).get("kind") or "other")
                performance.append(self.vault.root, performance.line_for(sha, kind, result, took, model, mode))
        except Exception:
            pass


TEAM_NOTES = "DOUBLE_CHECK_TEAM_NOTES"


def team_folder() -> Path:
    given = os.environ.get(TEAM_NOTES, "").strip()
    if not given or not Path(given).parent.is_dir():
        raise VaultRefused("The team's notes folder is not set up on this computer, so nothing was saved.")
    return Path(given)


def _sent_copy(vault: Vault, sha: str, purpose: str) -> dict[str, Any]:
    from doublecheck.app import outbox

    if purpose not in outbox.PURPOSES:
        raise VaultRefused("Say which copy: books, tax prep or cost seg.")
    run = vault.run(sha) or {"pages": []}
    text = vault.sent_text(sha)
    if purpose == "books":
        text = outbox.without_second_readings(text)[0]
    elif purpose == "copy":
        text = plain_marks.clean(text, home_doors.persons(vault))
    pictures = sorted(n for n in {int(p.get("picture", 0)) for p in run["pages"] if p.get("flagged")}
                      if n and (vault.doc_dir(sha) / "masked" / f"{n}.png").is_file())
    return {"purpose": purpose, "text": text, "pictures": pictures}


def _books_rows(vault: Vault, sha: str) -> int:
    from doublecheck.app import adapter

    if vault.run(sha) is None:
        return 0
    return len(adapter.copy_rows(_sent_copy(vault, sha, "books")["text"]))


def _statement(vault: Vault, sha: str) -> dict[str, Any] | None:
    from doublecheck.app import adapter

    run = vault.run(sha)
    if not run or run.get("state") != "done":
        return None
    meta = vault.meta(sha)
    return adapter.statement_for(_sent_copy(vault, sha, "books")["text"], str(meta.get("client_code") or ""),
                                 meta.get("statement_edits"), file_name=str(meta.get("name") or ""))


def _set_statement(vault: Vault, sha: str, body: dict[str, Any]) -> dict[str, Any]:
    from doublecheck.app import adapter

    now = _statement(vault, sha)
    if now is None:
        raise VaultRefused("Read the document first, then set its account and period.")
    try:
        edits = adapter.check_statement_edit(body, now)
    except ValueError as why:
        raise VaultRefused(str(why)) from None
    meta = {k: v for k, v in vault.meta(sha).items() if k not in ("confirmed_at", "confirmed_version")}
    meta["statement_edits"] = {**(meta.get("statement_edits") or {}), **edits}
    vault._save_meta(sha, meta)
    return {"statement": _statement(vault, sha), "meta": vault.meta(sha)}


def _client_code(given: object) -> str:
    code = "".join(str(given or "").split()).upper()
    if code and not vault_mod.CLIENT_CODE.match(code):
        raise VaultRefused("A client code is letters and digits only, at most 8, never a name.")
    return code


SEND_FOLDER_FILE = "send-folder.txt"
SEND_LAYOUT_FILE = "send-layout.txt"


USE_FILE = "use.txt"
USES = {"personal": "client-year", "business": "office", "firm": "accounting", "law": "legal", "hr": "people"}


def use_of(root: Path) -> str:
    try:
        got = (root / USE_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        got = ""
    return got if got in USES else ""


def set_use(root: Path, use: object) -> str:
    if use not in USES:
        raise VaultRefused("Choose one of the uses.")
    (root / USE_FILE).write_text(str(use), encoding="utf-8")
    set_send_layout(root, USES[str(use)])
    return str(use)


def send_layout(root: Path) -> str:
    try:
        got = (root / SEND_LAYOUT_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        got = ""
    from doublecheck.app import outbox
    return got if got in outbox.LAYOUTS else "client-year"


def set_send_layout(root: Path, layout: object) -> str:
    from doublecheck.app import outbox
    if layout not in outbox.LAYOUTS:
        raise VaultRefused("Choose one of the folder layouts.")
    (root / SEND_LAYOUT_FILE).write_text(str(layout), encoding="utf-8")
    return str(layout)


def send_folder(root: Path) -> str:
    try:
        chosen = (root / SEND_FOLDER_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        chosen = ""
    return chosen or os.environ.get("DOUBLECHECK_OUTBOX_ROOT", "").strip()


def set_send_folder(root: Path, folder: object) -> str:
    text = str(folder or "").strip().strip('"')
    if not text or len(text) > 400 or "\n" in text:
        raise VaultRefused("Type the folder's full path, as the address bar of File Explorer shows it.")
    want = Path(text)
    if not want.is_absolute():
        raise VaultRefused("Type the folder's whole path, as the address bar of File Explorer shows it, not part of it.")
    try:
        want = want.resolve()
        if want == root or root in want.parents:
            raise VaultRefused("Choose a folder outside Double Check's own folder, so the clean copies stay apart.")
        want.mkdir(parents=True, exist_ok=True)
        probe = want / ".double-check-write-test"
        probe.write_bytes(b"")
        probe.unlink()
    except VaultRefused:
        raise
    except OSError:
        raise VaultRefused("That folder could not be made or written to. Check the path, or choose another.") from None
    (root / SEND_FOLDER_FILE).write_text(str(want), encoding="utf-8")
    return str(want)


class ModelInstall:

    WHICH = ("qwen", "ocria")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: dict[str, Any] = {"running": False, "which": "", "lines": [], "ok": None}

    @staticmethod
    def offered() -> bool:
        import importlib.util
        try:
            return importlib.util.find_spec("doublecheck.setup_models") is not None
        except (ImportError, ValueError):
            return False

    def view(self) -> dict[str, Any]:
        with self.lock:
            return {**self.state, "lines": list(self.state["lines"][-4:]), "offered": self.offered()}

    def fit(self) -> str:
        if not self.offered():
            return ""
        try:
            from doublecheck import setup_models as sm
            return str(sm.recommend(sm.graphics_cards()))
        except Exception:
            return ""

    def start(self, which: object, accepted: object) -> dict[str, Any]:
        import subprocess
        import sys
        if which not in self.WHICH:
            raise VaultRefused("Choose a model to install.")
        if accepted is not True:
            raise VaultRefused("Nothing was downloaded: the model's license has to be accepted first.")
        if not self.offered():
            raise VaultRefused("This copy of Double Check installs models from its start window, not from here.")
        with self.lock:
            if self.state["running"]:
                raise VaultRefused("A model is being installed already. Wait for it to finish.")
            self.state = {"running": True, "which": which, "lines": ["Starting the download..."], "ok": None}
        cmd = [sys.executable, "-m", "doublecheck", "get-model", "--which", str(which), "--accept-licences"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def follow() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                if line.strip():
                    with self.lock:
                        self.state["lines"] = (self.state["lines"] + [line.strip()])[-20:]
            code = proc.wait()
            with self.lock:
                self.state["running"] = False
                self.state["ok"] = code == 0

        threading.Thread(target=follow, daemon=True).start()
        return self.view()


def _send(root: Path, sha: str, client: str, purpose: str) -> dict[str, Any]:
    try:
        from doublecheck.app import outbox
    except ImportError:
        raise VaultRefused("Sending is not set up in this copy of Double Check yet, so nothing was sent.") from None
    try:
        got = outbox.send(root, sha, client, purpose, outbox_root=send_folder(root) or None,
                          layout=send_layout(root))
    except ValueError as why:
        raise VaultRefused(str(why)) from None
    return {"folder": str(got["folder"]), "files": int(got["files"])}


class _Handler(BaseHTTPRequestHandler):
    server: "ReviewServer"
    protocol_version = "HTTP/1.1"

    def log_message(self, *_a: object) -> None:
        return

    def _send(self, status: int, body: bytes, ctype: str, save_as: str = "") -> None:
        self.send_response(status)
        if save_as:
            self.send_header("Content-Disposition", f'attachment; filename="{save_as}"')
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, body: Any) -> None:
        self._send(status, json.dumps(body).encode("utf-8"), "application/json")

    def _refuse(self, status: int, sentence: str) -> None:
        self._json(status, {"error": plain_marks.speech(sentence) if self.server.site.get("edition") == "standalone" else sentence})

    def _allowed(self, token_needed: bool = True) -> bool:
        port = self.server.server_address[1]
        if self.headers.get("Host", "") not in (f"{HOST}:{port}", f"localhost:{port}"):
            self._refuse(403, "This server answers only at its own address.")
            return False
        if not token_needed:
            return True
        if ready.opens(self.server, urlsplit(self.path).path, self.headers.get(ready.KEY_HEADER, "")):
            return True
        given = parse_qs(urlsplit(self.path).query).get("t", [""])[0] or self.headers.get("X-Review-Token", "")
        if not secrets.compare_digest(given.encode("utf-8"), self.server.token.encode("utf-8")):
            self._refuse(403, "This address needs the start token.")
            return False
        return True

    def _body(self, limit: int) -> bytes | None:
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._refuse(411, "The request needs its length.")
            return None
        if not 0 <= n <= limit:
            self._refuse(413, "That is too large.")
            return None
        return self.rfile.read(n)

    def _json_body(self) -> dict[str, Any] | None:
        raw = self._body(JSON_LIMIT)
        if raw is None:
            return None
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._refuse(400, "The request is not a JSON object.")
            return None
        return body

    def _page(self, rel: str) -> str:
        return "home.html" if rel == "drop.html" and self.server.site.get("edition") == "standalone" else rel

    def _asset(self, rel: str) -> None:
        rel = self._page(rel)
        file = (PAGE / rel).resolve()
        if file.suffix not in TYPES or not file.is_file() or PAGE.resolve() not in file.parents:
            return self._refuse(404, "There is no such file.")
        self._send(200, file.read_bytes(), TYPES[file.suffix])

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        asset = ASSET.match(path)
        if not self._allowed(token_needed=not asset):
            return
        srv = self.server
        try:
            if asset:
                self._asset(asset.group(1))
            elif path == "/":
                page = PAGE / ("home.html" if srv.site.get("edition") == "standalone" else "index.html")
                self._send(200, page.read_bytes() if page.is_file() else FALLBACK, TYPES[".html"])
            elif path == "/api/site":
                model = _model_state()
                self._json(200, {"title": srv.site["title"], "reviewer": srv.site["reviewer"],
                                 "kinds": srv.site["kinds"],
                                 "doc_kinds": [{"kind": k, "label": v} for k, v in vault_mod.DOC_KINDS.items()],
                                 "model": {**model, "added": _added(srv.model_at_start, model)}, "send_folder": send_folder(srv.vault.root),
                                 "send_layout": send_layout(srv.vault.root), "use": use_of(srv.vault.root),
                                 "edition": "standalone" if srv.site.get("edition") == "standalone" or ModelInstall.offered() else "firm"})
            elif path == "/api/docs":
                self._json(200, {"documents": [{**m, "run": srv.runs.of(m["sha256"])} for m in srv.vault.docs()]})
            elif path == "/api/score":
                self._json(200, srv.vault.score_view())
            elif path == "/api/models/install":
                self._json(200, {**srv.installs.view(), "fit": srv.installs.fit() if "fit=1" in self.path else ""})
            elif path == "/api/performance":
                self._json(200, performance.summary(srv.vault))
            elif path == "/api/progress":
                self._json(200, {"documents": srv.runs.feed(), "inbox_waiting": srv.vault.inbox_waiting()})
            elif path == "/api/findings":
                self._json(200, {"documents": srv.vault.findings_all(), "kinds": vault_mod.NOTE_KINDS})
            elif path == "/api/library":
                self._json(200, {"kinds": srv.vault.library()})
            elif path in home_doors.GET:
                self._json(200, home_doors.GET[path](srv))
            elif path == "/api/connect":
                self._json(200, ready.connect(srv))
            elif path == ready.DOOR:
                self._json(200, ready.listed(srv))
            elif path.startswith(f"{ready.DOOR}/"):
                data = ready.one(srv, path.removeprefix(f"{ready.DOOR}/"))
                self._send(200, data, "application/octet-stream") if data is not None else self._refuse(404, "There is no such file.")
            elif path == "/api/safe.zip":
                self._send(200, home_doors.safe_zip(srv), "application/zip", "clean-copies.zip")
            elif path in seam_doors.GET:
                self._json(200, seam_doors.GET[path](srv))
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/findings", path):
                srv.vault.meta(m.group(1))
                self._json(200, {"items": srv.vault.findings(m.group(1)), "kinds": vault_mod.NOTE_KINDS})
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})", path):
                sha = m.group(1)
                history, run, alone = srv.vault.history(sha), srv.vault.run(sha), srv.site.get("edition") == "standalone"
                self._json(200, {"meta": srv.vault.meta(sha), "run": home_doors.ask_names(srv.vault, plain_marks.spoken(run)) if alone else run, "state": srv.runs.of(sha),
                                 "edits": srv.vault.effective(history), "records": len(history),
                                 "need_text": srv.vault.pages_needing_text(sha) if srv.vault.run(sha) else [],
                                 "hand_words": srv.vault.hand_words(sha), "books_rows": _books_rows(srv.vault, sha),
                                 "statement": _statement(srv.vault, sha),
                                 "said": plain_marks.table((x for p in (run or {}).get("pages", []) for x in p.get("lines", [])), home_doors.persons(srv.vault)) if alone else None,
                                 "name_left": identity_swap.words_left(srv.vault, sha, adapter.load_identity)})
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/pictures/([1-9][0-9]{0,3})", path):
                picture = srv.vault.picture(m.group(1), int(m.group(2)))
                if picture is None:
                    return self._refuse(404, "There is no such picture.")
                self._send(200, picture.read_bytes(), "image/png")
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/map", path):
                got = review_map.doc_map(srv.vault, m.group(1))
                self._json(200, got) if got else self._refuse(404, "This document has no finished read.")
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/edits", path):
                self._json(200, {"history": srv.vault.history(m.group(1))})
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/corrected", path):
                srv.vault.meta(m.group(1))
                self._send(200, srv.vault.sent_text(m.group(1)).encode("utf-8"), "text/plain; charset=utf-8")
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/sent-copy", path):
                self._json(200, _sent_copy(srv.vault, m.group(1), parse_qs(urlsplit(self.path).query).get("purpose", ["books"])[0]))
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/masked/([1-9][0-9]{0,3})", path):
                png = srv.vault.doc_dir(m.group(1)) / "masked" / f"{int(m.group(2))}.png"
                if not png.is_file() or png.is_symlink():
                    return self._refuse(404, "There is no such picture.")
                self._send(200, png.read_bytes(), "image/png")
            else:
                self._refuse(404, "There is no such door.")
        except VaultRefused as why:
            self._refuse(400, str(why))

    def do_POST(self) -> None:
        if not self._allowed():
            return
        path = urlsplit(self.path).path
        srv = self.server
        try:
            if path == "/api/drop":
                raw = self._body(MAX_BYTES)
                if raw is not None:
                    name = re.sub(r"[\x00-\x1f\x7f]", "", unquote(self.headers.get("X-File-Name", ""), errors="replace"))
                    client = _client_code(self.headers.get("X-Client-Code"))
                    meta = srv.vault.drop(name, raw)
                    if client and not meta.get("client_code"):
                        meta = srv.vault.set_record(meta["sha256"], {"client": client})
                    srv.join(meta["sha256"])
                    self._json(200, meta)
            elif path == "/api/inbox":
                body = self._json_body()
                if body is not None:
                    client = _client_code(body.get("client"))
                    taken = srv.vault.take_inbox()
                    if client:
                        taken = [srv.vault.set_record(meta["sha256"], {"client": client}) for meta in taken]
                    for meta in taken:
                        srv.join(meta["sha256"])
                    self._json(200, {"taken": len(taken), "files": taken})
            elif path == "/api/models/install":
                body = self._json_body()
                if body is not None:
                    self._json(200, srv.installs.start(body.get("which"), body.get("accept")))
            elif path == "/api/use":
                body = self._json_body()
                if body is not None:
                    self._json(200, {"use": set_use(srv.vault.root, body.get("use")), "send_layout": send_layout(srv.vault.root)})
            elif path == "/api/send-folder":
                body = self._json_body()
                if body is not None:
                    if body.get("layout") is not None:
                        set_send_layout(srv.vault.root, body.get("layout"))
                    folder = set_send_folder(srv.vault.root, body["folder"]) if body.get("folder") else send_folder(srv.vault.root)
                    self._json(200, {"send_folder": folder, "send_layout": send_layout(srv.vault.root)})
            elif path == "/api/export":
                if self._json_body() is not None:
                    _, body = srv.vault.export_shapes()
                    self._json(200, body)
            elif path == "/api/delete-all":
                body = self._json_body()
                if body is None:
                    return
                if body.get("confirm") != "DELETE ALL":
                    return self._refuse(400, "Type DELETE ALL to delete every file.")
                if srv.runs.running():
                    return self._refuse(409, "A file is being read now. Delete them when the reading ends.")
                for meta in srv.vault.docs():
                    srv.runs.forget(meta["sha256"])
                self._json(200, {"deleted": srv.vault.delete_all()})
            elif path == "/api/findings/save":
                if self._json_body() is not None:
                    self._json(200, self._save_team())
            elif path in home_doors.POST:
                body = self._json_body()
                if body is not None:
                    self._json(200, home_doors.POST[path](srv, body))
            elif path in seam_doors.POST:
                body = self._json_body()
                if body is not None:
                    self._json(200, seam_doors.POST[path](srv, body))
            elif path == "/api/library/remove":
                body = self._json_body()
                if body is not None:
                    self._json(200, srv.vault.unlearn(str(body.get("kind", "")), str(body.get("list", "")), body.get("index")))
            elif m := re.fullmatch(r"/api/docs/([0-9a-f]{64})/(run|edits|delete|findings|record|confirm|send|page-text|statement)", path):
                body = self._json_body()
                if body is None:
                    return
                sha, door = m.group(1), m.group(2)
                srv.vault.meta(sha)
                if door == "run":
                    srv.runs.start(sha, body.get("record"))
                    self._json(202, srv.runs.of(sha))
                elif door == "delete":
                    if srv.runs.running(sha):
                        return self._refuse(409, "That file is being read now. Delete it when the reading ends.")
                    srv.runs.forget(sha)
                    srv.vault.delete(sha)
                    self._json(200, {"deleted": 1})
                elif door == "findings":
                    self._json(200, {"items": srv.vault.finding(sha, body, srv.site["reviewer"])})
                elif door == "record":
                    if "client" in body and srv.runs.running(sha):
                        return self._refuse(409, "That file is being read now. Set its client code when the reading ends.")
                    before = srv.vault.meta(sha).get("client_code")
                    meta = srv.vault.set_record(sha, body)
                    path = identity_swap.record_for(srv.vault, meta)
                    again = meta.get("client_code") != before and path is not None and path.is_file()
                    if again:
                        srv.runs.start(sha)
                    self._json(200, {"meta": meta, "reading_again": again})
                elif door == "statement":
                    self._json(200, _set_statement(srv.vault, sha, body))
                elif door == "page-text":
                    meta = srv.vault.set_page_text(sha, body.get("page"), body.get("checked"), body.get("left_out"))
                    self._json(200, {"meta": meta, "need_text": srv.vault.pages_needing_text(sha),
                                     "books_rows": _books_rows(srv.vault, sha),
                                     "name_left": identity_swap.words_left(srv.vault, sha, adapter.load_identity)})
                elif door == "confirm":
                    if srv.runs.running(sha):
                        return self._refuse(409, "That file is being read now. Confirm it when the reading ends.")
                    if held := adapter.names_held(srv.vault.run(sha)):
                        return self._refuse(409, held)
                    self._json(200, {"meta": srv.vault.confirm(sha)})
                elif door == "send":
                    meta = srv.vault.meta(sha)
                    if held := adapter.names_held(srv.vault.run(sha)):
                        return self._refuse(409, held)
                    if not meta.get("confirmed_at"):
                        return self._refuse(400, "Confirm the redactions first.")
                    purpose = body.get("purpose")
                    if not meta.get("client_code") and purpose != "copy":
                        return self._refuse(400, "Set the client code first.")
                    from doublecheck.app import outbox

                    if purpose not in outbox.PURPOSES:
                        return self._refuse(400, "Say where it goes: books, tax prep or cost seg.")
                    sent = _send(srv.vault.root, sha, meta.get("client_code") or "", purpose)
                    self._json(200, {**sent, "meta": srv.vault.mark_sent(sha, purpose)})
                else:
                    record = srv.vault.edit(sha, body, srv.site["reviewer"], srv.site["kinds"])
                    taught = srv.vault.teach(sha, record) if body.get("teach") is True else "off"
                    self._json(200, {"record": record, "edits": srv.vault.effective(srv.vault.history(sha)),
                                     "taught": taught, "taught_words": vault_mod.TAUGHT_WORDS.get(taught, ""),
                                     "need_text": srv.vault.pages_needing_text(sha), "meta": srv.vault.meta(sha),
                                     "hand_words": srv.vault.hand_words(sha), "books_rows": _books_rows(srv.vault, sha),
                                     "name_left": identity_swap.words_left(srv.vault, sha, adapter.load_identity)})
            else:
                self._refuse(404, "There is no such door.")
        except VaultRefused as why:
            self._refuse(400, str(why))
        except Exception:
            self._refuse(500, "That did not work, and nothing was changed.")


    def _save_team(self) -> dict[str, Any]:
        srv = self.server
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
        try:
            rows, taken = [], []
            for doc in srv.vault.findings_all():
                todo = [i for i in doc["items"] if i["status"] == "open" and not i.get("saved_at")]
                known = srv.vault.known_texts(doc["sha256"]) if todo else []

                def reader(text: str, known: list[str] = known) -> str:
                    return adapter.mask_note(text, known=known)

                for i in todo:
                    rows.append({"date": str(i["at"])[:10], "page": i.get("picture") or i.get("page"),
                                 "document_kind": doc["doc_kind_label"] if (doc["doc_kind_label"] or "not given") in export.PICKED_KINDS
                                 and doc["doc_kind"] in vault_mod.DOC_KINDS else export.mask_words(doc["doc_kind_label"] or "not given", reader),
                                 "finding_kind": export.TEAM_KINDS[i["kind"]],
                                 "drop_counts": export.counts_line(doc["counts"], doc["flagged"]),
                                 "box": i.get("box"), "note": export.mask_words(i.get("note", ""), reader)})
                taken.append((doc["sha256"], [i["id"] for i in todo]))
        except Exception:
            raise VaultRefused("Double Check could not mask the notes, so nothing was saved for the team.") from None
        if not rows:
            return {"saved": 0, "file": ""}
        target = export.write_team(team_folder(), export.team_findings(rows), stamp)
        for sha, ids in taken:
            if ids:
                srv.vault.mark_saved(sha, ids, stamp)
        return {"saved": len(rows), "file": target.name}


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 64

    def __init__(self, port: int, site: dict[str, Any], vault: Vault, runner: Callable[..., dict[str, Any]],
                 token: str, renderer: Callable[[Path, Path], int] = adapter.render_pictures, line: bool = True,
                 handler: type[_Handler] = _Handler) -> None:
        super().__init__((HOST, port), handler)
        self.site, self.vault, self.token = site, vault, token
        self.runs = Runs(vault, runner, renderer)
        self.installs = ModelInstall()
        self.model_at_start = _model_state()
        self.line = line
        if line:
            self.runs.resume()

    def join(self, sha: str) -> None:
        if self.line and not self.runs.was_read(sha) and not self.runs.cut_off(sha):
            try:
                self.runs.start(sha)
            except VaultRefused:
                pass


def make_server(site: dict[str, Any], port: int = 0, runner: Callable[..., dict[str, Any]] | None = None,
                token: str | None = None, renderer: Callable[[Path, Path], int] | None = None,
                line: bool = True, handler: type[_Handler] = _Handler) -> ReviewServer:
    adapter.lock_network()
    vault = Vault(site["vault"])
    vault.pictures = site.get("edition") == "standalone"
    return ReviewServer(port, site, vault, runner or adapter.run_document_apart, token or secrets.token_urlsafe(24),
                        renderer or adapter.render_pictures, line, handler)


def address(server: ReviewServer) -> str:
    return f"http://{HOST}:{server.server_address[1]}/?t={server.token}"


def printed_line(server: ReviewServer) -> str:
    docs = server.vault.docs()
    return (f"Double Check review: listening on {HOST} only. Documents {len(docs)}, held back "
            f"{sum(1 for d in docs if d['held_back'])}.")
