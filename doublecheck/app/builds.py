from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from doublecheck.app.vault import Vault
from doublecheck.app.vault_words import KIND_SLUG, LEARN_LISTS, VaultRefused

FOLDER = "builds"
CURRENT = "current.json"
PUBLISHED_LOG = "published.jsonl"
BUILD_FILE = "build.json"
BUILD_ID = re.compile(r"^dc-\d{8}-\d{1,4}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_CODE_VERSION = re.compile(r"^[0-9a-f]{7,12}$")
_BY_MAX = 80


class BuildRefused(VaultRefused):
    ...


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_once(path: Path, data: bytes, mode: int = stat.S_IREAD) -> None:
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(path, mode)


def _replace(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def code_version(code_dir: str | Path | None = None) -> str | None:
    root = Path(code_dir) if code_dir else Path(__file__).resolve().parents[2]
    try:
        got = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                             timeout=30, stdin=subprocess.DEVNULL, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return got if _CODE_VERSION.match(got) else None


def model_info() -> dict[str, Any]:
    from doublecheck.app import adapter

    name, files = adapter.model_pins()
    return {"name": name, "digest": files.get(name or ""), "files": dict(sorted(files.items()))}


@dataclass(frozen=True)
class Build:
    id: str
    path: Path
    meta: dict[str, Any]

    def learned_for(self, kind: str | None) -> Path | None:
        if not kind or not KIND_SLUG.match(kind) or kind not in self.meta["taught"]:
            return None
        return self.path / "learned" / f"{kind}.json"

    def ref(self, code: str | None) -> str:
        return f"{self.id}@{code}" if code else self.id


def _verified(folder: Path, build_id: str) -> Build:
    if not BUILD_ID.match(build_id):
        raise BuildRefused("That is not a build id.")
    if not folder.is_dir() or folder.is_symlink():
        raise BuildRefused(f"Build {build_id} is not there.")
    try:
        meta = json.loads((folder / BUILD_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BuildRefused(f"Build {build_id} was never finished, so it is not read.") from None
    taught = meta.get("taught") if isinstance(meta, dict) else None
    if not isinstance(meta, dict) or meta.get("id") != build_id or not isinstance(taught, dict):
        raise BuildRefused(f"Build {build_id} cannot be read.")
    for kind, want in taught.items():
        path = folder / "learned" / f"{kind}.json"
        if not KIND_SLUG.match(str(kind)) or not _SHA.match(str(want)) or path.is_symlink() or not path.is_file():
            raise BuildRefused(f"Build {build_id} is missing a taught list, so it is not read.")
        if _sha(path.read_bytes()) != want:
            raise BuildRefused(f"A taught list in build {build_id} is not what was published, so it is not read.")
    return Build(build_id, folder, meta)


def current_id(builds_root: str | Path) -> str | None:
    path = Path(builds_root) / CURRENT
    if not path.is_file():
        return None
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        build_id = got["id"]
    except (OSError, ValueError, KeyError, TypeError):
        raise BuildRefused("The published-build file cannot be read.") from None
    if not isinstance(build_id, str) or not BUILD_ID.match(build_id):
        raise BuildRefused("The published-build file names no build.")
    return build_id


def _log_ids(root: Path) -> set[str]:
    try:
        rows = [json.loads(line) for line in (root / PUBLISHED_LOG).read_text(encoding="utf-8").splitlines() if line.strip()]
    except FileNotFoundError:
        return set()
    except (OSError, ValueError):
        raise BuildRefused("The list of published builds cannot be read.") from None
    return {r["id"] for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)}


def _note_published(root: Path, build_id: str, how: str) -> None:
    line = json.dumps({"id": build_id, "at": datetime.now().astimezone().isoformat(timespec="seconds"), "how": how})
    with (root / PUBLISHED_LOG).open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())


def was_published(root: str | Path, build_id: str) -> bool:
    root = Path(root)
    return build_id in _log_ids(root) or current_id(root) == build_id


def open_build(folder: str | Path) -> Build:
    folder = Path(folder)
    build = _verified(folder, folder.name)
    if not was_published(folder.parent, build.id):
        raise BuildRefused(f"Build {build.id} was never published, so it is not read.")
    return build


def published(builds_root: str | Path) -> Build | None:
    root = Path(builds_root)
    build_id = current_id(root)
    return None if build_id is None else open_build(root / build_id)


def listing(vault: Vault) -> dict[str, Any]:
    root = vault._sub(FOLDER)
    try:
        now = current_id(root)
    except BuildRefused:
        now = None
    rows = []
    for d in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
        if not BUILD_ID.match(d.name):
            continue
        try:
            b = _verified(d, d.name)
        except BuildRefused:
            continue
        rows.append({"id": b.id, "made_at": b.meta.get("made_at"), "made_by": b.meta.get("made_by"),
                     "counts": b.meta.get("counts", {}), "code_version": b.meta.get("code_version"), "current": b.id == now})
    return {"current": now, "builds": rows}


def _next_id(root: Path, day: str) -> str:
    taken = [int(m.group(1)) for d in (root.iterdir() if root.is_dir() else [])
             if (m := re.fullmatch(rf"dc-{day}-(\d{{1,4}})", d.name))]
    return f"dc-{day}-{max(taken, default=0) + 1}"


def publish(vault: Vault, made_by: str, *, today: str | None = None, model: dict[str, Any] | None = None,
            code_dir: str | Path | None = None) -> dict[str, Any]:
    who = " ".join(str(made_by or "").split())[:_BY_MAX]
    if not who:
        raise BuildRefused("Say who is publishing.")
    day = today or datetime.now().astimezone().strftime("%Y%m%d")
    if not re.fullmatch(r"\d{8}", day):
        raise BuildRefused("The date must be written YYYYMMDD.")
    taught: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {}
    held: dict[str, bytes] = {}
    folder = vault._sub("learned")
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if not KIND_SLUG.match(path.stem) or path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        try:
            body = json.loads(data.decode("utf-8"))
            if not (isinstance(body, dict) and isinstance(body.get("kind"), str)):
                raise ValueError
        except ValueError:
            raise BuildRefused(f"What was taught for {path.stem} cannot be read, so nothing was published.") from None
        held[path.stem] = data
        taught[path.stem] = _sha(data)
        counts[path.stem] = {k: len(body[k]) if isinstance(body.get(k), list) else 0 for k in LEARN_LISTS}
    root = vault._sub(FOLDER)
    root.mkdir(exist_ok=True)
    build_id = _next_id(root, day)
    work = root / f".making-{build_id}"
    final = root / build_id
    if work.exists() or final.exists():
        raise BuildRefused("A build with that id is already there, so nothing was published.")
    work.mkdir()
    (work / "learned").mkdir()
    try:
        for kind, data in held.items():
            _write_once(work / "learned" / f"{kind}.json", data)
        meta = {"id": build_id, "made_at": datetime.now().astimezone().isoformat(timespec="seconds"), "made_by": who,
                "model": model if model is not None else model_info(), "taught": taught, "counts": counts,
                "code_version": code_version(code_dir)}
        _write_once(work / BUILD_FILE, (json.dumps(meta, indent=1, sort_keys=True) + "\n").encode("utf-8"))
        os.rename(work, final)
    except BaseException:
        for p in sorted(work.rglob("*"), reverse=True):
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            p.rmdir() if p.is_dir() else p.unlink()
        if work.exists():
            work.rmdir()
        raise
    _note_published(root, build_id, "publish")
    _replace(root / CURRENT, (json.dumps({"id": build_id}) + "\n").encode("utf-8"))
    return meta


def use_again(vault: Vault, build_id: str) -> dict[str, Any]:
    root = vault._sub(FOLDER)
    build = open_build(root / str(build_id))
    _note_published(root, build.id, "use")
    _replace(root / CURRENT, (json.dumps({"id": build.id}) + "\n").encode("utf-8"))
    return build.meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m doublecheck.app.builds")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("publish", "use", "list"):
        p = sub.add_parser(name)
        p.add_argument("--vault", required=True, help="the vault folder (an existing one)")
        if name == "publish":
            p.add_argument("--by", default=os.environ.get("USERNAME", "") or os.environ.get("USER", ""),
                           help="who is publishing")
        if name == "use":
            p.add_argument("id")
    args = parser.parse_args(argv)
    try:
        vault = Vault(args.vault)
        if args.cmd == "publish":
            got = publish(vault, args.by)
            print(f"Published {got['id']} ({len(got['taught'])} taught list(s)). It is now the build Double Check reads with.")
        elif args.cmd == "use":
            got = use_again(vault, args.id)
            print(f"{got['id']} is now the build Double Check reads with.")
        else:
            got = listing(vault)
            print(f"published: {got['current'] or 'none'}; builds: " + ", ".join(b["id"] for b in got["builds"]))
    except VaultRefused as why:
        print(f"Double Check builds: {why}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
