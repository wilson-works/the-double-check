from __future__ import annotations

import hashlib
import struct
from typing import Final

DEFAULT_PASSWORD: Final = "VelvetSweatshop"
_FILEPASS: Final = 0x002F
_BOUNDSHEET: Final = 0x0085
_CLEAR: Final = frozenset({0x0809, 0x002F, 0x0194, 0x0195, 0x00E1, 0x0196, 0x0138})
_INERT: Final = 0x0000


def _rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = j = 0
    for k, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[k] = b ^ s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


def _base_key(password: str, salt: bytes) -> bytes:
    h0 = hashlib.md5(password.encode("utf-16-le")).digest()[:5]
    return hashlib.md5((h0 + salt) * 16).digest()[:5]


def _block_key(base: bytes, block: int) -> bytes:
    return hashlib.md5(base + struct.pack("<I", block)).digest()


def _stream(raw: bytes) -> bytes | None:
    from xlrd import compdoc

    try:
        cd = compdoc.CompDoc(raw, logfile=None)
    except Exception:
        return None
    for name in ("Workbook", "Book"):
        try:
            s = cd.get_named_stream(name)
        except Exception:
            s = None
        if s:
            return bytes(s)
    return None


def open_default(raw: bytes) -> bytes | None:
    stream = _stream(raw)
    if stream is None:
        return None
    pos, fp = 0, None
    while pos + 4 <= len(stream):
        rt, ln = struct.unpack_from("<HH", stream, pos)
        if rt == _FILEPASS:
            fp = (pos, ln)
            break
        pos += 4 + ln
    if fp is None:
        return None
    at, ln = fp
    data = stream[at + 4: at + 4 + ln]
    if ln != 54 or struct.unpack_from("<HHH", data, 0) != (1, 1, 1):
        return None
    salt, ver, ver_hash = data[6:22], data[22:38], data[38:54]
    base = _base_key(DEFAULT_PASSWORD, salt)
    plain = _rc4(_block_key(base, 0), ver + ver_hash)
    if hashlib.md5(plain[:16]).digest() != plain[16:]:
        return None
    secret = bytearray(len(stream))
    pos = at + 4 + ln
    while pos + 4 <= len(stream):
        rt, rl = struct.unpack_from("<HH", stream, pos)
        start, end = pos + 4, min(pos + 4 + rl, len(stream))
        if rt == _BOUNDSHEET:
            start += 4
        if rt not in _CLEAR and start < end:
            secret[start:end] = b"\x01" * (end - start)
        pos += 4 + rl
    out = bytearray(stream)
    for block in range(0, (len(stream) + 1023) // 1024):
        lo, hi = block * 1024, min(block * 1024 + 1024, len(stream))
        if not any(secret[lo:hi]):
            continue
        ks = _rc4(_block_key(base, block), bytes(hi - lo))
        for k in range(lo, hi):
            if secret[k]:
                out[k] = stream[k] ^ ks[k - lo]
    struct.pack_into("<H", out, at, _INERT)
    return bytes(out)


__all__ = ["DEFAULT_PASSWORD", "open_default"]
