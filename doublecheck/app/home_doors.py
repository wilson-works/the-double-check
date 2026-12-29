from __future__ import annotations

import io
import json
import os
import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from doublecheck.app import adapter, identity_swap, plain_marks
from doublecheck.app.vault_words import CLIENT_CODE, VaultRefused

PRACTICE = Path(__file__).parent / "practice"
_LONGEST = 200


def _line(body: dict[str, Any], key: str) -> str:
    return " ".join(str(body.get(key) or "").split())[:_LONGEST]


def _records(vault: Any) -> Path:
    return vault._sub("records")


def clients(srv: Any) -> dict[str, Any]:
    found = []
    folder = _records(srv.vault)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if CLIENT_CODE.match(path.stem) and isinstance(record, dict) and record.get("code") == path.stem:
            found.append({"code": path.stem, "name": str(record.get("legal_name") or path.stem), "folder": plain_marks.whose(path.stem)})
    return {"clients": found}


PERSONS_FILE = "persons.txt"


def persons(vault: Any) -> frozenset[str]:
    try:
        return frozenset((vault.root / PERSONS_FILE).read_text(encoding="utf-8").split())
    except OSError:
        return frozenset()


def ask_names(vault: Any, run: dict[str, Any] | None) -> dict[str, Any] | None:
    if not run or not any(h.get("reason") == adapter.MAY_BE_A_NAME for p in run.get("pages", []) for h in p.get("held") or []):
        return run
    from doublecheck.reader.privacy import first_names
    from doublecheck.reader.privacy.people import People, for_identity

    state = identity_swap._state(run)
    try:
        record = identity_swap.record_for(vault, {"client_code": state.get("code")}) if state.get("state") == identity_swap.USED else None
        people = for_identity(adapter.load_identity(record)) if record else People()
    except ValueError:
        return run

    def words(page: dict[str, Any], h: dict[str, Any]) -> dict[str, Any]:
        if h.get("reason") != adapter.MAY_BE_A_NAME:
            return h
        spots = first_names.maybe(identity_swap.view(page["lines"][h["line"]]), people, identity_swap.SEAM)
        return {**h, "words": [{"start": a, "end": b} for a, b, _ in spots]}

    return {**run, "pages": [{**p, "held": [words(p, h) for h in p.get("held") or []]} for p in run["pages"]]}


def _free_code(vault: Any) -> str:
    folder = _records(vault)
    used = {p.stem.upper() for p in folder.glob("*.json")} if folder.is_dir() else set()
    used |= {str(m.get("client_code") or "").upper() for m in vault.docs()}
    return next(c for n in range(1, 100_000) if (c := f"C{n:02d}") not in used)


def _people(text: str) -> tuple[list[dict[str, str]], list[str]]:
    whole, alone = [], []
    for name in re.split(r"\s*(?:[,;&\n]|\band\b)\s*", text):
        words = name.split()
        if len(words) == 1:
            alone.append(words[0])
        elif words:
            whole.append({"first": words[0], "middle": " ".join(words[1:-1]), "last": words[-1]})
    return whole, alone


def add_client(srv: Any, body: dict[str, Any]) -> dict[str, Any]:
    name = _line(body, "name")
    if not re.search(r"[A-Za-z]", name):
        raise VaultRefused("Type the name of the business or the person first.")
    for known in clients(srv)["clients"]:
        if known["name"].casefold() == name.casefold():
            return known
    people, alone = _people(str(body.get("people") or "")[:2000])
    code = _free_code(srv.vault)
    record = {"code": code, "legal_name": name, "people": people, "hidden_people": alone,
              **{k: _line(body, k) for k in ("street", "city", "state", "zip")},
              "phones": [p] if (p := _line(body, "phone")) else [], "emails": [e] if (e := _line(body, "email")) else []}
    folder = _records(srv.vault)
    folder.mkdir(exist_ok=True)
    path, trial = folder / f"{code}.json", folder / f"{code}.json.new"
    trial.write_text(json.dumps(record, indent=1), encoding="utf-8")
    try:
        adapter.load_identity(trial)
    except ValueError:
        trial.unlink()
        raise VaultRefused("Double Check can't use that name. Type it the way it stands on the papers.") from None
    if body.get("is") == "person":
        (srv.vault.root / PERSONS_FILE).write_text("\n".join(sorted({*persons(srv.vault), code})) + "\n", encoding="utf-8")
    os.replace(trial, path)
    return {"code": code, "name": name}


def _saved(vault: Any) -> list[dict[str, Any]]:
    return [m for m in vault.docs() if m.get("confirmed_at") and m.get("sent")]


def safe(srv: Any) -> dict[str, Any]:
    from doublecheck.app.server import send_folder

    return {"ready": len(_saved(srv.vault)), "folder": send_folder(srv.vault.root)}


def open_safe(srv: Any, _body: dict[str, Any]) -> dict[str, Any]:
    from doublecheck.app.server import send_folder

    folder = send_folder(srv.vault.root)
    if not folder or not Path(folder).is_dir():
        raise VaultRefused("There is no folder yet. It is made with your first clean copy.")
    os.startfile(folder)
    return {"opened": True}


def safe_zip(srv: Any) -> bytes:
    from doublecheck.app.server import _sent_copy, _statement

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, meta in enumerate(_saved(srv.vault), start=1):
            sha = meta["sha256"]
            copy, facts = _sent_copy(srv.vault, sha, "copy"), _statement(srv.vault, sha) or {}
            title = plain_marks.title(facts, adapter.label_period(copy["text"], facts) if facts else None, str(meta.get("doc_kind") or ""))
            name = "/".join(x for x in (plain_marks.whose(str(meta.get("client_code") or "")), f"{title} {n:02d}") if x)
            z.writestr(f"{name}.txt", copy["text"])
            for page in copy["pictures"]:
                z.write(srv.vault.doc_dir(sha) / "masked" / f"{page}.png", f"{name} page {page}.png")
    return out.getvalue()


def practice(srv: Any, _body: dict[str, Any]) -> dict[str, Any]:
    from doublecheck.app.server import use_of

    folder = PRACTICE / "person" if use_of(srv.vault.root) in ("personal", "law", "hr") else PRACTICE
    files = []
    for path in sorted(p for p in folder.iterdir() if p.is_file() and p.suffix != ".json"):
        meta = srv.vault.drop(path.name, path.read_bytes())
        srv.join(meta["sha256"])
        files.append(meta)
    return {"files": files, "whose": json.loads((folder / "whose.json").read_text(encoding="utf-8"))}


GET: dict[str, Callable[[Any], Any]] = {"/api/clients": clients, "/api/safe": safe}
POST: dict[str, Callable[[Any, dict[str, Any]], Any]] = {"/api/clients": add_client, "/api/safe/open": open_safe,
                                                         "/api/practice": practice}
