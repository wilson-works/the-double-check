from __future__ import annotations

import csv
import gzip
import hashlib
import io
import sys
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Final

SOURCES: Final = {
    "census2000/names.zip": "8dffe1e686ad12fd618e8533f2a079e12d3ea60e60be3450a66a6d17499b35bc",
    "census1990/dist.female.first": "bd2f310fc4e5d5e5ea122c9d4342c9821145823118eb20db1647f305ec77b358",
    "census1990/dist.male.first": "0a5078ef6effe3b483d15b0f7f95047662126c9bfb624ecd5e5b978fc0f2470b",
}
MIN_SURNAME_COUNT: Final = 300
HERE: Final = Path(__file__).with_name("names")
FIRST_FILE: Final = HERE / "first.txt.gz"
LAST_FILE: Final = HERE / "last.txt.gz"
STRONG_SURNAME_COUNT: Final = 5000
STRONG_FILE: Final = HERE / "last_strong.txt.gz"
LOWER_FILE: Final = HERE / "words_lower.txt.gz"


def build(src: Path) -> tuple[int, int]:
    data = {}
    for rel, want in SOURCES.items():
        raw = (src / rel).read_bytes()
        if hashlib.sha256(raw).hexdigest() != want:
            raise SystemExit(f"name_lists: {rel} is not the recorded file (sha256 differs)")
        data[rel] = raw
    z = zipfile.ZipFile(io.BytesIO(data["census2000/names.zip"]))
    rows = csv.DictReader(io.StringIO(z.read("app_c.csv").decode("latin-1")))
    last = sorted({r["name"].strip().lower() for r in rows
                   if r["name"].strip().isalpha() and int(r["count"]) >= MIN_SURNAME_COUNT})
    first: set[str] = set()
    for rel in ("census1990/dist.female.first", "census1990/dist.male.first"):
        for line in data[rel].decode("ascii").splitlines():
            parts = line.split()
            if parts and parts[0].isalpha():
                first.add(parts[0].lower())
    HERE.mkdir(exist_ok=True)
    z2 = zipfile.ZipFile(io.BytesIO(data["census2000/names.zip"]))
    strong = sorted({r["name"].strip().lower() for r in csv.DictReader(io.StringIO(z2.read("app_c.csv").decode("latin-1")))
                     if r["name"].strip().isalpha() and int(r["count"]) >= STRONG_SURNAME_COUNT})
    for path, words in ((FIRST_FILE, sorted(first)), (LAST_FILE, last), (STRONG_FILE, strong)):
        with path.open("wb") as raw_out, gzip.GzipFile(fileobj=raw_out, mode="wb", mtime=0) as f:
            f.write(("\n".join(words) + "\n").encode("ascii"))
    return len(first), len(last)


@lru_cache(maxsize=1)
def lists() -> tuple[frozenset[str], frozenset[str]]:
    out = [frozenset(gzip.decompress(path.read_bytes()).decode("ascii").split()) for path in (FIRST_FILE, LAST_FILE)]
    if not all(out):
        raise RuntimeError("the name lists are empty")
    return out[0], out[1]


SCOWL_ZIP: Final = ("scowl/hunspell-en_US-2026.02.25.zip",
                    "ac8e73310e951d88c52c2cf2ba54ceaca34f8486a81630ac8a75dc5f931179f9")
WORDS_FILE: Final = HERE / "words.txt.gz"
NOTICE_FILE: Final = HERE / "NOTICE-SCOWL.txt"
_SUFFIXES: Final = {"S": ("s", "es"), "D": ("ed", "d"), "G": ("ing",), "R": ("er", "r", "ers"), "Y": ("ly",),
                    "T": ("est", "st"), "Z": ("ers",), "M": ("s",)}


def build_words(src: Path) -> int:
    rel, want = SCOWL_ZIP
    raw = (src / rel).read_bytes()
    if hashlib.sha256(raw).hexdigest() != want:
        raise SystemExit("name_lists: the SCOWL file is not the recorded one (sha256 differs)")
    z = zipfile.ZipFile(io.BytesIO(raw))
    import re as _re

    rules: dict[str, list[tuple[str, str, object]]] = {}
    for line in z.read("en_US.aff").decode("utf-8", "replace").splitlines():
        p = line.split()
        if len(p) >= 5 and p[0] == "SFX":
            strip = "" if p[2] == "0" else p[2]
            add = "" if p[3] == "0" else p[3].split("/")[0]
            rules.setdefault(p[1], []).append((strip, add, _re.compile(p[4] + "$")))
    words: set[str] = set()
    lower: set[str] = set()
    for line in z.read("en_US.dic").decode("utf-8").splitlines()[1:]:
        base, _, flags = line.partition("/")
        w = base.strip().lower()
        if not w.isalpha() or not w.isascii():
            continue
        words.add(w)
        if base.strip()[:1].islower():
            lower.add(w)
        for f in flags.split()[0] if flags.split() else "":
            for strip, add, cond in rules.get(f, ()):
                if cond.search(w) and (not strip or w.endswith(strip)):
                    words.add((w[: -len(strip)] if strip else w) + add)
            for suf in _SUFFIXES.get(f, ()):
                words.add(w + suf)
    readme = z.read("README_en_US.txt").decode("latin-1")
    at = readme.find("COPYRIGHT, SOURCES, and CREDITS:")
    NOTICE_FILE.write_text("The English word list words.txt.gz is made from SCOWL (hunspell en_US, rel-2026.02.25).\n\n"
                           + readme[at:].strip() + "\n", encoding="utf-8")
    for path, ws in ((WORDS_FILE, words), (LOWER_FILE, lower)):
        with path.open("wb") as raw_out, gzip.GzipFile(fileobj=raw_out, mode="wb", mtime=0) as f:
            f.write(("\n".join(sorted(ws)) + "\n").encode("ascii"))
    return len(words)


@lru_cache(maxsize=1)
def name_words_lists() -> tuple[frozenset[str], frozenset[str]]:
    out = [frozenset(gzip.decompress(p.read_bytes()).decode("ascii").split()) for p in (STRONG_FILE, LOWER_FILE)]
    if not all(out):
        raise RuntimeError("the name word lists are empty")
    return out[0], out[1]


@lru_cache(maxsize=1)
def english() -> frozenset[str]:
    got = frozenset(gzip.decompress(WORDS_FILE.read_bytes()).decode("ascii").split())
    if not got:
        raise RuntimeError("the English word list is empty")
    return got


if __name__ == "__main__":
    f, s = build(Path(sys.argv[1]))
    print(f"name_lists: first={f} last={s} min_surname_count={MIN_SURNAME_COUNT} words={build_words(Path(sys.argv[1]))}")
