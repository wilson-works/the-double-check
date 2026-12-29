from __future__ import annotations

import os
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final

from doublecheck.reader.scan import home

NAME: Final = "model-turn.lock"
POLL_S: Final = 1.0
EMPTY_STALE_S: Final = 30.0
BUSY: Final = "another Double Check model was still running when the wait for memory ran out"


def lock_path() -> Path:
    return home.home() / NAME


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = k32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii", errors="replace").strip()
    except FileNotFoundError:
        return None
    except OSError:
        return ""


class Turn:

    def __init__(self, path: Path | None, mark: str = "") -> None:
        self.path, self.mark = path, mark

    def release(self) -> None:
        path, self.path = self.path, None
        if path is not None and _read(path) == self.mark:
            try:
                path.unlink()
            except OSError:
                pass

    def __enter__(self) -> Turn:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def _stale(path: Path, said: str) -> bool:
    pid = said.split(" ", 1)[0]
    if not pid.isdigit():
        try:
            return time.time() - path.stat().st_mtime > EMPTY_STALE_S
        except OSError:
            return False
    return int(pid) != os.getpid() and not pid_alive(int(pid))


def _take_over(path: Path, said: str) -> None:
    aside = path.with_name(f"{NAME}.{os.getpid()}.{secrets.token_hex(4)}.stale")
    try:
        os.rename(path, aside)
    except OSError:
        return
    if _read(aside) != said:
        try:
            os.link(aside, path)
        except OSError:
            pass
    try:
        aside.unlink()
    except OSError:
        pass


def try_take(path: Path | None = None) -> Turn | None:
    path = lock_path() if path is None else Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return Turn(None)
    mark = f"{os.getpid()} {secrets.token_hex(8)}"
    for _ in range(3):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            said = _read(path)
            if said is None:
                continue
            if not _stale(path, said):
                return None
            _take_over(path, said)
            continue
        except OSError:
            return Turn(None)
        try:
            os.write(fd, mark.encode("ascii"))
        finally:
            os.close(fd)
        return Turn(path, mark)
    return None


def take(limit_s: float, *, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
         path: Path | None = None) -> Turn | None:
    began = clock()
    while True:
        got = try_take(path)
        if got is not None:
            return got
        left = float(limit_s) - (clock() - began)
        if left <= 0:
            return None
        sleep(max(0.0, min(POLL_S, left)))


__all__ = ["BUSY", "NAME", "Turn", "lock_path", "pid_alive", "take", "try_take"]
