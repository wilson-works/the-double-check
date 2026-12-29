"""Starts Double Check on this computer, and opens it in the browser.

    python -m doublecheck                                              open Double Check
    python -m doublecheck get-model --which qwen                       add a scan reader (setup_models.py)

It answers at this computer's own address only. The papers, what was hidden in them and the clean copies are kept in one folder
in the person's own Windows profile, or in the one named with --folder."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    return Path(base) / "Double Check" if base else Path.home() / ".double-check"


def main(argv: list[str]) -> int:
    os.chdir(HERE)  # the reading and the downloads are started from here, wherever this was started from
    if argv[:1] == ["get-model"]:
        from doublecheck import setup_models

        return setup_models.main(argv[1:])
    p = argparse.ArgumentParser(prog="python -m doublecheck", description="Hides the private details in your papers, on this computer.")
    p.add_argument("--folder", type=Path, default=None, help="where the papers and the clean copies are kept")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--no-browser", action="store_true", help="print the address and leave the browser alone")
    a = p.parse_args(argv)

    from doublecheck import setup_models
    from doublecheck.app import ready, server, site
    from doublecheck.app.vault import VaultRefused

    room = (a.folder or folder()).resolve()
    private, safe = room / "private", room / "safe"
    try:
        private.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("DOUBLECHECK_OUTBOX_ROOT", str(safe))
        srv = server.make_server({**site.default(str(private)), "edition": "standalone"}, a.port, runner=ready.read)
    except (OSError, VaultRefused) as why:
        print(f"Double Check did not start. {why}")
        return 3
    print("Double Check is open in your browser. Keep this window open while you use it, and close it when you are done.")
    print(f"Its address, on this computer only: {server.address(srv)}")
    print(f"Your papers and the clean copies are in {room}")
    if setup_models.reader_here():
        print(setup_models.recommend(setup_models.graphics_cards()))
        print(setup_models.TRIAL)
    else:
        print("It reads typed files now. To read scans and photos, add a scan reader on Home, under Models.")
    sys.stdout.flush()
    if not a.no_browser:
        webbrowser.open(server.address(srv))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
