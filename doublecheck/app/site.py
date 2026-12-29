from __future__ import annotations

import getpass
import json
from pathlib import Path
from typing import Any

from doublecheck.app.export import KINDS


class SiteError(ValueError):
    ...


def load(path: str | Path) -> dict[str, Any]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SiteError("The settings file cannot be read as JSON.") from None
    if not isinstance(raw, dict) or set(raw) - {"title", "vault", "reviewer", "kinds", "browser", "edition"}:
        raise SiteError("The settings file holds a field this tool does not take.")
    title, vault, reviewer = raw.get("title"), raw.get("vault"), raw.get("reviewer", "reviewer")
    kinds = raw.get("kinds", list(KINDS))
    if not (isinstance(title, str) and title.strip() and isinstance(vault, str) and vault.strip()
            and isinstance(reviewer, str) and 0 < len(reviewer.strip()) <= 60):
        raise SiteError("The settings need a title, a vault folder and a reviewer name.")
    if not (isinstance(kinds, list) and kinds and all(k in KINDS for k in kinds)):
        raise SiteError("The kinds are not all kinds this tool knows.")
    browser = raw.get("browser", "")
    if not isinstance(browser, str):
        raise SiteError("The browser must be a path or left out.")
    edition = raw.get("edition", "firm")
    if edition not in ("firm", "standalone"):
        raise SiteError("The edition is firm or standalone.")
    return {"title": title.strip(), "vault": vault, "reviewer": reviewer.strip(), "kinds": list(kinds),
            "browser": browser, "edition": edition}


def default(vault: str, browser: str = "") -> dict[str, Any]:
    example = load(Path(__file__).with_name("site.example.json"))
    who = " ".join(getpass.getuser().split())[:60] or "reviewer"
    return {**example, "vault": vault, "reviewer": who, "browser": browser}
