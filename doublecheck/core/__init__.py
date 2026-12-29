from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


class Refused(Exception):

    def __init__(self, code: str, reason: str, belongs_to: str | None = None, last4: str | None = None) -> None:
        self.code = code
        self.reason = reason
        self.belongs_to = belongs_to
        self.last4 = last4
        tail = f" (other client {belongs_to})" if belongs_to else ""
        super().__init__(f"refused ({code}): {reason}{tail}")


def dump_json(obj: object) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def replace_file(path: Path, data: bytes) -> os.stat_result:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            written = os.fstat(f.fileno())
        os.replace(tmp, path)
        return written
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
