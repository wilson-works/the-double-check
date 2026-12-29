from __future__ import annotations

import json
import os
import random
import re
import socket
import subprocess
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

from doublecheck.reader.privacy.identity import TOKEN

PROMPT: Final = (
    "<|im_start|>system\nYou find people's names in bookkeeping text. Words in square brackets are codes, never "
    "names. Stores, banks, companies and brands are not people, even when they hold a person's name (JOHN DEERE, "
    "WELLS FARGO).<|im_end|>\n<|im_start|>user\nList every private person named in the text below: first and last "
    "names, or an initial and a last name, copied exactly as written. If there is none, answer [].\n\nTEXT:\n"
    "{text}<|im_end|>\n<|im_start|>assistant\n"
)
HOLDER_PROMPT: Final = (
    "<|im_start|>system\nYou read bank and business statements. Words in square brackets are codes, never names."
    "<|im_end|>\n<|im_start|>user\nWho owns the account this statement is for? Give the name of the person or the "
    "business the statement is addressed to (the account holder), copied exactly as written, one name a line. Do not "
    "give the bank, a payee, a store, a payment processor, or anyone named in a transaction. If you cannot tell, "
    "answer [].\n\nTEXT:\n{text}<|im_end|>\n<|im_start|>assistant\n"
)
MAX_TAUGHT: Final = 8
TAUGHT_CHARS: Final = 60


def taught_prompt(text: str, examples: list[tuple[str, str]]) -> str:
    body = text.replace("<|im_", "< |im_")
    if not examples:
        return PROMPT.format(text=body)
    shown = [(str(label)[:12], " ".join(str(t).replace("<|im_", "< |im_").split())[:TAUGHT_CHARS])
             for label, t in examples[:MAX_TAUGHT]]
    private = [f"- {label}: {t}" for label, t in shown if label != "KEEP"]
    readable = [f"- {t}" for label, t in shown if label == "KEEP"]
    taught = ""
    if private:
        taught += "On this kind of document the reviewer marked these as private:\n" + "\n".join(private) + "\n"
    if readable:
        taught += "and left these readable (not a private person):\n" + "\n".join(readable) + "\n"
    return PROMPT.format(text=body).replace("\n\nTEXT:\n", "\n\n" + taught + "\nTEXT:\n", 1)


NOT_HOLDER: Final = re.compile(r"\b(?:bank|credit union|national association|n\.a\.|federal|savings and loan)\b", re.IGNORECASE)
_OPENER: Final = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENV_ALLOW: Final = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "APPDATA", "CUDA_VISIBLE_DEVICES")


class Names(Protocol):
    def names(self, text: str) -> list[str]: ...


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


_OPENS_WITH_A_MARK: Final = re.compile(r"\[[A-Z0-9][A-Z0-9 ._'&-]*\]")
_MARKS: Final = re.compile(r"\[[A-Z0-9_]*[0-9_-][A-Z0-9_-]*\]|[\[\]]")
HIDDEN: Final = "(hidden)"
_SAID_BACK: Final = re.compile(r"\[(?:hidden|\(hidden\))\]", re.IGNORECASE)
_OPENS_HIDDEN: Final = re.compile(r"\A(?:\(hidden\)[\s,]*)+", re.IGNORECASE)


def read_answer(content: str) -> list[str]:
    text = _OPENS_HIDDEN.sub("", _SAID_BACK.sub(HIDDEN, content.strip()))

    def lines(said: str) -> list[str]:
        return [s for s in (line.strip().lstrip("-*0123456789.) ").strip(" \t\"',") for line in said.splitlines()) if s]

    if text.startswith("["):
        try:
            got = json.loads(text)
        except ValueError:
            return [*(lines(_MARKS.sub("\n", text)) if _OPENS_WITH_A_MARK.match(text) else []), "<unreadable answer>"]
        return [str(x) for x in got] if isinstance(got, list) else ["<unreadable answer>"]
    return lines(text)


class LlamaNames:

    def __init__(self, llama_dir: Path, model: Path, ctx: int = 4096, gpu_layers: int = 99,
                 any_card: bool = False) -> None:
        if "http" in str(model).lower() or "http" in str(llama_dir).lower():
            raise ValueError("the model and the runner must be local files")
        exe = Path(llama_dir) / "llama-server.exe"
        self.examples: list[tuple[str, str]] = []
        self.port = _free_port()
        env = {k: v for k, v in os.environ.items() if k.upper() in ENV_ALLOW}
        env["PATH"] = f"{llama_dir};{os.environ.get('SYSTEMROOT', 'C:/Windows')}\\System32"
        self.answer_s = 900 if any_card else 120
        argv = [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(self.port), "-c", str(ctx),
                "-ngl", str(gpu_layers), "-np", "1", "--no-webui", "--log-disable", "--no-slots", "-t", "4",
                "--seed", "42", "--device", "CUDA0"]
        if any_card:
            for flag in ("-ngl", "-t", "--device"):
                del argv[argv.index(flag):argv.index(flag) + 2]
        self.proc = subprocess.Popen(argv, cwd=str(llama_dir), env=env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.url = f"http://127.0.0.1:{self.port}"
        try:
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise RuntimeError("the model server stopped while starting")
                try:
                    with _OPENER.open(self.url + "/health", timeout=5) as r:
                        if r.status == 200:
                            return
                except OSError:
                    pass
                time.sleep(1)
            raise RuntimeError("the model server did not start in time")
        except BaseException:
            self.close()
            raise

    def holders(self, text: str) -> list[str]:
        body = {"prompt": HOLDER_PROMPT.format(text=text.replace("<|im_", "< |im_")), "temperature": 0, "top_k": 1,
                "n_predict": 96, "cache_prompt": False, "seed": 42}
        req = urllib.request.Request(self.url + "/completion", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with _OPENER.open(req, timeout=getattr(self, "answer_s", 120)) as r:
            content = json.loads(r.read().decode("utf-8")).get("content", "")
        return read_answer(content)

    def names(self, text: str) -> list[str]:
        body = {"prompt": taught_prompt(text, getattr(self, "examples", [])), "temperature": 0, "top_k": 1,
                "n_predict": 256, "cache_prompt": False, "seed": 42}
        req = urllib.request.Request(self.url + "/completion", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with _OPENER.open(req, timeout=getattr(self, "answer_s", 120)) as r:
            content = json.loads(r.read().decode("utf-8")).get("content", "")
        return read_answer(content)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(30)
        t0 = time.monotonic()
        while not port_free(self.port) and time.monotonic() - t0 < 30:
            time.sleep(0.5)


class StandIn:

    _PAIR: Final = re.compile(r"\b[A-Z][a-z]+(?: [A-Z]\.?)? [A-Z][a-z]+\b")
    _SHOUT: Final = re.compile(r"\b(?:TO|FROM|SPOUSE|EMPLOYEE)\s+([A-Z]+(?: [A-Z])? [A-Z]{3,})\b")

    def names(self, text: str) -> list[str]:
        return self._PAIR.findall(text) + self._SHOUT.findall(text)


def chunks(text: str, size: int = 1500) -> list[str]:
    out, cur = [], ""
    for line in text.splitlines(keepends=True):
        if cur and len(cur) + len(line) > size:
            out.append(cur)
            cur = ""
        cur += line
    return [*out, cur] if cur else out


Hides = Callable[[str, bool], "re.Pattern[str] | None"]
_PARTS: Final = re.compile(r",|\(hidden\)", re.IGNORECASE)
_NO_NAME: Final = re.compile(rf"\(?hidden\)?|{TOKEN.pattern}|{_MARKS.pattern}", re.IGNORECASE)


def _as_it_is(said: str, whole: bool) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z]){re.escape(said)}(?![A-Za-z])", re.IGNORECASE)


def _on_the_page(answer: list[str], text: str, hides: Hides, never: re.Pattern[str] | None = None) -> list[str]:
    low, found, given, placed = text.lower(), [], False, False
    for span in answer:
        s = span.strip()
        if s == "<unreadable answer>":
            found.append(s)
            continue
        whole = s.lower() in low
        for said in [s] if whole else [p.strip(" \t\"'") for p in _PARTS.split(s)]:
            named = re.search(r"[A-Za-z]{2}", said) and not _NO_NAME.fullmatch(said) and not (never and never.search(said))
            find = hides(said, whole) if named else None
            if find is None:
                continue
            here = said.lower() in low and find.search(text) is not None
            given, placed = True, placed or here
            if here or whole:
                found.append(said)
    return [*found, "<unreadable answer>"] if given and not placed and "<unreadable answer>" not in found else found


def flags(text: str, model: Names, hides: Hides = _as_it_is) -> list[str]:
    return [s for chunk in chunks(text) for s in _on_the_page(model.names(chunk), chunk, hides)]


def holders(text: str, model: object, hides: Hides = _as_it_is) -> list[str]:
    ask = getattr(model, "holders", None)
    return _on_the_page(ask(text), text, hides, NOT_HOLDER) if ask is not None else []


_F: Final = ("Rosalind", "Caspian", "Imogen", "Tobias", "Perpetua", "Ambrose", "Seraphina", "Lucan", "Odessa",
             "Thorne", "Verity", "Cassius", "Marisol", "Fenwick", "Isolde", "Barrett", "Juniper", "Silas")
_L: Final = ("Hetherby", "Whitlowe", "Starkweather", "Ringrose", "Sallowfield", "Tillinghast", "Brackwell", "Duquesne",
             "Ellsworth", "Fairbanks", "Goodacre", "Hollingsworth", "Ivesdale", "Kingsmere", "Lockridge", "Moorcroft")
_FORMS: Final = (
    "ZELLE TO {F} {L}", "Payroll net pay - {L}, {f}", "Dependent care for {f} {l}", "Reimb to spouse {f} {l}",
    "VENMO FROM {I} {L}", "Check 1045 to {f} {l}", "Employee {f} {l} SSN [SSN-{d}]", "Tutoring, paid {f} {l}",
    "W-2 issued to {F} {L}", "Memo: babysitter {f}",
)
PAYEES: Final = ("JOHN DEERE FINANCIAL", "WELLS FARGO HOME MTG", "BEN FRANKLIN CRAFTS", "MARTHA STEWART LIVING",
                 "DR PEPPER BOTTLING", "TRADER JOES #123", "MCDONALDS F1234", "LOWES #00123", "HOME DEPOT #4521",
                 "SHELL OIL 57444", "AMAZON MKTPL PMTS", "CITY WATER DEPT", "ADP PAYROLL", "STATE FARM INS",
                 "WALGREENS #1123", "JIMMY JOHNS #455", "ACE HARDWARE", "CHARLES SCHWAB", "EDWARD JONES",
                 "MORGAN STANLEY", "TACO JOHNS", "JACK IN THE BOX", "KING SOOPERS")


@dataclass
class Case:
    text: str
    unlisted: list[str]
    payees: list[str]


def cases(seed: int, n: int = 40) -> list[Case]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        lines, unlisted, payees = [f"[C0{rng.randint(1, 9)}] statement, November 2026",
                                   "ZELLE FROM [C0{0}-OWNER-1] 125.00".format(rng.randint(1, 9))], [], []
        k = rng.randint(1, 3) if i % 2 == 0 else 0
        rows: list[str] = []
        for _ in range(k):
            f, l = rng.choice(_F), rng.choice(_L)
            form = rng.choice(_FORMS)
            rows.append(form.format(F=f.upper(), L=l.upper(), f=f, l=l, I=f[0], d=rng.randint(1000, 9999)))
            unlisted.append(f if form == "Memo: babysitter {f}" else l)
        for _ in range(rng.randint(5, 9)):
            p = rng.choice(PAYEES)
            payees.append(p)
            rows.append(f"POS PURCHASE {p}")
        rng.shuffle(rows)
        for r in rows:
            lines.append(f"11/{rng.randint(1, 28):02d}/2026 {r} {rng.randint(1, 999)}.{rng.randint(0, 99):02d}")
        out.append(Case("\n".join(lines) + "\n", unlisted, payees))
    return out


def trial(seed: int, model: Names, n: int = 40) -> dict[str, object]:
    caught = missed = payee_flagged = token_flagged = false_refusals = files_refused = 0
    planted = payees = 0
    seconds: list[float] = []
    for case in cases(seed, n):
        t0 = time.monotonic()
        got = flags(case.text, model)
        seconds.append(time.monotonic() - t0)
        low = [g.lower() for g in got]
        for name in case.unlisted:
            planted += 1
            if any(name.lower() in g for g in low):
                caught += 1
            else:
                missed += 1
        for p in set(case.payees):
            payees += 1
            words = {w for w in re.findall(r"[a-z]{3,}", p.lower()) if w not in ("pos", "purchase")}
            if any(words & set(re.findall(r"[a-z]{3,}", g)) for g in low):
                payee_flagged += 1
        token_flagged += sum(1 for g in got if "[c0" in g.lower())
        if got:
            files_refused += 1
            if not case.unlisted:
                false_refusals += 1
    return {"files": n, "unlisted_planted": planted, "caught": caught, "missed": missed,
            "payees_distinct_per_file": payees, "payees_flagged": payee_flagged, "token_spans_flagged": token_flagged,
            "files_refused": files_refused, "refused_with_no_unlisted": false_refusals,
            "files_with_no_unlisted": sum(1 for i in range(n) if i % 2 == 1),
            "seconds_per_file": round(sum(seconds) / len(seconds), 3), "seconds_max": round(max(seconds), 3)}


__all__ = ["HIDDEN", "LlamaNames", "Names", "StandIn", "cases", "chunks", "flags", "port_free", "read_answer", "trial"]
