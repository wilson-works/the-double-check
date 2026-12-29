from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

from doublecheck.app import identity_swap, scorecard
from doublecheck.app.scorecard import Card, Counts
from doublecheck.app.vault_words import ID_KINDS
from doublecheck.reader import statement_facts as sf
from doublecheck.reader.statement_facts import account_kind


def plant_pack(seed: int, out: Path, clients: int = 2, per_kind: int = 3) -> dict[str, object]:
    from doublecheck.reader.privacy.plant_identity import plant

    return plant(seed, Path(out), clients=clients, per_kind=per_kind)


def plant_amounts_pack(seed: int, out: Path) -> dict[str, object]:
    from doublecheck.reader.privacy.plant_amounts import plant_amounts

    return plant_amounts(seed, Path(out))


def _counts(kind: dict[str, object], refused: int) -> Counts:
    return Counts(
        files=int(kind["files"]),
        id_planted=int(kind["id_planted"]), id_misses=int(kind["id_readable"]),
        name_planted=int(kind["identity_planted"]) + int(kind["hard_planted"]),
        name_misses=int(kind["identity_readable"]) + int(kind["hard_readable"]),
        mask_planted=int(kind["payee_planted"]), wrong_masks=int(kind["payee_hidden"]),
        unreadable=refused)


def card_of(result: dict[str, object], set_id: str = "") -> Card:
    card = {name: _counts(kind, sum(kind["refused"].values()))
            for name, kind in result["kinds"].items()}
    total = result["total"]
    card["all"] = _counts(total, int(total["refused_files"]))
    return Card(card, set_id)


def key_for_scoring(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{**r, "written": re.sub(r"\D", "", r["value"])} if r.get("item") == "ID" and r.get("value") else dict(r)
            for r in rows]


_AMOUNT = re.compile(r"\(?-?\$?\s?-?(?:\d[\d,]*(?:\.\d{1,2})?|\.\d{1,2})\)?")


def amount_cents(text: str) -> int | None:
    t = text.strip()
    if not _AMOUNT.fullmatch(t):
        return None
    negative = t.startswith("(") or "-" in t
    try:
        cents = int((Decimal(re.sub(r"[^\d.]", "", t)) * 100).to_integral_value())
    except InvalidOperation:
        return None
    return -cents if negative else cents


def _amounts(rows: list[dict[str, str]], out: Path) -> dict[str, tuple[int, int]]:
    ledgers: dict[str, dict[str, dict[str, object]]] = {}
    texts: dict[str, set[int]] = {}
    got: dict[str, list[int]] = {}
    for r in (r for r in rows if r["item"] == "AMOUNT"):
        code, sha = r["code"], r["sha256"]
        if code not in ledgers:
            ledger = json.loads((out / f"{code}.ledger.json").read_text(encoding="utf-8"))
            ledgers[code] = {row["src_sha256"]: row for row in ledger}
        if sha not in texts:
            led = ledgers[code].get(sha)
            names = [] if led is None or led["refused"] else led["out_names"]
            body = " ".join((out / code / n).read_text(encoding="utf-8") for n in names)
            texts[sha] = {c for m in _AMOUNT.finditer(body) if (c := amount_cents(m.group())) is not None}
        tally = got.setdefault(r["kind"], [0, 0])
        tally[0] += 1
        tally[1] += int(r["value"]) in texts[sha]
    return {k: (v[0], v[1]) for k, v in got.items()}


def _with_amounts(card: Card, amounts: dict[str, tuple[int, int]]) -> Card:
    for kind, (planted, right) in amounts.items():
        card[kind] = replace(card.get(kind, Counts()), amounts_planted=planted, amounts_right=right)
    card["all"] = replace(card["all"], amounts_planted=sum(p for p, _ in amounts.values()),
                          amounts_right=sum(r for _, r in amounts.values()))
    return card


def _key(pack: Path) -> list[dict[str, str]]:
    with (pack / "key.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _part(pack: Path, rows: list[dict[str, str]], into: Path) -> Path:
    into.mkdir(parents=True)
    shutil.copytree(pack / "records", into / "records")
    with (into / "key.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["code", "file", "sha256", "kind", "where",
                                                                          "item", "form", "written"],
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(key_for_scoring(rows))
    return into


def scorecard_of(pack: Path, work: Path, store: Path) -> dict[str, Card]:
    from doublecheck.mask.gate import run as run_pipeline
    from doublecheck.reader.privacy.gate_hook import from_record
    from doublecheck.reader.privacy.score_identity import score as score_pipeline

    pack, work = Path(pack), Path(work)
    out = work / "out"
    for client in sorted((pack / "files").iterdir()):
        run_pipeline(client, out / client.name, identity=from_record(str(pack / "records" / f"{client.name}.json")))
    key = _key(pack)
    held = {sha: scorecard.decide(store, sha) for sha in sorted({row["sha256"] for row in key})}
    parts = {"held_back": [r for r in key if held[r["sha256"]]], "training": [r for r in key if not held[r["sha256"]]],
             "all_documents": key}
    cards: dict[str, Card] = {}
    for name, rows in parts.items():
        if not rows:
            cards[name] = Card({"all": Counts()}, scorecard.set_id_of([]))
            continue
        cards[name] = _with_amounts(card_of(score_pipeline(_part(pack, rows, work / "parts" / name), out),
                                            scorecard.set_id_of(r["sha256"] for r in rows)), _amounts(rows, out))
    return cards


PICTURE_MAX_SIDE = 1600
PICTURE_MAX_PAGES = 60


PHOTOS = (".jpg", ".jpeg", ".png")


def render_pictures(original: Path, folder: Path) -> int:
    if Path(original).suffix.lower() in PHOTOS:
        from PIL import Image, ImageOps

        with Image.open(original) as photo:
            image = ImageOps.exif_transpose(photo).convert("RGB")
        image.thumbnail((PICTURE_MAX_SIDE, PICTURE_MAX_SIDE))
        Path(folder).mkdir(parents=True, exist_ok=True)
        image.save(Path(folder) / "1.png", format="PNG")
        return 1
    if Path(original).suffix.lower() != ".pdf":
        return 0
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(original))
    try:
        count = min(len(pdf), PICTURE_MAX_PAGES)
        Path(folder).mkdir(parents=True, exist_ok=True)
        for i in range(count):
            page = pdf[i]
            width, height = page.get_size()
            scale = min(2.0, PICTURE_MAX_SIDE / max(width, height))
            image = page.render(scale=scale).to_pil()
            image.save(Path(folder) / f"{i + 1}.png", format="PNG")
        return count
    finally:
        pdf.close()


def model_pins() -> tuple[str | None, dict[str, str]]:
    try:
        from doublecheck.reader.scan import engine

        return engine.MODEL, dict(engine.MODEL_SHA)
    except Exception:
        return None, {}


def model_file() -> Path | None:
    try:
        from doublecheck.reader.scan import engine

        return Path(engine.MODEL_DIR) / str(engine.MODEL)
    except Exception:
        return None


def memory_wait() -> float:
    from doublecheck.reader.scan import phased

    return float(phased.WAIT_S)


def set_memory_wait(seconds: float) -> None:
    from doublecheck.reader.scan import phased

    phased.WAIT_S = float(seconds)


def statement_facts_of(text: str, code: str = "") -> dict[str, object] | None:
    try:
        from doublecheck.reader.statement_facts import statement_facts
    except ImportError:
        return None
    return statement_facts(text, code)


def statement_named(got: dict[str, object] | None, text: str, code: str = "", file_name: str = "") -> dict[str, object] | None:
    if not isinstance(got, dict) or "period_start" not in got or got.get("period_start") or got.get("period_end"):
        return got
    name = _name_for_period(file_name)
    return sf.statement_facts(text, code, name) if name else got


def form_boxes_csv(run: dict[str, object], purpose: str) -> tuple[bytes, int, int] | None:
    from doublecheck.reader.forms.boxes import send_csv

    return send_csv(run, purpose)


def form_rows_for(run: dict[str, object], purpose: str) -> list[dict[str, object]] | None:
    from doublecheck.reader.forms.boxes import rows_for

    return rows_for(run, purpose)


def read_purpose_setting() -> str:
    from doublecheck.reader.forms.boxes import PURPOSE_SETTING

    return PURPOSE_SETTING


def box_places(lines: list[str]) -> list[tuple[str, str, int | None, int, int]]:
    from doublecheck.reader.forms.boxes import SECOND_READING, read_places

    cut = lines.index(SECOND_READING) if SECOND_READING in lines else len(lines)
    return list(read_places(lines[:cut]))


def own_box_codes() -> set[tuple[str, str]]:
    from doublecheck.reader.forms.boxes import PROPERTY_LABELS

    return {(form, box) for form, rows in PROPERTY_LABELS.items() for box, _label, _words in rows}


def lock_network() -> None:
    from doublecheck.reader.scan.engines import loopback_only, no_network

    no_network()
    loopback_only()


_MARK = re.compile(r"\[([^\[\]\n]{1,40})\]")
_KIND_OF = (("SCAN-HELD", "AMOUNT"), ("ID-HIDDEN", "ACCOUNT"), ("ID-", "ACCOUNT"), ("ADDR-STREET", "ADDRESS"), ("ADDR-CITY", "ADDRESS"), ("SSN", "SSN"), ("ITIN", "ITIN"), ("EIN", "EIN"), ("ACCT", "ACCOUNT"), ("CARD", "CARD"),
            ("ROUTING", "ROUTING"), ("NUM", "ACCOUNT"), ("ID_ADDR", "ADDRESS"), ("ID_PHONE", "PHONE"),
            ("ID_EMAIL", "EMAIL"), ("ID_WEB", "WEB"))


def _kind_of(body: str) -> str:
    for head, kind in _KIND_OF:
        if body.startswith(head):
            return kind
    return "NAME"


def _held_reasons(path: Path) -> dict[tuple[int, int], str]:
    reasons: dict[tuple[int, int], str] = {}
    if not path.is_file():
        return reasons
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            m = re.fullmatch(r"output (\d+), line (\d+)", row.get("place", ""))
            if m:
                words = ", ".join(w.replace("_", " ") for w in row.get("why_held", "").split() if w)
                reasons[(int(m.group(1)), int(m.group(2)))] = f"Held for a person: {words}" if words else "Held for a person"
    return reasons


def _page(n: int, text: str, reasons: dict[tuple[int, int], str] | None = None,
          read_by: str = "rules") -> dict[str, object]:
    lines = text.split("\n")
    masks: list[dict[str, object]] = []
    held: list[dict[str, object]] = []
    for i, line in enumerate(lines):
        for m in _MARK.finditer(line):
            body = m.group(1)
            if body.startswith("HELD LINE"):
                number = re.fullmatch(r"HELD LINE (\d+)", body)
                why = (reasons or {}).get((n, int(number.group(1)))) if number else None
                held.append({"line": i, "reason": why or "Held for a person"})
            elif not body.startswith("page "):
                masks.append({"line": i, "start": m.start(), "end": m.end(), "kind": _kind_of(body),
                              "rule": re.sub(r"\d", "#", body)})
    page: dict[str, object] = {"n": n, "lines": lines, "masks": masks, "held": held, "read_by": read_by}
    if read_by == LOW_RES:
        page["hint"] = LOW_RES_HINT
    return page


LOW_RES = "model-low-res"
LOW_RES_HINT = "Low-resolution scan, redrawn to read: check this page closely"


COUNT_WORDS = frozenset({"typed_pages", "empty_pages", "pages_drawn_for_the_scan_reader", "picture_pages_queued",
                         "pictures_on_typed_pages_queued", "pages_held_as_several_pictures", "lines",
                         "pages_drawn_by_the_catch_all", "low_res_pages_redrawn", "numbers_broken_over_a_line_flagged",
                         "scan_pages", "scan_pages_read", "scan_pages_to_person",
                         "model_pages_checked", "model_pages_unread", "model_names_masked", "masks_taught", "kept_as_taught",
                         "keep_refused_id_number", "amounts_kept_readable",
                         "rows_found"})


def _run_counts(out: Path) -> dict[str, int]:
    out = Path(out)
    got: dict[str, int] = {}
    try:
        record = json.loads(next(out.glob("*.intake.json")).read_text(encoding="utf-8"))
        for src in record.get("sources", []):
            for word, n in (src.get("notes") or {}).items():
                if word in COUNT_WORDS and isinstance(n, int) and not isinstance(n, bool):
                    got[word] = got.get(word, 0) + n
    except (StopIteration, OSError, ValueError, AttributeError):
        pass
    try:
        scan = json.loads((out / "scans" / "scan-result.json").read_text(encoding="utf-8"))
        for word, key in (("scan_pages", "pages"), ("scan_pages_read", "pages_read"), ("scan_pages_to_person", "pages_to_person")):
            if isinstance(scan.get(key), int) and not isinstance(scan.get(key), bool):
                got[word] = scan[key]
    except (OSError, ValueError, AttributeError):
        pass
    return got


def _low_res(out: Path) -> bool:
    try:
        queue = json.loads((Path(out) / "scans" / "scan-queue" / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(isinstance(e, dict) and e.get("redrawn") for e in queue)


def _scan_refusals(out: Path) -> tuple[list[str], dict[str, str]]:
    try:
        rows = json.loads((Path(out) / "scans" / "scan-refused.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], {}
    from doublecheck.reader.scan import engine, pair

    sentences = {**pair.REFUSE, **engine.WHOLE}
    codes = sorted({str(r["code"]) for r in rows if isinstance(r, dict) and str(r.get("code")) in sentences})
    return codes, {c: sentences[c] for c in codes}


SCANS_SETTING = "DOUBLE_CHECK_SCANS"


def scans_mode() -> str:
    return os.environ.get(SCANS_SETTING, "").strip() or "pair"


def load_identity(path: Path) -> object:
    from doublecheck.reader.privacy import identity

    return identity.load(path)


def _identity_for(record: Path | None) -> tuple[object, dict[str, object]]:
    from doublecheck.reader.privacy import identity

    return identity_swap.load_for(record, identity.load, identity.RecordError)


def _add_readings(out: Path, pages: list[dict[str, object]]) -> None:
    try:
        look = json.loads((Path(out) / "work.scan-held" / "look.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    of = {int(name.rpartition("-p")[2]): rows for name, rows in look.items()}
    for page in pages:
        rows = of.get(page.get("pic"))
        if rows is None or not page.get("scanned") and "second_from" not in page:
            continue
        lines: list[str] = page["lines"]
        held = [i for i in range(int(page.get("second_from", 0)), len(lines)) if f"[{_HELD}]" in lines[i]]
        read = [r for r in rows if r["text"] and f"[{_HELD}]" in r["safe"]]
        for k, i in enumerate(held):
            two = [read[k]["first"], read[k]["second"]] if len(read) == len(held) else ["", ""]
            page["held"].append({"line": i, "reason": NOT_AGREED, "read": two})
        lost = sum(1 for r in rows if not r["text"])
        if lost:
            said = (f"On {lost} line{'s' if lost != 1 else ''} of the picture, one reader saw words the other did not. "
                    "They are not in the text: look at the picture")
            page["hint"] = f"{page['hint']}. {said}" if page.get("hint") else said


def run_document(original: Path, record: Path | None, work: Path, learned_path: Path | None = None,
                 alone: bool = False) -> dict[str, object]:
    from doublecheck.reader.one import run as intake

    work = Path(work)
    folder = work / "in"
    folder.mkdir(parents=True)
    shutil.copy2(original, folder / f"document{Path(original).suffix}")
    ident, id_state = _identity_for(record)
    try:
        intake.run_intake(folder, work / "out", record=None, scans=scans_mode(), redraw_low_res=True,
                          review_text=True,
                          **({"alone": True} if alone else {}))
    except intake.StartRefused:
        return {"state": "refused", "refused": ["intake_not_started"], "pages": []}
    out = work / "out"
    try:
        index = json.loads((out / "outbox" / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "refused", "refused": ["intake_not_finished"], "pages": []}
    reasons = _held_reasons(out / "outbox.held.csv")
    try:
        scan = json.loads((out / "scans" / "scan-result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        scan = {}
    model_read = scan.get("mode_used") == "pair" and int(scan.get("pages_read") or 0) > 0 and not scan.get("model_unread")
    low_res = _low_res(out)
    rows = [r for r in index if not r["refused"]]
    pages, metas = _review_pages(out, rows, reasons, low_res, model_read)
    amounts_kept = 0
    if alone:
        _add_readings(out, pages)
    else:
        amounts_kept = _keep_amounts(out, pages)
    swapped = identity_swap.swap_pages(pages, ident)
    holders: list[str] = []
    for pg in pages:
        _mask_addresses(pg["lines"], pg["masks"])
        holders += _holder_names(pg["lines"])
        _mask_parties(pg["lines"], pg["masks"])
        if Path(original).suffix.lower() in TABLE_SUFFIXES:
            _mask_columns(pg["lines"], pg["masks"])
    for pg in pages:
        _mask_holders(pg["lines"], pg["masks"], holders)
    if alone:
        for pg in pages:
            _mask_people(pg["lines"], pg["masks"], ident)
        _mask_first_names(pages, ident)
    learned = load_learned(learned_path) if learned_path is not None else None
    kept, refused_ids = _unmask_kept(out, pages, metas, learned) if learned else (0, 0)
    refused = sorted({str(r["refused"]) for r in index if r["refused"]})
    words: dict[str, str] = {}
    stopped = _stopped(out)
    if stopped:
        sentences = _sentences()
        return {"state": "refused", "refused": stopped, "pages": [], "words": {c: sentences[c] for c in stopped},
                "counts": _run_counts(out), "second_look": _NOT_RUN + "the file cannot be opened",
                "name_check": "did not run"}
    unsplit = any(pg.get("scanned") and pg.get("pic") is None for pg in pages)
    read_scans = _scanned_with_text(out, scan) if model_read and unsplit else 0
    mode = scans_mode()
    names = _model_names(pages, mode, read_scans, learned, ident,
                         table=Path(original).suffix.lower() in TABLE_SUFFIXES, **({"alone": True} if alone else {}))
    taught = sum(_mask_taught(pg, learned["mask"]) for pg in pages) if learned else 0
    if alone and ident is not None:
        for pg in pages:
            _mask_doubts(pg["lines"], pg["masks"], ident)
    if alone:
        _hold_first_names(pages, ident)
    id_held = identity_swap.flag_checks(pages, ident)
    if not pages and not refused:
        refused, words = _scan_refusals(out)
        if not refused:
            refused = _source_codes(out)
    unread = _fold_unread(pages, metas, sorted(_unread_pages(out) + _undrawn_pages(out)))
    pdf = Path(original).suffix.lower() == ".pdf"
    if not pages and not unread:
        why = ("; ".join(_gate_words(c) for c in refused)) if refused else ""
        count = _pdf_page_count(original) if pdf else 0
        unread = [(k, why) for k in range(1, count + 1)] if count else [(0, why)]
    _add_covers(original, out, metas, pages)
    if pdf and pages and all(pg.get("pic") is not None for pg in pages):
        shown = {pg.get("pic") for pg in pages} | {number for number, _ in unread}
        unread += [(k, NOT_PLACED if _read_has_letters(out, k) else NOTHING_READ)
                   for k in range(1, _pdf_page_count(original) + 1) if k not in shown]
    flagged: list[int] = []
    for number, why in unread:
        pages.append(_flagged_page(len(pages) + 1, number, why))
        flagged.append(number)
    pages.sort(key=lambda pg: (pg.get("picture") if pg.get("flagged") else pg.get("pic")) or 10 ** 6)
    numbers = [pg.get("picture") if pg.get("flagged") else pg.get("pic") for pg in pages]
    by_pdf = pdf and all(isinstance(k, int) and k > 0 for k in numbers) and len(set(numbers)) == len(numbers)
    for k, pg in enumerate(pages, start=1):
        pg["n"] = numbers[k - 1] if by_pdf else k
    _add_check_hints(out, pages)
    for pg in pages:
        if pg.get("names_unread"):
            pg["hint"] = f"{NAMES_UNREAD} {pg['hint']}" if pg.get("hint") else NAMES_UNREAD
    rows_found = _add_rows(pages)
    if learned_path is not None and learned is None and pages:
        pages[0]["hint"] = f"{pages[0]['hint']}. {LEARNED_UNREAD}" if pages[0].get("hint") else LEARNED_UNREAD
    identity_swap.add_hint(pages, id_state)
    ocria_note = str(scan.get("ocria_note") or "")
    if ocria_note and pages:
        pages[0]["hint"] = f"{str(pages[0]['hint']).rstrip('.')}. {ocria_note}" if pages[0].get("hint") else ocria_note
    done = {"state": "done", "refused": refused, "pages": pages, "second_look": names["say"], "identity": id_state,
            "statement": sf.statement_facts("\n".join(str(x) for pg in pages for x in pg["lines"]))}
    checked = bool(names["ran"]) and not str(names["say"]).startswith(_NOT_RUN)
    done["name_check"] = "ran" if checked else "did not run"
    if not checked and mode != "off" and (alone or not any(pg.get("names_unread") for pg in pages)):
        done["names_held"] = _names_hold_sentence(str(names["say"])[len(_NOT_RUN):])
    if ocria_note:
        done["ocria_note"] = ocria_note
    if words:
        done["words"] = words
    if flagged:
        done["flagged"] = flagged
        done["counts"] = _held_counts(out, _run_counts(out), flagged)
    if names["ran"]:
        done["counts"] = {**(done.get("counts") or _run_counts(out)), "model_pages_checked": names["pages"],
                          "model_pages_unread": names.get("unread", 0),
                          "model_names_masked": names["masked"]}
    if rows_found:
        done["counts"] = {**(done.get("counts") or _run_counts(out)), "rows_found": rows_found}
    if amounts_kept:
        done["counts"] = {**(done.get("counts") or _run_counts(out)), "amounts_kept_readable": amounts_kept}
    if ident is not None:
        done["counts"] = {**(done.get("counts") or _run_counts(out)), "identity_swapped": swapped, "identity_held": id_held,
                          "model_names_as_code": int(names.get("as_code", 0))}
    if learned:
        done["counts"] = {**(done.get("counts") or _run_counts(out)), "masks_taught": taught,
                          "kept_as_taught": kept + int(names.get("kept", 0)),
                          "keep_refused_id_number": refused_ids}
    from doublecheck.reader.forms.boxes import run_boxes

    done["form_boxes"] = run_boxes(pages, out)
    return done


_NOT_RUN = "The local model's name check did not run: "
NO_RUNNER, NO_MODEL = "the model runner is not installed", "the model file is not installed"
NO_ANSWER = "an answer of the model could not be read"
NAMES_UNREAD = ("No model checked the names on this page, because the model's answer could not be read. Look it over and mask any "
                "name, then tick that its text has nothing private.")
_NAME_TOKEN = "[NAME-MODEL]"
_SHORT_OF_MEMORY = "the machine had "
_SHORT_OF_CARD = "the graphics card had "
_BEFORE_THE_CHECK = "Names not checked: this read is from before the name check; press Read again"
_sleep, _clock = time.sleep, time.monotonic
NAMES_RAM_GB = 3.3
NAMES_CARD_MB = 3500


def _names_hold_sentence(why: str) -> str:
    if why.startswith((_SHORT_OF_MEMORY, _SHORT_OF_CARD)):
        from doublecheck.reader.scan import engine

        return f"Names not checked: close {engine.CLOSE_FIRST} and press Read again"
    return f"Names not checked: {why.rstrip('.')}; press Read again"


def names_held(run: dict[str, object] | None) -> str:
    if not isinstance(run, dict) or run.get("state") != "done":
        return ""
    said = run.get("names_held")
    if isinstance(said, str) and said:
        return said
    if "name_check" in run:
        return ""
    look = run.get("second_look")
    if not isinstance(look, str) or not look:
        return _BEFORE_THE_CHECK
    if not look.startswith(_NOT_RUN):
        return ""
    why = look[len(_NOT_RUN):]
    return "" if why == "scans are switched off for this run" else _names_hold_sentence(why)


def name_check_of(run: dict[str, object]) -> str:
    said = run.get("name_check")
    if said in ("ran", "did not run"):
        return str(said)
    look = run.get("second_look")
    return "ran" if isinstance(look, str) and look and not look.startswith(_NOT_RUN) else "did not run"


def _card_free_mb() -> int | None:
    try:
        got = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20, check=False)
        return int(got.stdout.strip().splitlines()[0])
    except Exception:
        return None


def _no_room(engine: object, any_card: bool = False) -> str:
    try:
        ram = float(engine.free_gb())
    except Exception:
        ram = None
    if ram is not None and ram < NAMES_RAM_GB:
        return f"{_SHORT_OF_MEMORY}{ram:.2f} GB of memory free and the names check needs {NAMES_RAM_GB:.2f} GB to start"
    card = None if any_card else _card_free_mb()
    if card is not None and card < NAMES_CARD_MB:
        return f"{_SHORT_OF_CARD}{card:,} MB free and the names check needs {NAMES_CARD_MB:,} MB to start"
    return ""


def _room_after_wait(engine: object, began: float | None = None, **own: bool) -> str:
    from doublecheck.reader.scan import phased

    why, began = _no_room(engine, **own), (_clock() if began is None else began)
    while why:
        left = phased.WAIT_S - (_clock() - began)
        if left <= 0:
            break
        _sleep(max(0.0, min(phased.POLL_S, left)))
        why = _no_room(engine, **own)
    return why


def _open_names_model(alone: bool = False) -> tuple[object | None, str]:
    own = {"any_card": True} if alone else {}
    from doublecheck.reader.privacy.names_check import LlamaNames
    from doublecheck.reader.scan import engine, home
    from doublecheck.reader.scan.engines import loopback_only

    loopback_only()

    runner, model = home.runner(), home.model_dir() / engine.MODEL
    if engine.SWAP is not None:
        runner, model = engine.RUNNER, engine.MODEL_DIR / engine.MODEL
    if not runner.is_file():
        return None, NO_RUNNER
    if not model.is_file():
        return None, NO_MODEL
    if engine.SWAP is not None:
        from doublecheck.reader.scan.engines import sha256

        if sha256(model) != engine.MODEL_SHA[engine.MODEL]:
            return None, "the model file differs from its recorded hash"
    from doublecheck.reader.scan import phased, turn

    began = _clock()
    held = turn.take(phased.WAIT_S, sleep=_sleep, clock=_clock)
    if held is None:
        return None, turn.BUSY

    try:
        why = _room_after_wait(engine, began, **own)
        if why:
            held.release()
            return None, why
        try:
            names = LlamaNames(runner.parent, model, **own)
        except Exception:
            held.release()
            return None, "the model server did not start"
    except BaseException:
        held.release()
        raise
    stop = names.close

    def close() -> None:
        try:
            stop()
        finally:
            held.release()

    names.close = close
    return names, ""


_AROUND_A_NAME = re.compile(
    r"\(hidden\)|(?:CR|DR)?@[a-z]+(?:CR|DR)?|(?<![\d,.])\(?-?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\)?(?!\d)|\$\s?\d+(?:,\d{3}(?!\d))*"
    r"|(?<![\d-])(?:(?:19|20)\d{2}-\d{2}-\d{2}|(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])-(?:19|20)?\d{2})(?![\d-])")
_NUMBER = re.compile(r"(?:(?<![A-Za-z])(?:CR|DR)\s?)?\d+(?:(?i:st|nd|rd|th)\b|\s?(?:CR|DR)(?![A-Za-z]))?")
_NOT_IN_A_NAME = re.compile(rf"{_NUMBER.pattern}|[$|:*#/()]+")
_ID_WORDS = r"acc(?:oun)?t|acct|a/c|id|ident\w*|routing|aba|card|ssn|ein|itin|tin"
_LONG_NUMBER = r"\d(?:-?\d){4,}"
_TO_ITS_NUMBER = r"(?:[\s.,:;#*()x/-]|(?<![a-z])(?:no|num|nbr|number|ending|ends|in|is)(?![a-z]))*"
_ID_NUMBER = re.compile(
    rf"(?:#|(?<![a-z])(?:{_ID_WORDS})s?(?![a-z])){_TO_ITS_NUMBER}{_LONG_NUMBER}|{_LONG_NUMBER}[\s(]*(?:{_ID_WORDS})(?![a-z])(?!{_TO_ITS_NUMBER}\d)"
    rf"|\d{{9,}}|(?=(?:-?\d){{5}})\d+(?:-\d+)+|(?<![a-z])(?!cr|dr)[a-z]{{1,2}}{_LONG_NUMBER}", re.IGNORECASE)
_AFTER_A_NAME = {"jr", "sr", "ii", "iii", "iv", "esq", "md", "dds", "cpa", "phd"}


def _cut_numbers(part: str) -> list[str]:
    ids = [m.span() for m in _ID_NUMBER.finditer(part)]
    pieces, at = [], 0
    for m in (_NUMBER if ids else _NOT_IN_A_NAME).finditer(part):
        if not any(a < m.end() and m.start() < b for a, b in ids):
            pieces.append(part[at:m.start()])
            at = m.end()
    return [*pieces, part[at:]]


def _answer_names(names: list[str], whole: bool = True) -> list[str]:
    found = []
    for name in names:
        for part in _AROUND_A_NAME.split(name):
            for piece in _cut_numbers(part):
                p = piece.strip(" \t.,'\"-")
                if p.lower() == "hidden" or not (_ID_NUMBER.search(p) or len(re.findall(r"[^\W\d_]", p)) >= 2):
                    continue
                alone = _HOLDER_FILLER if whole else _HOLDER_FILLER | _AFTER_A_NAME
                if whole and p == name.strip(" \t.,'\"-") or not (_PERSON_LEAD.fullmatch(p) or _LABEL_AHEAD.fullmatch(p + ":") or _ID_LABEL.fullmatch(p)
                                                                 or all(w.lower() in alone for w in p.split())):
                    found.append(p)
    return found


def _find_names(names: list[str], alone: bool = False) -> re.Pattern[str] | None:
    pattern = "|".join(("(?-i:(?![a-z]))" if alone and n[:1].isupper() else "") + (r"(?<!\d)(?<!\d\.)" if n[:1].isdigit() else "") + re.escape(n)
                       + (r"(?!\d|\.\d)" if n[-1:].isdigit() else "") for n in sorted(set(names), key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z])(?:{pattern})(?![A-Za-z])", re.IGNORECASE) if pattern else None


def _mask_names(lines: list[str], masks: list[dict[str, object]], names: list[str],
                keep: dict[int, list[tuple[int, int]]] | None = None, alone: bool = False) -> int:
    find = _find_names(names, alone)
    return _mask_matching(lines, masks, find, _NAME_TOKEN, "NAME", "model", keep=keep) if find is not None else 0


def _mask_matching(lines: list[str], masks: list[dict[str, object]], find: re.Pattern[str], token: str, kind: str, rule: str,
                   skip: re.Pattern[str] | None = None, keep: dict[int, list[tuple[int, int]]] | None = None) -> int:
    made = 0
    for i, line in enumerate(lines):
        if skip is not None and skip.search(line):
            continue
        guarded = [m.span() for m in _MARK.finditer(line)]
        guarded += (keep or {}).get(i, [])
        spans = [m.span("x") if "x" in find.groupindex else m.span() for m in find.finditer(line)]
        spans = [(a, b) for a, b in spans if not any(a < e and s < b for s, e in guarded)]
        if not spans:
            continue
        out, at = [], 0
        moves: list[tuple[int, int]] = []
        for a, b in spans:
            out.append(line[at:a])
            out.append(token)
            at = b
            moves.append((b, len(token) - (b - a)))
        out.append(line[at:])
        for mk in (m for m in masks if m["line"] == i):
            s, e = int(mk["start"]), int(mk["end"])
            mk["start"] = s + sum(d for pos, d in moves if pos <= s)
            mk["end"] = e + sum(d for pos, d in moves if pos <= s)
        new_line, pos = "".join(out), 0
        for _ in spans:
            pos = new_line.index(token, pos)
            masks.append({"line": i, "start": pos, "end": pos + len(token), "kind": kind, "rule": rule})
            pos += len(token)
            made += 1
        lines[i] = new_line
    masks.sort(key=lambda m: (m["line"], m["start"]))
    return made


_STREET = re.compile(
    r"(?<![\w$.,/-])\d{1,6}\s+(?:[NSEW]{1,2}\.?\s+)?(?:(?:[A-Za-z][A-Za-z.'-]*|\d{1,3}(?:st|nd|rd|th))\s+){0,3}?"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Dr(?:ive)?|Lane|Ln|Court|Ct|Way|Place|Pl|Parkway|Pkwy|Highway|Hwy|Circle|Cir|"
    r"Terrace|Ter|Trail|Trl|Square|Sq)\b\.?(?:\s+(?:NE|NW|SE|SW|N|S|E|W)\b\.?)?"
    r"(?:[,\s]+(?:Apt|Apartment|Suite|Ste|Unit|Fl|Floor|#)\.?\s*[\w-]+)?", re.IGNORECASE)
_AMOUNT_LINE = re.compile(r"\d[\d,]*\.\d{2}\b")
_ADDRESS_TOKEN = "[ADDR-STREET]"
_STAMP = re.compile(r",*\s*f\d+(?:\s+[ps]\d+)?\s+r\d+\s*$")
_CITY = re.compile(r"^\s*\"?(?P<x>[A-Za-z][A-Za-z .'-]{0,40}?,?\s+[A-Za-z]{2}\.?(?:\s+\d{5}(?:-\d{4})?)?)"
                   r"(?P<zip>\s+\[[^\[\]\n]{1,40}\])?\"?\s*[.,]*\s*$")
_TOWN = (r"(?P<x>[A-Z][A-Za-z'-]+(?:[ ][A-Z][A-Za-z'-]+){0,2}(?:,?[ ]+[A-Z]{2}\b(?:[ ]+\d{5}(?:-\d{4})?(?!\d))?)?)"
         r"(?=\s*(?:[.,;:)\"]|$)|\s+[a-z])")
_TOWN_BESIDE = re.compile(r"\[ADDR-STREET\]\s*,\s*" + _TOWN)
_TOWN_UNDER = re.compile(r"^\s*\"?" + _TOWN)
_PO_BOX = re.compile(r"\bP\.?\s*O\.?\s*Box\b|\bpost\s+office\s+box\b", re.IGNORECASE)
_BANK_NAME = re.compile(r"\b(?:bank|credit\s+union|card\s+services|fcu)\b|\bN\.\s?A\.?(?![\w.])", re.IGNORECASE)
_HOLDER_FILLER = {"llc", "inc", "inc.", "co", "co.", "corp", "corp.", "ltd", "dba", "the", "and", "&", "pllc", "pc", "lp", "llp",
                  "attn", "attn:", "attention"}


_LABEL_AHEAD = re.compile(r"^\s*(?:(?:employee|employer|customer|member|recipient|taxpayer|spouse|payee|tenant|patient)(?:'s)?(?:\s+name)?|name|"
                          r"(?:account|card)\s*holder|bill(?:ed)?\s+to|ship\s+to|sold\s+to|prepared\s+for)\s*:", re.IGNORECASE)


def _bare(line: str) -> str:
    return _STAMP.sub("", line).strip().strip(",").strip().strip('"').strip()


def _city_line(line: str) -> re.Match[str] | None:
    m = _CITY.match(_bare(line))
    return m if m and (re.search(r"\d{5}", m.group("x")) or m.group("zip")) and not _AMOUNT_LINE.search(line) else None


def _street_line(line: str) -> bool:
    if _PO_BOX.search(line):
        return False
    return _ADDRESS_TOKEN in line or (bool(re.search(r"\[(?:ID_ADDR[^\]]*|[A-Z0-9]{1,8}-ADDR)\]", line))
                                      and _city_line(line) is None)


_STREET_ENDS = re.compile(r"\[(?:ADDR-STREET|[A-Z0-9]{1,8}-ADDR)\][\s,.\"]*$")


def _town_under_street(lines: list[str], i: int) -> bool:
    return i > 0 and bool(_STREET_ENDS.search(_STAMP.sub("", lines[i - 1]))
                          and re.match(r"\s*\"?\[[A-Z0-9]{1,8}-ADDR\][^A-Za-z]*[A-Za-z]", _STAMP.sub("", lines[i])))


def _mask_on_line(lines: list[str], masks: list[dict[str, object]], i: int, find: re.Pattern[str], token: str, kind: str,
                  rule: str) -> int:
    mine = [m for m in masks if m["line"] == i]
    rest = [m for m in masks if m["line"] != i]
    for m in mine:
        m["line"] = 0
    one = [lines[i]]
    made = _mask_matching(one, mine, find, token, kind, rule)
    lines[i] = one[0]
    for m in mine:
        m["line"] = i
    masks[:] = sorted(rest + mine, key=lambda m: (m["line"], m["start"]))
    return made


def _mask_addresses(lines: list[str], masks: list[dict[str, object]]) -> int:
    made = _mask_matching(lines, masks, _STREET, _ADDRESS_TOKEN, "ADDRESS", "street", skip=_AMOUNT_LINE)
    for i in range(len(lines) - 1):
        if _street_line(lines[i]) and not _town_under_street(lines, i) and _city_line(lines[i + 1]):
            text = _city_line(lines[i + 1]).group("x")
            made += _mask_on_line(lines, masks, i + 1, re.compile(re.escape(text)), "[ADDR-CITY]", "ADDRESS", "city")
    for i, line in enumerate(lines):
        for at, find in ((i, _TOWN_BESIDE), (i + 1, _TOWN_UNDER)):
            if _ADDRESS_TOKEN not in line or at == len(lines) or (at > i and not _STREET_ENDS.search(_STAMP.sub("", line))):
                continue
            town = find.search(lines[at])
            comma = at == i or _STAMP.sub("", line).rstrip(' "').endswith(",")
            if town and (comma or re.match(r"\s*[.,;:)]", lines[at][town.end("x"):])) and not _no_town(town.group("x")):
                made += _mask_on_line(lines, masks, at, find, "[ADDR-CITY]", "ADDRESS", "city")
    return made


def _no_town(text: str) -> bool:
    from doublecheck.reader.privacy.words import BUSINESS, COMMON

    return any(w in BUSINESS or w in COMMON for w in re.findall(r"[a-z']{3,}", text.lower()))


def _holder_names(lines: list[str]) -> list[str]:
    found: list[str] = []
    for i, line in enumerate(lines):
        if not _street_line(line) or _town_under_street(lines, i):
            continue
        for j in (i - 1, i - 2):
            if j < 0 or lines[j] == SECOND_READING or _street_line(lines[j]):
                break
            bare = _bare(lines[j])
            if not bare or _BANK_NAME.search(_MARK.sub(" ", bare)) or re.search(r"\d", _MARK.sub(" ", bare)) or len(_MARK.sub(" [m] ", bare).split()) > 6:
                break
            for part in _MARK.split(bare)[::2]:
                run = " ".join(_LABEL_AHEAD.sub("", part).replace(",", " ").split())
                if sum(c.isalpha() for c in run) >= 3 and not all(w.lower() in _HOLDER_FILLER for w in run.split()):
                    found.append(run)
    return list(dict.fromkeys(found))


def _mask_holders(lines: list[str], masks: list[dict[str, object]], names: list[str]) -> int:
    pattern = "|".join(r"\s+".join(re.escape(w) for w in n.split()) for n in sorted(set(names), key=len, reverse=True))
    if not pattern:
        return 0
    find = re.compile(rf"(?<![A-Za-z])(?:{pattern})(?![A-Za-z])", re.IGNORECASE)
    return _mask_matching(lines, masks, find, "[NAME-HOLDER]", "NAME", "holder")


def _mask_spans(lines: list[str], masks: list[dict[str, object]], i: int, spans: list[tuple[int, int, str, str]], rule: str) -> int:
    line, made = lines[i], []
    guarded = [m.span() for m in _MARK.finditer(line)]
    spans = sorted(s for s in spans if not any(s[0] < e and a < s[1] for a, e in guarded))
    out, at, moved = [], 0, 0
    moves: list[tuple[int, int]] = []
    for a, b, token, kind in spans:
        if a < at:
            continue
        out += [line[at:a], token]
        made.append({"line": i, "start": a + moved, "end": a + moved + len(token), "kind": kind, "rule": rule})
        moved += len(token) - (b - a)
        moves.append((b, moved))
        at = b
    for m in masks:
        if m["line"] == i:
            by = next((d for pos, d in reversed(moves) if pos <= int(m["start"])), 0)
            m["start"], m["end"] = int(m["start"]) + by, int(m["end"]) + by
    lines[i] = "".join(out) + line[at:]
    masks[:] = sorted([*masks, *made], key=lambda m: (m["line"], m["start"]))
    return len(made)


_PERSONS_NUMBER, _TAX_NUMBER = re.compile(r"\[(?:SSN|ITIN)\b"), re.compile(r"\[(?:SSN|ITIN|EIN)\b")
_WHOLE_AMOUNT = re.compile(r"\s*[-(]?\$?\d[\d,]{0,8}\)?\s*")


def _amount_row(line: str) -> bool:
    return bool(_AMOUNT_LINE.search(line) or any(_WHOLE_AMOUNT.fullmatch(line, a, b) for a, b in _field_spans(line)))


def _mask_people(lines: list[str], masks: list[dict[str, object]], ident: object) -> int:
    from doublecheck.reader.privacy.people import BUSINESS, People, for_identity

    people, made = for_identity(ident) if ident is not None else People(), 0
    for i, line in enumerate(lines):
        if line == SECOND_READING:
            continue
        # A name in no list may be a shop on a row with an amount, so it is left there unless a person's number is beside it.
        spans, at, view = [], 0, identity_swap.view(line)
        writing = bool(_PERSONS_NUMBER.search(line)) or not _amount_row(line)
        numbered = writing and bool(_TAX_NUMBER.search(line))
        cells = view.split(identity_swap.SEAM)
        if numbered and not any(len(c[a:b].split()) > 1 for c in cells for a, b, _ in people.people_at(c)):
            cells = [view.replace(identity_swap.SEAM, ",")]
        for cell in cells:
            found = [(a, b) for a, b, _ in people.people_at(cell, unknown=writing)
                     if not any(w in BUSINESS for w in re.findall(r"[a-z']+", cell[a:b].lower()))
                     and not re.fullmatch(r"code\s+[a-z]{1,2}", cell[a:b].strip(), re.IGNORECASE)]
            if numbered or len(re.findall(r"(?<![A-Za-z])[a-z]{2,}", _MARK.sub(" ", cell))) >= 2:
                found += [s for s in people.unknown_at(cell) if not any(s[0] < b and a < s[1] for a, b in found)]
            for a, b in found:
                ends = [m.span() for m in _COLUMN_MARK.finditer(line, at + a, at + b)]
                ends = sorted(ends + [(k, k + 1) for k in range(at + a, at + b) if view[k] == identity_swap.SEAM])
                for x, y in zip([at + a, *(e for _, e in ends)], [*(s for s, _ in ends), at + b], strict=True):
                    if ends:
                        x, y = x + len(line[x:y]) - len(line[x:y].lstrip(" ,;")), y - len(line[x:y]) + len(line[x:y].rstrip(" ,;"))
                    if x < y:
                        spans.append((x, y, "[NAME-PARTY]", "NAME"))
            at += len(cell) + 1
        made += _mask_spans(lines, masks, i, spans, "people") if spans else 0
    return made


def _mask_first_names(pages: list[dict[str, object]], ident: object) -> int:
    from doublecheck.reader.privacy import first_names
    from doublecheck.reader.privacy.people import People, for_identity

    people, seam, made = for_identity(ident) if ident is not None else People(), identity_swap.SEAM, 0
    found = {w for pg in pages for line in pg["lines"] for _, _, w in first_names.paid(identity_swap.view(line), people, seam)}
    for pg in pages if found else ():
        for i, line in enumerate(pg["lines"]):
            spans = [(a, b, "[NAME-PARTY]", "NAME") for a, b, w in first_names.named(identity_swap.view(line), people, seam) if w in found]
            made += _mask_spans(pg["lines"], pg["masks"], i, spans, "people") if spans else 0
    return made


MAY_BE_A_NAME = "This may be a person's name"


def _hold_first_names(pages: list[dict[str, object]], ident: object) -> int:
    from doublecheck.reader.privacy import first_names
    from doublecheck.reader.privacy.people import People, for_identity

    people, held = for_identity(ident) if ident is not None else People(), 0
    for pg in pages:
        for i, line in enumerate(pg["lines"]):
            if line != SECOND_READING and first_names.maybe(identity_swap.view(line), people, identity_swap.SEAM):
                pg.setdefault("held", []).append({"line": i, "reason": MAY_BE_A_NAME})
                held += 1
    return held


def _mask_doubts(lines: list[str], masks: list[dict[str, object]], ident: object) -> int:
    made = 0
    for i, (_, where) in identity_swap.places(lines, ident).items():
        spans = [(a, b, _DOUBT_TOKEN.get(kind := identity_swap._mask_for(why[0]), "[NAME-PARTY]"), kind) for a, b, why in where]
        made += _mask_spans(lines, masks, i, spans, "named") if spans else 0
    return made


_DOUBT_TOKEN = {"ADDRESS": _ADDRESS_TOKEN, "EMAIL": "[ID_EMAIL-]", "PHONE": "[ID_PHONE-]"}

_INDN = re.compile(r"\bINDN\s*:\s*(?P<x>[A-Za-z][^,\n]{0,60}?)(?=\s*(?:\bCO\s*ID\b|,|$))", re.IGNORECASE)
_PAY_APP = re.compile(
    r"\b(?:zelle|venmo|cash\s*app|paypal)\b(?:\s+(?:payment|pmt|instant|transfer|xfer|inst))*\s+(?:to|from)\s+"
    r"(?P<x>[A-Za-z][A-Za-z'.\-]*(?:\s+[A-Za-z][A-Za-z'.\-]*){0,3}?)"
    r"(?=\s+(?:conf(?:irmation)?\b|conf#|for\b|on\b|ref\b|id\b)|\s*[,;#$@]|\s+[-(]?\$?\d|\s*$)", re.IGNORECASE)
_EMAIL_ANY = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?![\w-])")


def _mask_parties(lines: list[str], masks: list[dict[str, object]]) -> int:
    made = _mask_matching(lines, masks, _EMAIL_ANY, "[ID_EMAIL-]", "EMAIL", "email")
    made += _mask_matching(lines, masks, _INDN, "[NAME-PARTY]", "NAME", "indn")
    return made + _mask_matching(lines, masks, _PAY_APP, "[NAME-PARTY]", "NAME", "pay-app")


_HAND = "HAND"


def _box_hits(original: Path, page: int, box: list[float]) -> list[tuple[str, str, int]]:
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(original))
    except Exception:
        return []
    try:
        if not 1 <= page <= len(pdf):
            return []
        sheet = pdf[page - 1]
        textpage = sheet.get_textpage()
        left, bottom, right, top = sheet.get_bbox()
        width, height = right - left, top - bottom
        turn = int(sheet.get_rotation()) % 360
        x0, y0, x1, y1 = (float(v) for v in box)
        rows: list[list[tuple[str, int, int]]] = [[]]
        word, inside, total = "", 0, 0
        for i in range(textpage.count_chars()):
            ch = textpage.get_text_range(i, 1)
            if not ch.strip():
                if word:
                    rows[-1].append((word, inside, total))
                    word, inside, total = "", 0, 0
                if ch in "\r\n" and rows[-1]:
                    rows.append([])
                continue
            l, b, r, t = textpage.get_charbox(i, loose=True)
            u, v = ((l + r) / 2 - left) / width, ((b + t) / 2 - bottom) / height
            px, py = {0: (u, 1 - v), 90: (v, u), 180: (1 - u, v), 270: (1 - v, 1 - u)}.get(turn, (u, 1 - v))
            word, total = word + ch, total + 1
            inside += int(r > l and t > b and x0 <= px <= x1 and y0 <= py <= y1)
        if word:
            rows[-1].append((word, inside, total))
        hits = []
        for row in rows:
            text = " ".join(w for w, _, _ in row)
            for j, (w, ins, tot) in enumerate(row):
                if tot and ins * 2 >= tot and any(c.isalnum() for c in w):
                    hits.append((w, text, sum(1 for o, _, _ in row[:j] if o == w)))
        return hits
    except Exception:
        return []
    finally:
        pdf.close()


def box_words(original: Path, page: int, box: list[float]) -> list[str]:
    return list(dict.fromkeys(w for w, _, _ in _box_hits(original, page, box)))


def _skeleton(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _MARK.sub("", text.lower()))


def mask_picture_boxes(original: Path, run: dict[str, object], edits: list[dict[str, object]], text: str) -> tuple[str, int, list[int]]:
    from difflib import SequenceMatcher

    waiting: list[int] = []
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if re.fullmatch(r"\[page \d+\]", line)]
    made = 0
    for page in (p for p in run.get("pages", []) if not p.get("flagged")):
        n = page["n"]
        boxes = [e for e in edits if e.get("op") == "add_mask" and "box" in e and "line" not in e and e.get("page") == n]
        if not boxes:
            continue
        if page.get("scanned"):
            last = max(int(e.get("n", 0)) for e in boxes)
            if not any(e.get("op") == "add_mask" and "line" in e and e.get("page") == n and int(e.get("n", 0)) > last
                       for e in edits):
                waiting.append(int(n))
            continue
        at = next((k for k in starts if lines[k] == f"[page {n}]"), None)
        if at is None:
            continue
        end = next((k for k in starts if k > at), len(lines))
        block = lines[at + 1:end]
        for e in boxes:
            kind = str(e.get("kind") or "NAME")
            for word, row, j in _box_hits(original, int(page.get("pic") or n), list(e["box"])):
                find = re.compile("(?<![A-Za-z0-9])" + re.escape(word) + "(?![A-Za-z0-9])")
                where = [i for i, line in enumerate(block) if any(_unmasked(line, m.span()) for m in find.finditer(line))]
                if not where:
                    continue
                i = max(where, key=lambda i: SequenceMatcher(None, _skeleton(row), _skeleton(block[i])).ratio())
                spans = [m.span() for m in find.finditer(block[i]) if _unmasked(block[i], m.span())]
                a, b = spans[min(j, len(spans) - 1)]
                block[i] = block[i][:a] + f"[{kind}-{_HAND}]" + block[i][b:]
                made += 1
        lines[at + 1:end] = block
    return "\n".join(lines), made, sorted(waiting)


def _unmasked(line: str, span: tuple[int, int]) -> bool:
    return not any(span[0] < m.end() and m.start() < span[1] for m in _MARK.finditer(line))


def picture_boxes_need_text(run: dict[str, object], edits: list[dict[str, object]]) -> list[int]:
    return mask_picture_boxes(Path("."), {"pages": [p for p in run.get("pages", []) if p.get("scanned")]}, edits, "")[2]


_PERSON_HEAD = re.compile(r"\b(?:name|customer|client|payer|payee|recipient|bill\s*to|ship\s*to|cardholder|card\s*holder|"
                          r"employee|e-?mail|phone|mobile|address|street)\b", re.IGNORECASE)
_KEEP_HEAD = re.compile(r"\b(?:merchant|vendor|descriptor|product|item|plan|bank)\b", re.IGNORECASE)
_CHART_HEAD = re.compile(r"\b(?:accounts?|acct|type|class|category)\b", re.IGNORECASE)
_TB_HEAD = (re.compile(r"^debit\b", re.IGNORECASE), re.compile(r"^credit\b", re.IGNORECASE))
_BARE_NAME = re.compile(r"^(?:full\s+)?name$", re.IGNORECASE)
_LIST_TYPE = re.compile(r"^(?:(?:account|detail)\s+)?type$", re.IGNORECASE)
_LEDGER_HEAD = re.compile(r"\b(?:date|transaction|num|memo|split)\b", re.IGNORECASE)
_DATE_HEAD = re.compile(r"\bdate\b", re.IGNORECASE)
_MOVE_HEAD = re.compile(r"\b(?:amount|debit|credit|num|transaction\s+type)\b", re.IGNORECASE)
_ROW_TAG = re.compile(r"\s+p\d+ r\d+\s*$")
_TAG_FIELD = re.compile(r"f\d+(?:\s+[ps]\d+)?\s+r\d+", re.IGNORECASE)


TABLE_SUFFIXES = (".csv", ".xlsx", ".xls")


def _column_kind(head: str) -> str | None:
    h = _MARK.sub("", head).strip().strip('"')
    if not h or _KEEP_HEAD.search(h) or _CHART_HEAD.search(h) or not _PERSON_HEAD.search(h):
        return None
    low = h.lower()
    return ("ID_EMAIL" if re.search(r"e-?mail", low) else "ID_PHONE" if re.search(r"phone|mobile", low)
            else "ID_ADDR" if re.search(r"address|street", low) else "NAME")


def _field_spans(line: str) -> list[tuple[int, int]]:
    spans, i, n = [], 0, len(line)
    while i <= n:
        if i < n and line[i] == '"':
            j = i + 1
            while j < n and not (line[j] == '"' and (j + 1 >= n or line[j + 1] != '"')):
                j += 2 if line[j] == '"' else 1
            spans.append((i + 1, j))
            i = line.find(",", j)
        else:
            k = line.find(",", i)
            spans.append((i, n if k < 0 else k))
            i = k
        if i < 0:
            break
        i += 1
    return spans


def _header(line: str, spans: list[tuple[int, int]]) -> tuple[dict[int, str], bool, set[int]] | None:
    heads = {k: kind for k, (a, b) in enumerate(spans) if (kind := _column_kind(line[a:b]))}
    if any(_AMOUNT_LINE.search(line[a:b]) for a, b in spans):
        return None
    fields = [_ROW_TAG.sub("", _MARK.sub("", line[a:b])).strip().strip('"').strip() for a, b in spans]
    real = [f for f in fields if f and not _TAG_FIELD.fullmatch(f)]
    if len(real) == 1 and not all(fields):
        return None
    chart, chart_cols = False, set()
    if len(real) >= 2 and (any(_CHART_HEAD.search(f) for f in real)
                           or all(any(t.search(f) for f in real) for t in _TB_HEAD)):
        chart = True
        chart_cols = {k for k, f in enumerate(fields) if f and _CHART_HEAD.search(f)}
        bare = [k for k, v in heads.items() if v == "NAME" and _BARE_NAME.match(fields[k])]
        if (len(bare) == len(heads) == 1 and any(_LIST_TYPE.match(f) for f in fields)
                and not any(_LEDGER_HEAD.search(f) for f in fields)):
            heads = {}
            chart_cols |= set(bare)
    if (len(real) >= 2 and any(_DATE_HEAD.search(f) for f in real) and any(_MOVE_HEAD.search(f) for f in real)
            and all(v == "NAME" for v in heads.values())):
        chart = True
        heads = {k: v for k, v in heads.items() if v != "NAME"}
    return heads, chart, chart_cols


_PERSON_LEAD = re.compile(r"\b(?:(?:loans?|notes?|advances?)\s+(?:payable\s+|receivable\s+)?(?:from|to)|due\s+(?:to|from)"
                          r"|(?:shareholder|officer|member|partner|owner|employee)\s+(?:loans?|advances?|draws?"
                          r"|distributions?|contributions?|capital))\b[\s:-]*", re.IGNORECASE)


def chart_fields(lines: list[str]) -> dict[int, list[tuple[int, int]]]:
    out: dict[int, list[tuple[int, int]]] = {}
    cols: set[int] | None = None
    for i, line in enumerate(lines):
        spans = _field_spans(line)
        if cols is None:
            head = _header(line, spans)
            if head is None:
                continue
            if not head[1]:
                if head[0]:
                    return {}
                continue
            cols = head[2]
            continue
        got = [(a, a + m.end()) if (m := _PERSON_LEAD.search(line[a:b])) else (a, b)
               for a, b in (spans[k] for k in sorted(cols) if k < len(spans))]
        if got:
            out[i] = got
    return out


def _mask_columns(lines: list[str], masks: list[dict[str, object]]) -> int:
    made, cols, chart = 0, {}, False
    for i, line in enumerate(lines):
        spans = _field_spans(line)
        if not cols and not chart:
            head = _header(line, spans)
            if head is None:
                continue
            cols, chart, _ = head
            continue
        for k in sorted((k for k in cols if k < len(spans)), reverse=True):
            a, b = spans[k]
            if not line[a:b].strip() or _MARK.fullmatch(line[a:b].strip()):
                continue
            token = f"[{cols[k]}-COLUMN]"
            inside = [m for m in masks if m["line"] == i and a <= int(m["start"]) and int(m["end"]) <= b]
            for m in inside:
                masks.remove(m)
            shift = len(token) - (b - a)
            for m in (m for m in masks if m["line"] == i and int(m["start"]) >= b):
                m["start"], m["end"] = int(m["start"]) + shift, int(m["end"]) + shift
            line = line[:a] + token + line[b:]
            masks.append({"line": i, "start": a, "end": a + len(token), "kind": _kind_of(token[1:-1]), "rule": "column"})
            made += 1
        lines[i] = line
    masks.sort(key=lambda m: (m["line"], m["start"]))
    return made


_MONEY_FIGURE = re.compile(r"\(?-?\$?\s?\d{1,3}(?:,\d{3})*\.\d{2}\)?")
_ID_LABEL = re.compile(rf"\b(?:{_ID_WORDS})\b|#", re.IGNORECASE)
_HELD = "SCAN-HELD"
NOT_AGREED = "The two readers did not agree on this line"


def _model_lines(out: Path, page: int) -> list[str] | None:
    for path in (Path(out) / "work.scan-held" / "state").glob(f"*-p{page}.json"):
        try:
            got = json.loads(path.read_text(encoding="utf-8")).get("lines")
        except (OSError, ValueError):
            return None
        return [str(x) for x in got] if isinstance(got, list) else None
    return None


def _keep_amounts(out: Path, pages: list[dict[str, object]]) -> int:
    kept = 0
    for page in pages:
        pic = page.get("pic")
        if not page.get("scanned") and "second_from" not in page or not isinstance(pic, int):
            continue
        lines: list[str] = page["lines"]
        first = int(page.get("second_from", 0))
        raw = _model_lines(out, pic)
        if raw is None or len(raw) != len(lines) - first:
            continue
        masks: list[dict[str, object]] = page["masks"]
        for j, source in enumerate(raw):
            i = first + j
            marks = sorted((m for m in masks if m["line"] == i), key=lambda m: int(m["start"]))
            held = [m for m in marks if lines[i][int(m["start"]):int(m["end"])] == f"[{_HELD}]"]
            if not held or _ID_LABEL.search(_MARK.sub(" ", lines[i])):
                continue
            gaps = _gaps_of(lines[i], marks, source)
            if gaps is None:
                continue
            for mk, text in reversed(list(zip(marks, gaps))):
                figure = text.strip()
                if mk not in held or not _MONEY_FIGURE.fullmatch(figure):
                    continue
                s, e = int(mk["start"]), int(mk["end"])
                lines[i] = lines[i][:s] + figure + lines[i][e:]
                masks.remove(mk)
                for other in (m for m in masks if m["line"] == i and int(m["start"]) >= e):
                    other["start"] = int(other["start"]) + len(figure) - (e - s)
                    other["end"] = int(other["end"]) + len(figure) - (e - s)
                kept += 1
    return kept


_ROW_DATE = re.compile(r"^\s*(?P<d>\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2}(?:\d{2})?)?|"
                       r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?)(?![\d/])",
                       re.IGNORECASE)
_CANON_AMOUNT = re.compile(r"-?\d+\.\d{2}")
_COLUMN_MARK = re.compile(r"(?:CR|DR)?@[a-z]+(?:CR|DR)?")
_LABEL = re.compile(r"^f\d+(?:\s+[ps]\d+)?\s+r\d+$")
_HEAD_DATE = re.compile(r"\b(?:date|created|posted|paid\s*on|transaction\s*date)\b", re.IGNORECASE)
_HEAD_AMOUNT = re.compile(r"\b(?:amount|net|gross|total)\b", re.IGNORECASE)
_HEAD_DEBIT, _HEAD_CREDIT = re.compile(r"\b(?:debit|withdrawal)s?\b", re.I), re.compile(r"\b(?:credit|deposit)s?\b", re.I)
_HEAD_DESC = re.compile(r"\b(?:description|descriptor|memo|merchant|type|details?)\b", re.IGNORECASE)
_HEAD_BALANCE = re.compile(r"\bbalance\b", re.IGNORECASE)


_MONEY_CELL = re.compile(r"\(?-?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\)?")
_PLAIN_MONEY = re.compile(r"(?<![\d,.])" + _MONEY_CELL.pattern)
_HEAD_SIDE = re.compile(r"\b(?:refund\w*|converted|fees?|tax\w*)\b", re.IGNORECASE)
_HEAD_STATUS = re.compile(r"\b(?:status|captured)\b", re.IGNORECASE)
_NOT_PAID = re.compile(r"^\s*(?:failed|false|declined)\s*$", re.IGNORECASE)
_DATE_TEXT = (r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2}(?:\d{2})?)?|"
              r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?)(?![\d/])")
_ANY_DATE = re.compile(rf"(?<![\w/]){_DATE_TEXT}", re.IGNORECASE)
_PERIOD_TAIL = re.compile(rf"^\s*(?:-|–|—|to|through|thru)\s*{_DATE_TEXT}", re.IGNORECASE)
_SUMMARY = re.compile(r"^\s*(?:new\s+balance|previous\s+balance|payment\s+due|minimum\s+payment|total|closing\s+date|"
                      r"statement(?!\s+credit))\b", re.IGNORECASE)
_SUMMARY_WHOLE = re.compile(r"^\s*(?:new\s+balance|previous\s+balance|payment\s+due(?:\s+date)?|minimum\s+payment(?:\s+due)?|"
                            r"total|closing\s+date|statement(?:\s+(?:closing\s+)?date|\s+period|\s+balance)?)\s*:?\s*$",
                            re.IGNORECASE)
_DAILY = re.compile(r"^\s*daily\s+(?:[a-z]+\s+){0,2}balances?\b", re.IGNORECASE)


def _money_value(text: str, card: bool = False) -> str | None:
    t = text.strip().strip('"').strip()
    core = re.sub(r"CR|DR", "", t, flags=re.IGNORECASE).strip() if t else ""
    if not core or not (_MONEY_CELL.fullmatch(core) or _MONEY_FIGURE.fullmatch(core)):
        return None
    up = t.upper()
    negative = t.startswith(("-", "(")) or "-" in t[:3] or t.endswith(")") or up.endswith("DR") or (card and up.endswith("CR"))
    digits = re.sub(r"[^\d.]", "", t)
    return ("-" if negative else "") + digits


def _signed(text: str) -> bool:
    return bool(re.search(r"[-()]|CR|DR", text, re.IGNORECASE))


def _row(k: int, date: str, description: str, amount: str | None, balance: str | None, reading: str) -> dict[str, object] | None:
    words = " ".join(description.split())
    if amount is None or _SUMMARY_WHOLE.match(words) or len(words) > _MAX_ROW_TEXT:
        return None
    return {"line": k, "date": date, "description": words, "amount": amount, "balance": balance, "reading": reading}


def _table_heads(fields: list[str]) -> dict[str, int]:
    heads: dict[str, int] = {}
    for name, rx in (("date", _HEAD_DATE), ("amount", _HEAD_AMOUNT), ("debit", _HEAD_DEBIT), ("credit", _HEAD_CREDIT),
                     ("desc", _HEAD_DESC), ("balance", _HEAD_BALANCE)):
        hits = [i for i, f in enumerate(fields) if rx.search(_MARK.sub("", f)) and not _ROW_DATE.match(f)]
        plain = [i for i in hits if not _HEAD_SIDE.search(fields[i])]
        if hits:
            heads[name] = (plain or hits)[0]
    return heads


def page_rows(lines: list[str], reading: str = "typed", kind: str | None = None) -> list[dict[str, object]]:
    kind = kind or account_kind(lines)
    card = kind == "card"
    rows: list[dict[str, object]] = []
    table: dict[str, int] = {}
    status: list[int] = []
    skip: set[int] = set()
    for k, line in enumerate(lines):
        spans = _field_spans(line)
        fields = [line[a:b].strip() for a, b in spans]
        if not table and len(fields) > 2:
            heads = _table_heads(fields)
            money = {heads[k] for k in ("amount", "debit", "credit") if k in heads}
            if "date" in heads and money and money != {heads["date"]}:
                table = heads
                status = [i for i, f in enumerate(fields) if _HEAD_STATUS.search(_MARK.sub("", f))]
                skip.add(k)
                continue
        if table and _ROW_DATE.match(fields[table["date"]] if table["date"] < len(fields) else ""):
            if any(i < len(fields) and _NOT_PAID.match(fields[i]) for i in status):
                skip.add(k)
                continue
            get = lambda name: fields[table[name]] if name in table and table[name] < len(fields) else ""
            date = _ROW_DATE.match(get("date"))
            amount = _money_value(get("amount"), card) if "amount" in table else None
            if amount is None and (get("debit") or get("credit")):
                debit, credit = _money_value(get("debit"), card), _money_value(get("credit"), card)
                amount = ("-" + debit.lstrip("-")) if debit and debit.strip("-0.") else credit
            got = _row(k, date.group("d"), get("desc"), amount,
                       _money_value(get("balance"), card) if "balance" in table else None, reading)
            if got:
                rows.append(got)
                skip.add(k)
    return sorted(rows + _line_rows(lines, reading, skip, kind), key=lambda r: int(r["line"]))


_SECTION = re.compile(r"^\s*(?P<s>deposits?|credits?|additions?|withdrawals?|debits?|checks?|payments?|fees?|service\s+fees?|"
                      r"purchases?|card\s+purchases?|electronic\s+withdrawals?|other\s+debits?)\b[^\d]{0,60}$", re.IGNORECASE)
_PLUS = re.compile(r"^(?:deposit|credit|addition)", re.IGNORECASE)
_TOTAL = re.compile(r"^\s*(?:sub)?total\b", re.IGNORECASE)
_MAX_CONTINUED = 4
_MAX_ROW_TEXT = (_MAX_CONTINUED + 1) * 80


def _heading_shaped(text: str) -> bool:
    return ":" not in text and "[" not in text and any(c.islower() for c in text) and len(text.split()) <= 8


def _line_parts(line: str, card: bool = False) -> tuple[str, list[str], bool]:
    fields = [line[a:b].strip() for a, b in _field_spans(line)]
    if len(fields) > 1 and _LABEL.match(fields[-1]):
        mark = _COLUMN_MARK.search(fields[0])
        if mark:
            cells = [f for f in fields[1:-1] if _money_value(f, card)]
            figures = [str(_money_value(f, card)) for f in cells]
            signed = bool(cells) and _signed(cells[0])
            head = fields[0]
            apart = re.search(r"(?:^|\s)(?P<s>-|–)\s*$", head[:mark.start()])
            if apart and figures:
                signed = True
                if not figures[0].startswith("-"):
                    figures[0] = "-" + figures[0]
                head = head[:apart.start("s")] + head[apart.end("s"):]
            return _COLUMN_MARK.sub(" ", head).strip(), figures, signed
        line = ",".join(f for f in fields[:-1] if f)
    view = _MARK.sub(lambda m: " " * len(m.group()), line)
    found = list(_PLAIN_MONEY.finditer(view))
    figures = [v for m in found if (v := _money_value(m.group(), card))]
    signed = bool(found) and _signed(found[0].group())
    after = re.match(r"\s*(CR|DR)\b", view[found[0].end():]) if found else None
    if after and figures:
        signed = True
        if (after.group(1) == "DR" or card) and not figures[0].startswith("-"):
            figures[0] = "-" + figures[0]
    return (line[:found[0].start()] if found else line).strip(), figures, signed


def _grid(line: str) -> bool:
    view = _bare(line)
    figures = len(_MONEY_CELL.findall(view))
    view = _COLUMN_MARK.sub(" ", _MONEY_CELL.sub(" ", _MARK.sub(" ", view)))
    dates = len(_ANY_DATE.findall(view))
    words = len(re.findall(r"[A-Za-z]{2,}", _ANY_DATE.sub(" ", view)))
    return dates >= 2 and figures >= 2 and abs(dates - figures) <= 1 and (words == 0 or (dates >= 3 and words <= 1))


def _line_rows(lines: list[str], reading: str, skip: set[int], kind: str = "other") -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    card = kind == "card"
    sign = ""
    open_row: dict[str, object] | None = None
    ledger = False
    for k, line in enumerate(lines):
        if k in skip:
            open_row = None
            continue
        text, figures, signed = _line_parts(line, card)
        plain = _MARK.sub(" ", text)
        if _DAILY.match(plain):
            ledger, open_row = True, None
            continue
        if ledger and not (not figures and _SECTION.match(plain)):
            continue
        if _TOTAL.match(text) or _SUMMARY.match(plain) or _grid(line):
            open_row = None
            continue
        date = _ROW_DATE.match(text)
        if date and _PERIOD_TAIL.match(text[date.end():]):
            open_row = None
            continue
        if date:
            open_row = {"line": k, "date": date.group("d"), "parts": [text[date.end():]], "more": 0}
        elif not figures and _SECTION.match(plain) and (open_row is None or _heading_shaped(text)):
            sign, open_row, ledger = ("+" if _PLUS.match(_SECTION.match(plain).group("s")) else "-"), None, False
            continue
        elif open_row is not None and not figures:
            open_row["more"] = int(open_row["more"]) + 1
            if int(open_row["more"]) > _MAX_CONTINUED:
                open_row = None
            elif text:
                open_row["parts"].append(text)
            continue
        elif open_row is not None:
            open_row["parts"].append(text)
        if open_row is None or not figures:
            continue
        amount = figures[0]
        if sign == "-" and kind == "bank" and not signed and not amount.startswith("-"):
            amount = "-" + amount
        got = _row(int(open_row["line"]), str(open_row["date"]), " ".join(str(p) for p in open_row["parts"]), amount,
                   figures[-1] if len(figures) > 1 else None, reading)
        if got:
            rows.append(got)
        open_row = None
    return rows


def _add_rows(pages: list[dict[str, object]]) -> int:
    found = 0
    kind = account_kind([str(x) for page in pages for x in page["lines"]])
    for page in pages:
        lines: list[str] = page["lines"]
        if page.get("flagged"):
            page["rows"] = []
            continue
        second = int(page.get("second_from", len(lines)))
        typed = [] if page.get("scanned") else page_rows(lines[:max(0, second - 1)] if "second_from" in page else lines,
                                                         kind=kind)
        rows = typed
        if not typed:
            start = second if "second_from" in page else 0
            rows = [{**r, "line": int(r["line"]) + start} for r in page_rows(lines[start:], "second", kind)]
        page["rows"] = rows
        found += len(rows)
    return found


def copy_rows(text: str) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    page, block = 0, []
    kind = account_kind(text.split("\n"))

    def flush() -> None:
        if not block:
            return
        cut = block.index(SECOND_READING) if SECOND_READING in block else len(block)
        rows = page_rows(block[:cut], kind=kind)
        if not rows and cut < len(block):
            rows = [{**r, "line": int(r["line"]) + cut + 1} for r in page_rows(block[cut + 1:], "second", kind)]
        out.extend({**r, "page": page} for r in rows)

    for line in text.split("\n"):
        m = re.fullmatch(r"\[page (\d+)\]", line)
        if m:
            flush()
            page, block = int(m.group(1)), []
        else:
            block.append(line)
    flush()
    return out


def _model_names(pages: list[dict[str, object]], mode: str, scanned: int = 0,
                 learned: dict[str, object] | None = None, ident: object = None, table: bool = False,
                 alone: bool = False) -> dict[str, object]:
    from doublecheck.reader.privacy.names_check import HIDDEN, flags, holders

    def shown(lines: list[str]) -> str:
        return _MARK.sub(HIDDEN, chr(10).join(lines))

    def charts(page: dict[str, object]) -> dict[int, list[tuple[int, int]]]:
        return chart_fields(page["lines"]) if table else {}

    def failed(why: str, ran: bool = False, checked: int = 0, made: int = 0) -> dict[str, object]:
        return {"ran": ran, "pages": checked, "masked": made, "say": _NOT_RUN + why, "unread": len(unread)}

    unread: set[int] = set()
    if mode == "off":
        return failed("scans are switched off for this run")
    todo = [p for p in pages if re.search(r"[A-Za-z]{2}", _MARK.sub("", "\n".join(p["lines"])))]
    if not todo:
        return {"ran": True, "pages": 0, "masked": 0,
                "say": "No page had text to check for names" if alone else "The local model checked names on 0 pages and masked 0"}
    model, why = _open_names_model(alone=True) if alone else _open_names_model()
    if model is None:
        return failed(why)
    checked = made = 0
    from_scans = 0
    keep: set[str] = set()
    dropped: set[str] = set()

    def kept_out(names: list[str]) -> list[str]:
        dropped.update(n.lower() for n in names if n.lower() in keep and not _id_shaped(n))
        return [n for n in names if n.lower() not in keep or _id_shaped(n)]

    as_code = [0]

    def hides(said: str, whole: bool) -> re.Pattern[str] | None:
        return _find_names(_answer_names([said], whole), alone)

    def answered(at: int, told: list[str]) -> list[str]:
        if "<unreadable answer>" in told:
            unread.add(at)
        return kept_out(_answer_names(kept_out([n for n in told if n != "<unreadable answer>"])))

    def mask(page: dict[str, object], names: list[str]) -> int:
        if table:
            names = [n[m.end():] if (m := _PERSON_LEAD.search(n)) and re.search(r"[A-Za-z]{2}", n[m.end():]) else n
                     for n in names]
        coded, rest = identity_swap.names_as_code(names, ident)
        for tok, these in coded.items():
            find = re.compile("(?<![A-Za-z])(?:" + "|".join(re.escape(n) for n in sorted(set(these), key=len, reverse=True))
                              + ")(?![A-Za-z])", re.IGNORECASE)
            as_code[0] += _mask_matching(page["lines"], page["masks"], find, tok, identity_swap.token_kind(tok),
                                         identity_swap.RULE)
        return _mask_names(page["lines"], page["masks"], rest, charts(page), **({"alone": True} if alone else {}))

    try:
        keep.update(str(t).lower() for t in (learned or {}).get("keep", []))
        if learned and hasattr(model, "examples"):
            model.examples = ([(label, text) for text, label in learned["mask"]]
                              + [("KEEP", text) for text in learned["keep"]])[:8]
        known: list[str] = []
        for at, page in enumerate(todo):
            from_scans += bool(scanned) and str(page.get("read_by", "")).startswith("model")
            found = answered(at, flags(shown(page["lines"]), model, hides))
            checked += 1
            known += found
            made += mask(page, found)
        known += answered(0, holders(shown(todo[0]["lines"][:40]), model, hides))
        for page in pages:
            made += mask(page, known)
    except Exception:
        return failed(f"the model stopped after {checked} page{'s' if checked != 1 else ''}", True, max(0, checked - len(unread)), made)
    finally:
        close = getattr(model, "close", None)
        if close:
            close()
    if unread:
        for at in unread if not alone else ():
            todo[at]["names_unread"] = True
        return {**failed(NO_ANSWER, True, checked - len(unread), made), "kept": len(dropped), "as_code": as_code[0]}
    if from_scans:
        checked += scanned - from_scans
    return {"ran": True, "pages": checked, "masked": made, "kept": len(dropped), "as_code": as_code[0],
            "say": f"The local model checked names on {checked} page{'s' if checked != 1 else ''} and masked {made}"}


_PAGE_TAG = re.compile(r"\bp(\d+) r\d+\s*$")

SECOND_READING = "-- Second reading, from the page picture --"


def _content(text: str) -> list[str]:
    lines = text.split("\n")
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    return lines


def _scan_texts(out: Path, gate_name: str) -> list[tuple[int, list[str]]]:
    try:
        texts = json.loads((Path(out) / "scans" / "texts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    got = []
    for t in texts:
        if isinstance(t, dict) and t.get("gate_name") == gate_name:
            try:
                body = (Path(out) / "scans" / "scan-text" / f"{t['source_sha256']}-p{t['page']}.txt").read_text(encoding="utf-8")
            except (OSError, KeyError):
                return []
            got.append((int(t["page"]), _content(body)))
    return got


def _scan_sizes(out: Path, gate_name: str) -> list[tuple[int, int]]:
    return [(page, len(lines)) for page, lines in _scan_texts(out, gate_name)]


def _segments(out: Path, row: dict[str, object], lines: list[str]) -> list[tuple[int | None, list[str], int]]:
    src = str(row.get("src_name", ""))
    if src.startswith("scan-queue/"):
        from doublecheck.reader.one.run import page_of_marker

        marks = [(i, page) for i, line in enumerate(lines) if (page := page_of_marker(line)) is not None]
        if marks:
            ends = [i for i, _ in marks[1:]] + [len(lines)]
            return [(page, lines[i + 1:end], i + 1) for (i, page), end in zip(marks, ends)]
        texts = _scan_texts(out, src)
        if texts and sum(len(body) for _, body in texts) == len(lines):
            cuts, at = [], 0
            for page, body in texts:
                cuts.append((page, lines[at:at + len(body)], at))
                at += len(body)
            return cuts
        return [(None, lines, 0)]
    cuts = []
    for i, line in enumerate(lines):
        m = _PAGE_TAG.search(line)
        pic = int(m.group(1)) if m else (cuts[-1][0] if cuts else None)
        if not cuts or (m and pic != cuts[-1][0]):
            cuts.append((pic, [], i))
        cuts[-1][1].append(line)
    if len(cuts) > 1 and cuts[0][0] is None:
        first = cuts.pop(0)
        cuts[0] = (cuts[0][0], first[1] + cuts[0][1], first[2])
    return cuts or [(None, lines, 0)]


def _scan_places(out: Path, gate_name: str, pic: int | None, n_lines: int) -> list[dict[str, object]] | None:
    if pic is None:
        return None
    try:
        texts = json.loads((Path(out) / "scans" / "texts.json").read_text(encoding="utf-8"))
        entry = next(t for t in texts if isinstance(t, dict) and t.get("gate_name") == gate_name and int(t.get("page", -1)) == pic)
        places = json.loads((Path(out) / "scans" / "scan-text" / f"{entry['source_sha256']}-p{pic}.boxes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None
    return places if isinstance(places, list) and len(places) == n_lines else None


def _review_pages(out: Path, rows: list[dict[str, object]], reasons: dict[tuple[int, int], str], low_res: bool,
                  model_read: bool) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    pieces: list[tuple[dict[str, object], dict[str, object]]] = []
    for n, row in enumerate(rows, start=1):
        scan = str(row.get("src_name", "")).startswith("scan-queue/")
        text = (out / "outbox" / str(row["out_name"])).read_text(encoding="utf-8")
        lines = _content(text)
        read_by = ("model-low-res" if low_res else "model") if model_read and scan else "rules"
        for pic, seg, start in _segments(out, row, lines):
            page = _page(n, "\n".join(seg), reasons, read_by)
            if pic is not None:
                page["pic"] = pic
            if scan:
                page["scanned"] = True
                places = _scan_places(out, str(row.get("src_name", "")), pic, len(seg))
                if places is not None:
                    page["scan_places"] = places
            pieces.append((page, {"src_name": row.get("src_name", ""), "start": start, "total": len(lines)}))
    merged: list[tuple[dict[str, object], dict[str, object]]] = []
    for page, meta in pieces:
        twin = next((m for m in merged if page.get("pic") is not None and m[0].get("pic") == page.get("pic")), None)
        if twin is None:
            merged.append((page, meta))
            continue
        first, first_meta = twin
        offset = len(first["lines"]) + 1
        first["lines"] = [*first["lines"], SECOND_READING, *page["lines"]]
        for mk in page["masks"]:
            first["masks"].append({**mk, "line": mk["line"] + offset})
        for hl in page["held"]:
            first["held"].append({**hl, "line": hl["line"] + offset})
        first_meta.setdefault("parts", []).append({**meta, "offset": offset})
        first.setdefault("second_from", offset)
    merged.sort(key=lambda m: (m[0].get("pic") is None, m[0].get("pic") or 0))
    pages = []
    metas = []
    for k, (page, meta) in enumerate(merged, start=1):
        page["n"] = k
        pages.append(page)
        metas.append(meta)
    return pages, metas


def _gaps_of(masked: str, marks: list[dict[str, object]], original: str) -> list[str] | None:
    parts, at = [], 0
    for mk in marks:
        parts.append(re.escape(masked[at:int(mk["start"])]))
        at = int(mk["end"])
    parts.append(re.escape(masked[at:]))
    got = re.fullmatch("(.+?)".join(parts), original, re.DOTALL)
    return list(got.groups()) if got else None


def _spans_of(masked: str, marks: list[dict[str, object]], original: str) -> list[str] | None:
    got = _gaps_of(masked, marks, original)
    return [g.strip() for g in got] if got is not None else None


LEARNED_UNREAD = "The taught list for this kind of document could not be read, so this read did not use it"
_LEARNED_MAX = 2000
_LEARNED_CHARS = 200


def load_learned(path: Path | None) -> dict[str, object] | None:
    from doublecheck.app.export import KINDS

    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not (isinstance(raw, dict) and isinstance(raw.get("kind"), str) and isinstance(raw.get("mask", []), list)
            and isinstance(raw.get("keep", []), list)):
        return None

    def text_of(e: object) -> str | None:
        t = e.get("text") if isinstance(e, dict) else None
        if not isinstance(t, str):
            return None
        t = " ".join(t.split())
        return t if sum(c.isalnum() for c in t) >= 2 and len(t) <= _LEARNED_CHARS else None

    mask = [(t, str(e["label"]).upper()) for e in raw.get("mask", [])[:_LEARNED_MAX]
            if (t := text_of(e)) and str(e.get("label", "")).upper() in KINDS]
    keeps = [(t, str(e.get("label", "")).upper()) for e in raw.get("keep", [])[:_LEARNED_MAX] if (t := text_of(e))]
    keep = [t for t, label in keeps if label not in ID_KINDS]
    return {"kind": raw["kind"], "mask": mask, "keep": keep, "keep_id": [t for t, label in keeps if label in ID_KINDS]}


def _id_shaped(text: str) -> bool:
    return sum(c.isdigit() for c in text) >= 4


_NOTE_EMAIL, _NOTE_PHONE, _NOTE_AMOUNT, _NOTE_NAME = "[EMAIL-]", "[PHONE-]", "[AMOUNT-]", "[NAME-]"
_EMAIL_NOTE = re.compile(r"(?<![\w.+-])[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}(?![\w-])", re.IGNORECASE)
_PHONE_NOTE = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\d)")
_AMOUNT_NOTE = re.compile(r"(?<![\w.,])\(?-?\$?\s?\d{1,3}(?:,\d{3})*(?:\.\d{2})\)?(?![\d])|\$\s?\d[\d,]*(?:\.\d{2})?")
_NAME_WORD = re.compile(r"(?<![A-Za-z'])[A-Za-z][A-Za-z'\-]+(?![A-Za-z])")


def mask_note(text: str, known: list[str] | None = None) -> str:
    from doublecheck.mask.rules import mask_text
    from doublecheck.reader.privacy.name_lists import english, lists

    lines = mask_text(str(text))[0].split("\n")
    masks: list[dict[str, object]] = []
    for find, token, kind in ((_EMAIL_NOTE, _NOTE_EMAIL, "EMAIL"), (_PHONE_NOTE, _NOTE_PHONE, "PHONE"),
                              (_STREET, _ADDRESS_TOKEN, "ADDRESS"), (_AMOUNT_NOTE, _NOTE_AMOUNT, "AMOUNT")):
        _mask_matching(lines, masks, find, token, kind, "note")
    plain = english()
    phrases = {" ".join(str(k).split()) for k in (known or []) if str(k).strip()}
    phrases |= {w for k in list(phrases) for w in re.findall(r"[A-Za-z][A-Za-z'\-]{2,}", k) if w.lower() not in plain}
    if phrases:
        alts = [r"\s+".join(re.escape(p) for p in ph.split()) for ph in sorted(phrases, key=len, reverse=True)]
        find = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(alts) + r")(?![A-Za-z0-9])", re.IGNORECASE)
        _mask_matching(lines, masks, find, _NOTE_NAME, "NAME", "note")

    first, last = lists()
    words = english()

    def listed(word: str, after_name: bool) -> bool:
        w = word.lower()
        return w in first or (w in last and (after_name or w not in words))

    for after_name in (False, True):
        names = set()
        for line in lines:
            view = _MARK.sub(lambda m: m.group() if m.group() == _NOTE_NAME else " " * len(m.group()), line)
            for m in _NAME_WORD.finditer(view):
                before = view[:m.start()].rstrip()
                if listed(m.group(), after_name) and (not after_name or before.endswith(_NOTE_NAME)):
                    names.add(m.group())
        if names:
            pattern = re.compile(r"(?<![A-Za-z'])(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
                                 + r")(?![A-Za-z])")
            _mask_matching(lines, masks, pattern, _NOTE_NAME, "NAME", "note")
    return "\n".join(lines)


def _mask_taught(page: dict[str, object], taught: list[tuple[str, str]]) -> int:
    made = 0
    by_label: dict[str, list[str]] = {}
    for text, label in taught:
        by_label.setdefault(label, []).append(text)
    for label, texts in sorted(by_label.items()):
        alts = "|".join(r"\s+".join(re.escape(w) for w in t.split()) for t in sorted(set(texts), key=len, reverse=True))
        find = re.compile(rf"(?<![A-Za-z0-9])(?:{alts})(?![A-Za-z0-9])", re.IGNORECASE)
        made += _mask_matching(page["lines"], page["masks"], find, f"[{label}-TAUGHT]", label, "taught")
    return made


def _unmask_kept(out: Path, pages: list[dict[str, object]], metas: list[dict[str, object]],
                 learned: dict[str, object]) -> tuple[int, int]:
    wanted, kept, refused = set(learned["keep"]), 0, 0
    ids = set(learned.get("keep_id", []))
    wanted |= ids
    if not wanted:
        return 0, 0
    for page, meta in zip(pages, metas):
        src = str(meta.get("src_name", ""))
        if src.startswith("scan-queue/"):
            continue
        try:
            work = _content((Path(out) / "work" / src).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        start, total = int(meta.get("start", 0)), meta.get("total")
        if total is None or len(work) != int(total):
            continue
        lines: list[str] = page["lines"]
        second = int(page.get("second_from", len(lines)))
        masks: list[dict[str, object]] = page["masks"]
        for i in sorted({int(m["line"]) for m in masks if int(m["line"]) < second}):
            marks = sorted((m for m in masks if m["line"] == i), key=lambda m: int(m["start"]))
            gaps = _gaps_of(lines[i], marks, work[start + i]) if start + i < len(work) else None
            if gaps is None:
                continue
            for mk, text in reversed(list(zip(marks, gaps))):
                if text.strip() not in wanted:
                    continue
                if mk.get("kind") in ID_KINDS or mk.get("rule") == identity_swap.RULE or text.strip() in ids or _id_shaped(text):
                    refused += 1
                    continue
                s, e = int(mk["start"]), int(mk["end"])
                lines[i] = lines[i][:s] + text + lines[i][e:]
                masks.remove(mk)
                for other in (m for m in masks if m["line"] == i and int(m["start"]) >= e):
                    other["start"] = int(other["start"]) + len(text) - (e - s)
                    other["end"] = int(other["end"]) + len(text) - (e - s)
                kept += 1
    return kept, refused


def _boxes_of(page: object, text: str, starts: list[int] | None = None) -> list[list[list[float]]]:
    textpage = page.get_textpage()
    left, bottom, right, top = page.get_bbox()
    width, height = right - left, top - bottom
    turn = int(page.get_rotation()) % 360
    found: list[list[list[float]]] = []
    for query in dict.fromkeys((text, " ".join(text.split()))):
        searcher = textpage.search(query, match_case=False, match_whole_word=False)
        while (hit := searcher.get_next()) is not None:
            start, count = hit
            before = textpage.get_text_range(start - 1, 1) if start else ""
            after = textpage.get_text_range(start + count, 1)
            if (before and before.isalnum() and query[:1].isalnum()) or (after and after.isalnum() and query[-1:].isalnum()):
                continue
            rows: list[list[float]] = []
            for i in range(start, start + count):
                l, b, r, t = textpage.get_charbox(i, loose=True)
                if r <= l or t <= b:
                    continue
                if rows and (b + t) / 2 <= rows[-1][3] and (b + t) / 2 >= rows[-1][1]:
                    rows[-1] = [min(rows[-1][0], l), min(rows[-1][1], b), max(rows[-1][2], r), max(rows[-1][3], t)]
                else:
                    rows.append([l, b, r, t])
            place: list[list[float]] = []
            for l, b, r, t in rows:
                pts = [((x - left) / width, (y - bottom) / height) for x in (l, r) for y in (b, t)]
                pts = [{0: (u, 1 - v), 90: (v, u), 180: (1 - u, v), 270: (1 - v, 1 - u)}.get(turn, (u, 1 - v)) for u, v in pts]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                pad_x, pad_y = 0.5 / width, 0.5 / height
                box = [max(0.0, min(xs) - pad_x), max(0.0, min(ys) - pad_y), min(1.0, max(xs) + pad_x), min(1.0, max(ys) + pad_y)]
                place.append([round(v, 5) for v in box])
            if place:
                found.append(place)
                if starts is not None:
                    starts.append(start)
        if found:
            break
    return found


def _add_covers(original: Path, out: Path, metas: list[dict[str, object]], pages: list[dict[str, object]]) -> None:
    if Path(original).suffix.lower() in PHOTOS:
        for page in pages:
            page["covers"], page["unplaced"], page["scanned"] = [], 0, True
    if Path(original).suffix.lower() != ".pdf":
        return
    pdf = None
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(original))
    except Exception:
        pdf = None
    try:
        for page, meta in zip(pages, metas):
            page["covers"], page["unplaced"] = [], 0
            if str(meta.get("src_name", "")).startswith("scan-queue/"):
                page["scanned"] = True
                continue
            try:
                work = _content((Path(out) / "work" / str(meta["src_name"])).read_text(encoding="utf-8"))
            except (OSError, ValueError, KeyError):
                work = []
            lines, by_line = page["lines"], {}
            start = int(meta.get("start", 0))
            total = meta.get("total")
            aligned = len(work) == (int(total) if total is not None else len(lines))
            second = int(page.get("second_from", len(lines)))
            seconds: dict[int, list[dict[str, object]]] = {}
            for mk in page["masks"]:
                if mk["line"] >= second:
                    seconds.setdefault(mk["line"], []).append(mk)
                else:
                    by_line.setdefault(mk["line"], []).append(mk)
            for i, marks in by_line.items():
                placed = _place(pdf, page, lines[i], marks, work[start + i] if aligned and start + i < len(work) else None)
                page["unplaced"] += len(marks) - placed
            for i, marks in seconds.items():
                page["unplaced"] += len(marks) - _place_second(pdf, page, lines[i], marks)
            tags = [int(m.group(1)) for line in lines if (m := _PAGE_TAG.search(line))]
            if tags and "pic" not in page:
                page["pic"] = tags[0]
    finally:
        if pdf is not None:
            pdf.close()


def _place(pdf: object, page: dict[str, object], masked: str, marks: list[dict[str, object]], unmasked: str | None) -> int:
    try:
        tag = _PAGE_TAG.search(masked)
        spans = _spans_of(masked, marks, unmasked) if unmasked is not None and tag else None
        if pdf is None or spans is None or not tag or not 1 <= int(tag.group(1)) <= len(pdf):
            return 0
        sheet = pdf[int(tag.group(1)) - 1]
        placed, made = 0, []
        for mk, text in zip(marks, spans):
            boxes = _boxes_of(sheet, text) if text else []
            for box in (b for place in boxes for b in place):
                made.append({"pic": int(tag.group(1)), "key": f"{mk['line']}:{mk['start']}",
                                       "kind": mk["kind"], "rule": "model" if mk["rule"] == "model" else "rules", "box": box})
            placed += bool(boxes)
        page["covers"].extend(made)
        return placed
    except Exception:
        return 0


_NOT_PRIVATE = frozenset({"SCAN-HELD"})
_MIN_AROUND = 8
_MAX_GAPS, _MAX_ROW = 4, 400


def _gaps_in_row(row: str, pieces: list[str]) -> list[str] | None:
    first, last = pieces[0], pieces[-1]
    if not (row.startswith(first) and row.endswith(last)):
        return None
    end, pos, gaps = len(row) - len(last), len(first), []
    for piece in pieces[1:-1]:
        at = row.find(piece, pos + 1, end)
        if at < 0:
            return None
        gaps.append(row[pos:at])
        pos = at + len(piece)
    if end <= pos:
        return None
    gaps.append(row[pos:end])
    return gaps if all(g.strip() for g in gaps) else None


def _place_second(pdf: object, page: dict[str, object], masked: str, marks: list[dict[str, object]]) -> int:
    pic = page.get("pic")
    if pdf is None or not isinstance(pic, int) or not 1 <= pic <= len(pdf):
        return 0
    try:
        fixed, at = [], 0
        for mk in marks:
            fixed.append(masked[at:int(mk["start"])])
            at = int(mk["end"])
        fixed.append(masked[at:])
        if len(marks) > _MAX_GAPS or sum(c.isalnum() for c in "".join(fixed)) < _MIN_AROUND:
            return 0
        if any(not piece.strip() for piece in fixed[1:-1]):
            return 0
        pieces = [" ".join(piece.split()) for piece in fixed]
        sheet = pdf[pic - 1]
        rows = (" ".join(row.split()) for row in sheet.get_textpage().get_text_range().splitlines())
        found = next((g for row in rows if len(row) <= _MAX_ROW and (g := _gaps_in_row(row, pieces)) is not None), None)
        if found is None:
            return 0
        placed, made = 0, []
        for mk, text in zip(marks, found):
            if str(mk.get("rule")) in _NOT_PRIVATE or not text.strip():
                continue
            boxes = _boxes_of(sheet, text.strip())
            for box in (b for place in boxes for b in place):
                made.append({"pic": pic, "key": f"{mk['line']}:{mk['start']}", "kind": mk["kind"],
                             "rule": "model" if mk["rule"] == "model" else "rules", "box": box})
            placed += bool(boxes)
        page["covers"].extend(made)
        return placed
    except Exception:
        return 0


FLAGGED = "Double Check could not read this page: mark anything private by hand"
LOCKED = ("I3", "I6")


def _sentences() -> dict[str, str]:
    from doublecheck.reader.model import SENTENCES
    from doublecheck.reader.scan import engine, pair

    return {**SENTENCES, **pair.REFUSE, **engine.WHOLE}


def _gate_words(code: str) -> str:
    from doublecheck.core.refusals import GATE_CODES

    if code in GATE_CODES:
        return f"Held by the privacy check: {GATE_CODES[code]}."
    return _sentences().get(code, "")


def _stopped(out: Path) -> list[str]:
    try:
        record = json.loads(next(Path(out).glob("*.intake.json")).read_text(encoding="utf-8"))
    except (StopIteration, OSError, ValueError):
        return []
    return sorted({str(s.get("code")) for s in record.get("sources", []) if s.get("code") in LOCKED})


def _source_codes(out: Path) -> list[str]:
    try:
        record = json.loads(next(Path(out).glob("*.intake.json")).read_text(encoding="utf-8"))
    except (StopIteration, OSError, ValueError):
        return []
    return sorted({str(s["code"]) for s in record.get("sources", []) if s.get("status") == "refused" and s.get("code")})


def _pdf_page_count(original: Path) -> int:
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(original))
        try:
            return len(pdf)
        finally:
            pdf.close()
    except Exception:
        return 0


def _unread_pages(out: Path, only_empty: bool = False) -> list[tuple[int, str]]:
    out = Path(out)
    try:
        rows = json.loads((out / "scans" / "scan-read.json").read_text(encoding="utf-8"))["pages"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    sentences = _sentences()
    got: list[tuple[int, str]] = []
    for r in rows:
        page = int(r["page"])
        if r.get("status") != "read":
            if only_empty:
                continue
            got.append((page, sentences.get(str(r.get("code")), "")))
            continue
        try:
            text = (out / "scans" / "scan-text" / f"{r['source_sha256']}-p{page}.txt").read_text(encoding="utf-8")
        except OSError:
            text = ""
        if not _letters([text]):
            got.append((page, NOTHING_READ))
    return sorted(got)


NOT_PLACED = "This page's text could not be told apart from the pages beside it: look at it whole."


def _read_has_letters(out: Path, page: int) -> bool:
    return any(_letters([t.read_text(encoding="utf-8")]) for t in (Path(out) / "scans" / "scan-text").glob(f"*-p{page}.txt"))


def _held_counts(out: Path, counts: dict[str, int], flagged: list[int]) -> dict[str, int]:
    try:
        rows = json.loads((Path(out) / "scans" / "scan-read.json").read_text(encoding="utf-8"))["pages"]
    except (OSError, ValueError, KeyError, TypeError):
        return counts
    moved = len({int(r["page"]) for r in rows if r.get("status") == "read" and int(r["page"]) in flagged})
    if moved and "scan_pages_read" in counts:
        counts["scan_pages_read"] = max(0, counts["scan_pages_read"] - moved)
        counts["scan_pages_to_person"] = counts.get("scan_pages_to_person", 0) + moved
    return counts


def _scanned_with_text(out: Path, scan: dict[str, object]) -> int:
    empty = len(_unread_pages(out, only_empty=True))
    return max(0, int(scan.get("pages_read") or 0) - empty)


CHECK_CLOSELY = "Check this page closely: "


HINT_SENTENCE = {"S4": "One reader failed on this page; this is the other reader's text. Check this page closely."}


def _hint_of(code: str, sentences: dict[str, str]) -> str:
    return HINT_SENTENCE.get(code) or CHECK_CLOSELY + sentences.get(code, "")


def _add_check_hints(out: Path, pages: list[dict[str, object]]) -> None:
    sentences = _sentences()
    by_pic: dict[int, list[str]] = {}
    loose: list[tuple[int, str]] = []
    try:
        recs = json.loads((Path(out) / "scans" / "scan-read.json").read_text(encoding="utf-8"))["pages"]
    except (OSError, ValueError, KeyError, TypeError):
        recs = []
    have = {page.get("pic") for page in pages}
    for r in recs:
        if isinstance(r, dict) and r.get("review_code") and r.get("status") == "read":
            n = int(r["page"])
            hint = _hint_of(str(r["review_code"]), sentences)
            if n in have:
                by_pic.setdefault(n, []).append(hint)
            else:
                loose.append((n, hint))
    for page in pages:
        said = list(by_pic.get(page.get("pic"), []))
        if loose and page.get("scanned") and page.get("pic") is None:
            said += [f"Page {n}: {h}" for n, h in sorted(loose)]
        if said:
            hint = " ".join(dict.fromkeys(said))
            page["hint"] = f"{page['hint']}. {hint}" if page.get("hint") else hint


def _undrawn_pages(out: Path) -> list[tuple[int, str]]:
    try:
        record = json.loads(next(Path(out).glob("*.intake.json")).read_text(encoding="utf-8"))
    except (StopIteration, OSError, ValueError):
        return []
    got: set[int] = set()
    for src in record.get("sources", []):
        for word in (src.get("notes") or {}):
            m = re.fullmatch(r"page_(\d+)_could_not_be_drawn", str(word))
            if m:
                got.add(int(m.group(1)))
    return [(n, "This page could not be drawn, so a person must read it.") for n in sorted(got)]


PICTURE_NOT_READ = "Check this page closely: a picture on it could not be read, so check the picture by eye"


def _has_text(page: dict[str, object]) -> bool:
    return _letters([_MARK.sub("", str(line)) for line in page["lines"] if line != SECOND_READING])


def _letters(lines: list[str]) -> bool:
    return any(c.isalpha() for line in lines for c in line)


NOTHING_READ = "Nothing could be read on this page: look at it whole."


def _fold_unread(pages: list[dict[str, object]], metas: list[dict[str, object]],
                 unread: list[tuple[int, str]]) -> list[tuple[int, str]]:
    left: list[tuple[int, str]] = []
    for number, why in unread:
        mine = [k for k, pg in enumerate(pages) if pg.get("pic") == number]
        if any(not pages[k].get("scanned") and _has_text(pages[k]) for k in mine):
            for k in mine:
                hint = pages[k].get("hint")
                if PICTURE_NOT_READ not in str(hint or ""):
                    pages[k]["hint"] = f"{hint}. {PICTURE_NOT_READ}" if hint else PICTURE_NOT_READ
            continue
        for k in reversed(mine):
            del pages[k], metas[k]
        left.append((number, why))
    return left


def _flagged_page(n: int, picture: int, why: str) -> dict[str, object]:
    page = _page(n, chr(10).join([FLAGGED, why] if why else [FLAGGED]), None, "none")
    page.update(flagged=True, picture=picture)
    return page


class _Job:

    def __init__(self) -> None:
        self.handle = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("a", "b", "c", "d", "e", "f")]

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", Counters), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self._kernel = kernel
        self.handle = kernel.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000
        if not self.handle or not kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.handle = None

    def add(self, proc: "subprocess.Popen[bytes]") -> None:
        if self.handle is not None:
            self._kernel.AssignProcessToJobObject(self.handle, int(proc._handle))

    def close(self) -> None:
        if self.handle is not None:
            self._kernel.CloseHandle(self.handle)
            self.handle = None


_JOB: _Job | None = None
APART_SECONDS = 1800
_ALONE = "--alone"
_CHILD = "\n".join(["import os, sys", "sys.path[:0] = sys.argv.pop(1).split(os.pathsep)", "from doublecheck.app import adapter",
                    "def main():", "    adapter.child_main(sys.argv[1:])",
                    "if __name__ == '__main__':", "    main()"])


def child_main(argv: list[str]) -> None:
    alone = argv[-1:] == [_ALONE]
    original, record, work, result, *learned = argv[:-1] if alone else argv
    got = run_document(Path(original), Path(record) if record else None, Path(work), Path(learned[0]) if learned else None,
                       **({"alone": True} if alone else {}))
    Path(result).write_text(json.dumps(got), encoding="utf-8")


def run_document_apart(original: Path, record: Path | None, work: Path, learned_path: Path | None = None,
                       alone: bool = False) -> dict[str, object]:
    global _JOB
    work = Path(work)
    result = work.parent / f"{work.name}.result.json"
    fail: dict[str, object] = {"state": "refused", "refused": ["intake_not_finished"], "pages": []}
    if _JOB is None:
        _JOB = _Job()
    proc = subprocess.Popen([sys.executable, *(["-B"] if sys.dont_write_bytecode else []), "-c", _CHILD,
                             os.pathsep.join(p for p in sys.path if p),
                             os.path.abspath(original), os.path.abspath(record) if record else "",
                             os.path.abspath(work), os.path.abspath(result),
                             *([os.path.abspath(learned_path)] if learned_path is not None else []),
                             *([_ALONE] if alone else [])],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            cwd=str(Path(__file__).resolve().parents[2]))
    _JOB.add(proc)
    try:
        proc.wait(timeout=APART_SECONDS * (max(1, _pdf_page_count(original)) if alone else 1))
        return json.loads(result.read_text(encoding="utf-8")) if proc.returncode == 0 else fail
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return fail
    finally:
        if proc.poll() is None:
            proc.kill()
        result.unlink(missing_ok=True)


DOC_TYPES = ("CHK", "SAV", "CC", "LOAN", "SALES", "PAY", "W2", "1099", "TB", "PL", "BS", "GL", "DOC")
_KIND_OF_TYPE = {"CHK": "bank", "SAV": "bank", "CC": "card"}
_LAST4 = re.compile(r"[0-9]{4}")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _day_ok(day: str) -> bool:
    from datetime import date

    try:
        date.fromisoformat(day)
    except ValueError:
        return False
    return bool(_DAY.fullmatch(day))


def check_statement_edit(body: dict[str, object], now: dict[str, object]) -> dict[str, object]:
    got: dict[str, object] = {}
    if "account_last4" in body:
        v = body["account_last4"]
        if v in ("", None):
            got["account_last4"] = None
        elif isinstance(v, str) and _LAST4.fullmatch(v):
            got["account_last4"] = v
        else:
            raise ValueError("The last four of the account must be four digits, like 1234.")
    for key in ("period_start", "period_end"):
        if key in body:
            v = body[key]
            if v in ("", None):
                got[key] = None
            elif isinstance(v, str) and _day_ok(v):
                got[key] = v
            else:
                raise ValueError("A day must be written like 2026-01-31 and be a real date.")
    if "doc_type" in body:
        if body["doc_type"] not in DOC_TYPES:
            raise ValueError("The kind of document must be one of " + ", ".join(DOC_TYPES) + ".")
        got["doc_type"] = body["doc_type"]
    if not got:
        raise ValueError("Nothing was changed: send the last four, a first or last day, or the kind of document.")
    after = {**{k: now.get(k) for k in ("period_start", "period_end")}, **got}
    if after["period_start"] and after["period_end"] and str(after["period_start"]) > str(after["period_end"]):
        raise ValueError("The first day cannot come after the last day.")
    return got


def _name_for_period(file_name: str) -> str:
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", str(file_name or "").replace("\\", "/").rsplit("/", 1)[-1])
    found = {(int(m["y"]), int(m["m"]), int(m["d"])) for rx in sf._NAME_DATES for m in rx.finditer(stem)}
    found |= {(int(m["y"]), int(m["m"]), 0) for m in sf._NAME_YM.finditer(stem)}
    months = {m[1].lower()[:3] for m in sf._NAME_MONTH.finditer(stem)}
    if len(found) > 1 or len(months) > 1 or not (found or months):
        return ""
    return file_name


def statement_for(text: str, client_code: str = "", edits: dict[str, object] | None = None,
                  file_name: str = "") -> dict[str, object]:
    got = sf.statement_facts(text, client_code, _name_for_period(file_name))
    if not edits:
        return got
    origin = dict(got["from"])
    if "doc_type" in edits:
        kind = str(edits["doc_type"])
        got["doc_type"] = kind
        got["doc"] = "statement" if kind in _KIND_OF_TYPE else "other"
        got["account_kind"] = _KIND_OF_TYPE.get(kind, "other")
        owner = sf._OWNER.search(text)
        got["issuer"] = f"OWN{owner.group(1)}" if owner and kind in ("W2", "1099") else sf._issuer(text, kind)
    if "account_last4" in edits:
        got["account_last4"] = edits["account_last4"]
        origin["account_last4"] = "person"
    for key in ("period_start", "period_end"):
        if key in edits:
            got[key] = edits[key]
            origin["period"] = "person"
    got["from"] = origin
    period = sf._label_period(text, str(got["doc_type"]), got["period_end"])
    got["label"] = sf._label(str(got["doc_type"]), got["issuer"], got["account_last4"], period, client_code)
    return got


def label_period(text: str, statement: dict[str, object]) -> str | None:
    return sf._label_period(text, str(statement["doc_type"]), statement["period_end"])


def ocria_ready() -> bool:
    try:
        from doublecheck.reader.scan import engines, home as scan_home
        d = scan_home.ocria_dir()
        return all((d / f).is_file() for f in engines.OCRIA_SHA)
    except Exception:
        return False
