from __future__ import annotations

import re
import zipfile
from typing import Final

from doublecheck.reader.model import refuse

MAX_BYTES: Final = 100 * 1024 * 1024
MAX_UNPACKED: Final = 200 * 1024 * 1024
MAX_RATIO: Final = 100
MAX_MEMBERS: Final = 2000
MAX_DEPTH: Final = 2

_DECL: Final = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)
_DECL16: Final = re.compile("<!\\s*(?:DOCTYPE|ENTITY)".encode("utf-16-le"), re.IGNORECASE)


def check_zip(z: zipfile.ZipFile) -> None:
    infos = z.infolist()
    if len(infos) > MAX_MEMBERS:
        raise refuse("I5")
    total = 0
    for i in infos:
        total += i.file_size
        if total > MAX_UNPACKED:
            raise refuse("I5")
        if i.file_size > 1024 * 1024 and i.file_size > MAX_RATIO * max(i.compress_size, 1):
            raise refuse("I5")
        if i.flag_bits & 0x1:
            raise refuse("I3")


def safe_member(name: str) -> bool:
    if not name or "\x00" in name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return False
    return all(p not in ("..",) for p in name.split("/"))


def no_doctype(xml: bytes) -> None:
    if _DECL.search(xml) or _DECL16.search(xml):
        raise refuse("I6")


__all__ = ["MAX_BYTES", "MAX_DEPTH", "MAX_MEMBERS", "MAX_RATIO", "MAX_UNPACKED", "check_zip", "no_doctype",
           "safe_member"]
