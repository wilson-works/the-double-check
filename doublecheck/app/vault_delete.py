from __future__ import annotations

import os
import shutil
import uuid

from doublecheck.app.vault_words import SHA, VaultRefused


class Deleting:

    def _sweep_deleted(self) -> None:
        for p in (self.root / "work").glob("deleted-*"):
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)

    def delete(self, sha: str) -> None:
        folder = self.doc_dir(sha)
        if not folder.is_dir() or folder.is_symlink():
            raise VaultRefused("There is no such document.")
        aside = self._sub("work", f"deleted-{uuid.uuid4().hex}")
        try:
            os.replace(folder, aside)
        except OSError:
            raise VaultRefused("It could not be deleted just now: one of its files is open. Try again in a moment.") from None
        self._forget(sha)
        self._sweep_deleted()

    def delete_all(self) -> int:
        folder = self._sub("docs")
        shas = [p.name for p in sorted(folder.iterdir()) if p.is_dir() and SHA.match(p.name)] if folder.is_dir() else []
        for sha in shas:
            self.delete(sha)
        return len(shas)
