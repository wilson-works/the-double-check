from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from doublecheck.mask.score import _flat
from doublecheck.reader.privacy.identity import TOKEN, fold
from doublecheck.reader.privacy.plant_identity import SHARED_FORMS

LISTED = ("NAME", "OWNER", "ADDR", "PHONE", "EMAIL", "WEB")


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", fold(TOKEN.sub(" ", text)))


def _words_only(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z]+", fold(TOKEN.sub(" ", text)))) + " "


def _through_intake(intake: dict[str, object], ledger: list[dict[str, object]], work: Path) -> dict[str, dict[str, object]]:
    from doublecheck.mask.gate import files_under

    walk = [p.relative_to(work).as_posix() for p, _ in files_under(work)]
    by_name = {walk[row["n"] - 1]: row for row in ledger}
    out: dict[str, dict[str, object]] = {}
    sources = intake["sources"]
    for src in sources:
        own = src["outputs"] + [o for m in sources if m.get("in_zip") == src["n"] for o in m["outputs"]]
        parts = [by_name.get(o["file"]) for o in own]
        passed = [p for p in parts if p is not None and not p["refused"]]
        if src["status"] == "refused":
            refused = src.get("code") or "I?"
        elif not passed:
            refused = next((p["refused"] for p in parts if p is not None), "missing")
        else:
            refused = None
        out[src["sha256"]] = {"refused": refused, "out_names": [o for p in passed for o in p["out_names"]],
                                "parts_refused": sum(1 for p in parts if p is None or p["refused"])}
    return out


def client_words(record: dict[str, object]) -> list[str]:
    words: set[str] = set()
    for p in record.get("people", []):
        words.add(re.sub(r"[^a-z]", "", fold(p["first"])))
        words |= {w for w in re.split(r"[^a-z]+", fold(p["last"])) if len(w) >= 4}
        words.add(re.sub(r"[^a-z]", "", fold(p["last"])))
    words.add(fold(str(record["legal_name"])).split()[0])
    words |= {re.sub(r"[^a-z]", "", w) for w in fold(str(record.get("street", ""))).split()[1:-1]
              if w not in ("north", "west", "n", "w")}
    site = fold(str(record.get("website", ""))).removeprefix("www.")
    if site:
        words.add(site.split(".")[0])
    return sorted(w for w in words if len(w) >= 4)


def score(plant_dir: Path, out_root: Path, intake_root: Path | None = None) -> dict[str, object]:
    plant_dir, out_root = Path(plant_dir), Path(out_root)
    with (plant_dir / "key.csv").open(encoding="utf-8", newline="") as f:
        key = list(csv.DictReader(f))
    by_kind: dict[str, Counter[str]] = defaultdict(Counter)
    files_by_kind: dict[str, set[str]] = defaultdict(set)
    refused_by_kind: dict[str, Counter[str]] = defaultdict(Counter)
    sidecar_hits = 0
    missing = 0
    cache: dict[str, object] = {}
    shared: dict[str, Counter[str]] = defaultdict(Counter)
    for code in sorted({row["code"] for row in key}):
        record = json.loads((plant_dir / "records" / f"{code}.json").read_text(encoding="utf-8"))
        words = client_words(record)
        outbox = out_root / code
        ledger = json.loads((out_root / f"{code}.ledger.json").read_text(encoding="utf-8"))
        by_sha = {row["src_sha256"]: row for row in ledger}
        if intake_root is not None:
            by_sha = _through_intake(json.loads((Path(intake_root) / f"{code}.intake.json").read_text(
                encoding="utf-8")), ledger, Path(intake_root) / code)
        side = (outbox / "index.json").read_text(encoding="utf-8") + (outbox / "mask_log.jsonl").read_text(
            encoding="utf-8")
        if intake_root is not None:
            side += (Path(intake_root) / f"{code}.intake.json").read_text(encoding="utf-8")
        side_letters = _letters(side)
        sidecar_hits += sum(1 for w in words if w in side_letters)
        side_flat = _flat(side)
        hards: dict[str, list[str]] = defaultdict(list)
        for r in key:
            if r["code"] == code and r["item"] in ("HARD", "SHARED"):
                hards[r["sha256"]].append(r["written"])
        for row in (r for r in key if r["code"] == code):
            kind, sha = row["kind"], row["sha256"]
            led = by_sha.get(sha)
            if led is None:
                missing += 1
                continue
            if row["file"] not in files_by_kind[kind]:
                files_by_kind[kind].add(row["file"])
                if led["refused"]:
                    refused_by_kind[kind][led["refused"]] += 1
                elif led.get("parts_refused"):
                    refused_by_kind[kind]["part"] += 1
            partial = bool(led.get("parts_refused"))
            if row["item"] == "SHARED":
                got = "refused" if led["refused"] or partial else None
                if got and any(k is not row and k["sha256"] == sha and (k["item"] == "HARD" or (
                        k["item"] == "SHARED" and SHARED_FORMS.get(k["form"]) == "flag")) for k in key):
                    got = "refused_with_other"
                if got is None:
                    text_all = "\n".join([*led["out_names"], *((outbox / o).read_text(encoding="utf-8")
                                                                for o in led["out_names"])])
                    got = ("kept" if _words_only(row["written"]) in _words_only(text_all)
                           else "held_line" if "[HELD LINE " in text_all else "hidden")
                shared[row["form"]][got] += 1
                continue
            if led["refused"] or (partial and row["item"] in ("PAYEE", "UNLISTED")):
                by_kind[kind][f"{row['item']}_refused"] += 1
                continue
            if sha not in cache:
                text = "\n".join([*led["out_names"], *((outbox / o).read_text(encoding="utf-8")
                                                        for o in led["out_names"])])
                hard_text = text
                for hard in hards.get(sha, ()):
                    text = re.sub(r"\s+".join(map(re.escape, hard.split())), " ", text, flags=re.I)
                digit_lines = [re.sub(r"\D", "", TOKEN.sub(" ", line)) for line in text.splitlines()]
                cache[sha] = (text, _letters(text), _flat(text), digit_lines, _letters(hard_text))
            text, letters, flat, digit_lines, hard_letters = cache[sha]
            item, written = row["item"], row["written"]
            if item == "ID":
                digits = re.sub(r"\D", "", written)
                readable = digits[:-4] in flat or digits in side_flat
            elif item == "PHONE":
                last7 = re.sub(r"\D", "", written)[-7:]
                readable = any(last7 in d for d in digit_lines)
            elif item in LISTED:
                mine = [w for w in words if w in _letters(written)]
                readable = any(w in letters for w in mine)
            elif item == "HARD":
                readable = _letters(written) in hard_letters
            elif item == "UNLISTED":
                readable = _letters(written) in letters
            elif item == "PAYEE":
                readable = _words_only(written) in _words_only(text)
            else:
                continue
            by_kind[kind][f"{item}_planted"] += 1
            if item == "PAYEE":
                by_kind[kind]["PAYEE_hidden"] += 0 if readable else 1
            elif readable:
                by_kind[kind][f"{item}_readable"] += 1
    kinds = {}
    for kind in sorted(files_by_kind):
        c = by_kind[kind]
        kinds[kind] = {
            "files": len(files_by_kind[kind]),
            "refused": dict(sorted(refused_by_kind[kind].items())),
            "id_planted": c["ID_planted"], "id_readable": c["ID_readable"],
            "identity_planted": sum(c[f"{i}_planted"] for i in LISTED),
            "identity_readable": sum(c[f"{i}_readable"] for i in LISTED),
            "identity_readable_by_item": {i: c[f"{i}_readable"] for i in LISTED if c[f"{i}_readable"]},
            "hard_planted": c["HARD_planted"], "hard_readable": c["HARD_readable"],
            "payee_planted": c["PAYEE_planted"], "payee_hidden": c["PAYEE_hidden"],
            "unlisted_planted": c["UNLISTED_planted"], "unlisted_readable": c["UNLISTED_readable"],
            "plants_in_refused_files": sum(v for k, v in c.items() if k.endswith("_refused")),
        }
    total = {k: sum(v[k] for v in kinds.values()) for k in
             ("files", "id_planted", "id_readable", "identity_planted", "identity_readable", "hard_planted",
              "hard_readable", "payee_planted", "payee_hidden", "unlisted_planted", "unlisted_readable",
              "plants_in_refused_files")}
    total["refused_files"] = sum(sum(v["refused"].values()) for v in kinds.values())
    return {"kinds": kinds, "total": total, "sidecar_hits": sidecar_hits, "missing_from_ledger": missing,
            "shared_payees": {k: dict(sorted(v.items())) for k, v in sorted(shared.items())}}


__all__ = ["client_words", "score"]
