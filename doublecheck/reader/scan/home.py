from __future__ import annotations

import os
from pathlib import Path
from typing import Final

SETTING: Final = "DOUBLE_CHECK_SCAN_HOME"
MISSING: Final = (f"its files are not in the scan folder (the setting {SETTING}; docs/intake.md, "
                  "'What it needs installed', says what goes there)")


def default_home() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Double Check" / "scan"
    return Path.home() / ".local" / "share" / "double-check" / "scan"


def profile_setting() -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            got, _kind = winreg.QueryValueEx(key, SETTING)
    except OSError:
        return ""
    return os.path.expandvars(str(got)).strip()


def home() -> Path:
    got = os.environ.get(SETTING, "").strip() or profile_setting()
    return Path(got) if got else default_home()


def doctr_dir() -> Path:
    return home() / "doctr"


def model_dir() -> Path:
    return home() / "model"


LITEPARSE_SETTING: Final = "LITEPARSE_MODEL_DIR"


def liteparse_dir() -> Path:
    got = os.environ.get(LITEPARSE_SETTING, "").strip()
    return Path(got) if got else home() / "liteparse"


def ocria_dir() -> Path:
    return liteparse_dir() / "ocria-nano"


def runner() -> Path:
    return home() / "runner" / ("llama-server.exe" if os.name == "nt" else "llama-server")


__all__ = ["LITEPARSE_SETTING", "MISSING", "SETTING", "default_home", "doctr_dir", "home", "liteparse_dir", "model_dir",
           "ocria_dir", "profile_setting", "runner"]
