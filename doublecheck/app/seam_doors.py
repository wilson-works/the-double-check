from __future__ import annotations

from collections.abc import Callable
from typing import Any

from doublecheck.app import builds, vault_cases, vault_return
from doublecheck.app.vault_words import VaultRefused


def _publish(srv: Any, _body: dict[str, Any]) -> dict[str, Any]:
    return builds.publish(srv.vault, str(srv.site.get("reviewer") or ""))


def _use(srv: Any, body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body.get("id"), str):
        raise VaultRefused("Say which build.")
    return builds.use_again(srv.vault, body["id"])


GET: dict[str, Callable[[Any], Any]] = {"/api/builds": lambda srv: builds.listing(srv.vault),
                                        "/api/cases": lambda srv: (vault_cases.take(srv.vault), vault_cases.listing(srv.vault))[1]}
POST: dict[str, Callable[[Any, dict[str, Any]], Any]] = {"/api/builds/publish": _publish, "/api/builds/use": _use,
                                                         "/api/cases/take": lambda srv, _b: vault_cases.take(srv.vault),
                                                         "/api/cases/open": lambda srv, b: {"meta": vault_return.open_case(
                                                             srv.vault, b.get("folder") if isinstance(b.get("folder"), str) else "")}}
