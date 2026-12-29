"""Adds a scan reader to Double Check. Each one is downloaded from the people who make it, never from us.

    python -m doublecheck get-model --which qwen       the scan reader that also finds names
    python -m doublecheck get-model --which ocria      a small reader that checks the first two

It says what comes, from whom, how large it is and under which license, and nothing is downloaded before that is accepted. Every
file is checked against the fingerprint written here. A download that was cut off goes on from where it stopped."""

from __future__ import annotations

import ctypes
import hashlib
import http.client
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from doublecheck.reader.scan import home

LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b12627/"
QWEN = "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/1cd86afb9a95c410a6038ab3b40d8b578c892266/"
OCRIA = "https://huggingface.co/llamaindex/OCRia-nano/resolve/ed2c3847a05b3e3294244d3efa2b027dcdae8c02/"
RUNTIME = "https://github.com/microsoft/onnxruntime/releases/download/v1.31.1/onnxruntime-win-x64-1.31.1.zip"
GB = 1_000_000_000
CARD_GB = 3.0  # a graphics part with less memory of its own than this is no help to the model
SPARE_GB = 1.0  # left free on the disk
CRAWL = 300_000  # bytes a second: a line slower than this is tried again on a new one


class Stopped(Exception):
    """One plain sentence on why the setup stopped."""


@dataclass(frozen=True)
class File:
    url: str
    size: int
    sha256: str
    to: Path  # where it goes, or for a zip the folder its files go in
    take: tuple[str, ...] = field(default=())  # a zip: the endings of the files to keep


# ---------------------------------------------------------------------------------------------- what this computer has
def _in_use() -> set[str]:
    """The names of the graphics parts that are in this computer now."""

    class Device(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("name", ctypes.c_wchar * 32), ("text", ctypes.c_wchar * 128), ("flags", ctypes.c_ulong),
                    ("id", ctypes.c_wchar * 128), ("key", ctypes.c_wchar * 128)]

    got, n = set(), 0
    while True:
        d = Device()
        d.cb = ctypes.sizeof(d)
        if not ctypes.windll.user32.EnumDisplayDevicesW(None, n, ctypes.byref(d), 0):
            return got
        got.add(d.text)
        n += 1


def graphics_cards() -> list[dict[str, object]]:
    """Each graphics card the model can use, the largest first: its name and its own memory in GB."""
    if os.name != "nt":
        return []
    import winreg

    here, cards = _in_use(), {}
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as parts:
        for n in range(winreg.QueryInfoKey(parts)[0]):
            try:
                with winreg.OpenKey(parts, winreg.EnumKey(parts, n)) as part:
                    name = str(winreg.QueryValueEx(part, "DriverDesc")[0])
                    size = int(winreg.QueryValueEx(part, "HardwareInformation.qwMemorySize")[0]) / 1024 ** 3
            except (OSError, ValueError, TypeError):
                continue
            if name in here and size >= CARD_GB:
                cards[name] = max(size, cards.get(name, 0))
    return [{"name": k, "gb": round(v)} for k, v in sorted(cards.items(), key=lambda x: -x[1])]


#: What our last trial measured with the scan reader, said at every start (the README says the same).
TRIAL = ("Look before you share. In our last trial, 12 made-up papers, 3 first names were still readable in the clean copies, and Review had "
         "asked about each. Of four pages in handwriting typefaces, three were read and one was left for a person to read whole.")


def recommend(cards: list[dict[str, object]]) -> str:
    """One plain sentence: what will read a scanned page here, and how long a page takes."""
    if cards:
        return (f"Scans will be read on this computer's graphics card, {cards[0]['name']}. On ours, an NVIDIA RTX 3060 Ti, a paper of "
                "one page took about 30 seconds and a paper of five pages took 55.")
    return ("Scans will be read on this computer's processor, because it has no graphics card the reader can use. On ours a paper of one "
            "page took about a minute and a half to two minutes that way.")


# ---------------------------------------------------------------------------------------------- what comes, and from whom
def terms(which: str) -> list[str]:
    if which == "qwen":
        return ["Qwen3-VL 4B reads scans and photos, and finds names. The Qwen team at Alibaba makes it. License: Apache-2.0, "
                "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct",
                "llama.cpp is the program that runs it. The ggml-org project makes it. License: MIT, https://github.com/ggml-org/llama.cpp"]
    return ["OCRia-nano is a small scan reader that checks the others. LlamaIndex makes it. License: the OCRia-nano model license, "
            "which is not open source, https://huggingface.co/llamaindex/OCRia-nano/blob/main/LICENSE",
            "onnxruntime is the program that runs it. Microsoft makes it. License: MIT, https://github.com/microsoft/onnxruntime"]


def files(which: str, cards: list[dict[str, object]]) -> list[File]:
    if which == "qwen":
        from doublecheck.reader.scan.engine import MMPROJ, MODEL, MODEL_SHA

        programs = (".exe", ".dll", "LICENSE-LLVM-OpenMP")
        runner = (File(LLAMA + "llama-b12627-bin-win-vulkan-x64.zip", 38_874_227,
                       "4e89c02cff0bb1eafcad6ac38b38abd992b54ce5b9add6ba3306d91b827cbf7f", home.runner().parent, programs) if cards else
                  File(LLAMA + "llama-b12627-bin-win-cpu-x64.zip", 25_038_108,
                       "323bad725d5bb5317af225974372456f91b92201f0d860cf16b73fa858f23972", home.runner().parent, programs))
        return [runner, File(QWEN + MODEL, 2_497_281_664, MODEL_SHA[MODEL], home.model_dir() / MODEL),
                File(QWEN + MMPROJ, 453_974_304, MODEL_SHA[MMPROJ], home.model_dir() / MMPROJ)]
    from doublecheck.reader.scan.engines import OCRIA_SHA

    folder = home.ocria_dir()
    return [File(OCRIA + f, OCRIA_SIZES.get(f, 0), sha, folder / f) for f, sha in OCRIA_SHA.items() if f not in ("manifest.json", DLL)] + [
        File(RUNTIME, 82_929_944, "5869e26bb25314375f2d5ef1877e3ea06b1543d6c710e6e4a1ec2f7177ab4b2c", folder / "runtime", ("/onnxruntime.dll",))]


DLL = "runtime/onnxruntime.dll"
MANIFEST = b'{"onnxruntime":"1.31.1","package":"ocria-nano","version":"1.5.0"}'
OCRIA_SIZES = {"LICENSE": 18_383, "det.meta.json": 17, "det.onnx": 1_841_590, "rec_cjk.charset.json": 43_274, "rec_cjk.meta.json": 36,
               "rec_cjk.onnx": 5_549_085, "rec_latin.charset.json": 5_106, "rec_latin.meta.json": 36, "rec_latin.onnx": 4_923_509,
               "rec_latin.u8.onnx": 4_923_509, "rec_rtl.charset.json": 1_876, "rec_rtl.meta.json": 35, "rec_rtl.onnx": 4_725_018,
               "rec_world.charset.json": 11_602, "rec_world.meta.json": 36, "rec_world.onnx": 11_045_186, "router.onnx": 159_029,
               "tablenet.onnx": 25_319_221, "tablenet_axial.bin": 1_731_674}


# ---------------------------------------------------------------------------------------------- the download
def _size(n: float) -> str:
    return f"{n / GB:.1f} GB" if n >= GB else f"{max(1, round(n / 1_000_000))} MB"


def _sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def reader_here() -> bool:
    """Whether the scan reader's own files are on this computer."""
    from doublecheck.reader.scan.engine import MMPROJ, MODEL

    return home.runner().is_file() and all((home.model_dir() / f).is_file() for f in (MODEL, MMPROJ))


def _there(f: File) -> bool:
    """Whether the file is here already, and is the right one."""
    if f.take:
        return (f.to / ("llama-server.exe" if ".exe" in f.take else "onnxruntime.dll")).is_file()
    return f.to.is_file() and f.to.stat().st_size == f.size and _sha(f.to) == f.sha256


def fetch(f: File, tell=print, wait=time.sleep) -> Path:  # noqa: ANN001
    """The file, whole and checked, beside where it goes. A line that drops is taken up again from the byte it came to, and one that
    has slowed to a crawl is left for a new one; each new line is given longer, so a slow connection still gets there."""
    name = f.url.rpartition("/")[2]
    folder = f.to if f.take else f.to.parent
    folder.mkdir(parents=True, exist_ok=True)
    part, tries, said, patience = folder / f"{name}.part", 0, -1, 10.0
    while not part.is_file() or part.stat().st_size < f.size:
        have = before = part.stat().st_size if part.is_file() else 0
        ask = urllib.request.Request(f.url, headers={"User-Agent": "Double-Check", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(ask, timeout=60) as r, part.open("ab" if r.status == 206 else "wb") as out:  # noqa: S310 - the pinned addresses above
                have = have if r.status == 206 else 0
                began, had = time.monotonic(), have
                while chunk := r.read1(1 << 18):
                    out.write(chunk)
                    have += len(chunk)
                    if f.size > 20_000_000 and have * 20 // f.size > said:
                        said = have * 20 // f.size
                        tell(f"{name}: {_size(have)} of {_size(f.size)}")
                    spent = time.monotonic() - began
                    if spent > patience and (have - had) / spent < CRAWL:
                        patience *= 2
                        break
            if have >= f.size:
                break
        except urllib.error.HTTPError as why:
            if why.code == 416:  # what is here is longer than the file: start it again
                part.unlink()
            elif why.code < 500:
                raise Stopped(f"{name} is not at its maker's address any more ({why.code}), so it was not added.") from None
        except (OSError, http.client.HTTPException):
            pass
        tries = 1 if have > before else tries + 1  # a line that brought some of it is given its tries again
        if tries > 5:
            raise Stopped(f"{name} stopped at {_size(have)} of {_size(f.size)}. Check that this computer is online and start it again: it goes on from there.")
        if have <= before:
            wait(min(30, 2 ** tries))
    if part.stat().st_size != f.size or _sha(part) != f.sha256:
        part.unlink()
        raise Stopped(f"{name} did not match its maker's file, so it was thrown away. Start it again.")
    return part


def _put(f: File, part: Path) -> None:
    if not f.take:
        os.replace(part, f.to)
        return
    with zipfile.ZipFile(part) as z:
        for item in z.infolist():
            if not item.is_dir() and item.filename.endswith(f.take):
                target = f.to / Path(item.filename).name  # its own name only: nothing lands outside the folder
                with z.open(item) as src, target.with_name(target.name + ".new").open("wb") as out:
                    shutil.copyfileobj(src, out)
                os.replace(target.with_name(target.name + ".new"), target)
    part.unlink()


def get(which: str, accepted: bool, tell=print) -> int:  # noqa: ANN001
    cards = graphics_cards()
    if os.name != "nt":
        tell("This sets up a scan reader on Windows only, so nothing was downloaded.")
        return 2
    todo = [f for f in files(which, cards) if not _there(f)]
    need = sum(f.size for f in todo)
    for line in terms(which):
        tell(line)
    if which == "qwen":
        tell(recommend(cards))
    if not todo:
        tell("It is on this computer already.")
        return 0
    tell(f"The download is {_size(need)}. It goes to {home.home()} and stays on this computer.")
    if not accepted:
        tell("Nothing was downloaded: accept the licenses above first.")
        return 2
    try:
        room = home.home()
        room.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(room).free
        if free < need * 1.1 + SPARE_GB * GB:
            raise Stopped(f"It needs {_size(need * 1.1 + SPARE_GB * GB)} free on the disk and there is {_size(free)}, so nothing was downloaded.")
        for f in todo:
            _put(f, fetch(f, tell))
        if which == "ocria":
            (home.ocria_dir() / "manifest.json").write_bytes(MANIFEST)
    except Stopped as why:
        tell(str(why))
        return 1
    except OSError as why:
        tell(f"The files could not be written ({why.strerror or type(why).__name__}). What came is kept: start it again and it goes on from there.")
        return 1
    tell("Added, and every file matches its maker's. Close Double Check and start it again to use it.")
    return 0


def main(argv: list[str]) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="python -m doublecheck get-model", description="Adds a scan reader, downloaded from its maker.")
    p.add_argument("--which", choices=("qwen", "ocria"), required=True)
    p.add_argument("--accept-licences", "--accept-licenses", action="store_true", dest="accept", help="you have read the licenses it names, and accept them")
    a = p.parse_args(argv)
    accept = a.accept
    if not accept and sys.stdin is not None and sys.stdin.isatty():
        get(a.which, False, lambda line: None if line.startswith("Nothing was downloaded") else print(line, flush=True))
        accept = input("Type yes to accept the licenses and start the download: ").strip().lower() == "yes"
    return get(a.which, accept, lambda line: print(line, flush=True))
