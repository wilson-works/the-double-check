from __future__ import annotations

import contextlib
import socket
from collections.abc import Iterator
from pathlib import Path

import _socket


class NetworkBlocked(OSError):
    ...


@contextlib.contextmanager
def blocked() -> Iterator[list[str]]:
    tried: list[str] = []

    def refuse(what: str):
        def _raise(*_a: object, **_k: object) -> object:
            tried.append(what)
            raise NetworkBlocked(f"network blocked: {what}")

        return _raise

    saved = (socket.socket, _socket.socket, socket.create_connection, socket.getaddrinfo, socket.socketpair)
    socket.socket = refuse("socket")
    _socket.socket = refuse("_socket")
    socket.create_connection = refuse("create_connection")
    socket.getaddrinfo = refuse("getaddrinfo")
    socket.socketpair = refuse("socketpair")
    try:
        yield tried
    finally:
        socket.socket, _socket.socket, socket.create_connection, socket.getaddrinfo, socket.socketpair = saved


def block_for_good() -> None:
    def refuse(*_a: object, **_k: object) -> object:
        raise NetworkBlocked("network blocked in the gate's worker")

    socket.socket = refuse
    _socket.socket = refuse
    socket.create_connection = refuse
    socket.getaddrinfo = refuse
    socket.socketpair = refuse


def probe_socket() -> str:
    try:
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM).close()
        return "opened"
    except OSError:
        return "refused"


class StandInReader:

    def __init__(self, text: str) -> None:
        self.lines = [[(w, 0.99) for w in line.split()] for line in text.split("\n")]

    def read(self, image: object) -> object:
        return self.lines


def run_trial(pack: Path, out_root: Path, *, in_process: bool, converter_worker: bool = False) -> dict[str, int]:
    from doublecheck.mask import gate
    from doublecheck.mask.pdfgen import scan_pdf
    from doublecheck.reader.privacy.gate_hook import from_record

    from doublecheck.reader.convert import convert_all

    import json
    import os

    from doublecheck.reader.convert import NO_SOCKETS_ENV

    if converter_worker:
        os.environ[NO_SOCKETS_ENV] = "1"
        os.environ[gate.NO_SOCKETS_ENV] = "1"
    passed = files = worker_tried = 0
    for client in sorted((pack / "files").iterdir()):
        convert_all(client, out_root / "work" / client.name, isolate=converter_worker or not in_process)
        intake = json.loads((out_root / "work" / f"{client.name}.intake.json").read_text(encoding="utf-8"))
        worker_tried += sum(int((src.get("notes") or {}).get("sockets_tried_in_worker", 0)) for src in intake["sources"])
        got = gate.run(out_root / "work" / client.name, out_root / client.name, isolate=converter_worker or not in_process,
                       identity=from_record(str(pack / "records" / f"{client.name}.json")))
        passed += int(got["passed"])
        files += int(got["files"])
    page = "Monthly statement, made-up\nZELLE FROM DORRANCE VANTREESE 125.00\nEmployee SSN 123-00-4567 paid"
    scan_in = out_root / "scan-in"
    scan_in.mkdir(parents=True)
    (scan_in / "scan.pdf").write_bytes(scan_pdf([page]))
    real_load = gate.load
    gate.load = lambda models: StandInReader(page)
    try:
        got = gate.run(scan_in, out_root / "scan-out", ocr_models=out_root / "no-models")
    finally:
        gate.load = real_load
    return {"files": files + 1, "passed": passed + int(got["passed"]), "worker_sockets_tried": worker_tried}


__all__ = ["NetworkBlocked", "StandInReader", "blocked", "run_trial"]
