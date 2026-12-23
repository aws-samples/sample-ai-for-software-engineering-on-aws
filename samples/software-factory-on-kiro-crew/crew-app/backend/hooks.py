"""software-factory: the in-gateway entry points named in app.json.

Kiro Crew loads this file by path, so the app's code in ``backend/software_factory/`` is imported
under a private module name. That keeps its relative imports working and keeps its module names
from meeting another app's. Nothing here opens a listening socket: the routes are served by the
gateway's own HTTP server under ``/api/apps/software-factory/``.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

_PKG_DIR = Path(__file__).resolve().parent / "software_factory"
_NS = "_software_factory_app"


def _load() -> Any:
    mod = sys.modules.get(_NS)
    if mod is not None and getattr(mod, "__file__", "") == str(_PKG_DIR / "__init__.py"):
        return mod
    _unload()
    spec = importlib.util.spec_from_file_location(
        _NS, _PKG_DIR / "__init__.py", submodule_search_locations=[str(_PKG_DIR)]
    )
    if spec is None or spec.loader is None:
        raise ImportError("software-factory: backend package not found")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_NS] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        _unload()
        raise
    return mod


def _unload() -> None:
    for key in [k for k in sys.modules if k == _NS or k.startswith(_NS + ".")]:
        sys.modules.pop(key, None)


@dataclass(frozen=True)
class Route:
    """The three fields the gateway reads from each route (method, path, handler)."""

    method: str
    path: str
    handler: Callable[..., Any]


def register_routes(ctx: Any) -> list[Route]:
    pkg = _load()
    service = pkg.service.get_service(ctx)
    return [Route(m, p, h) for m, p, h in pkg.http.routes(service)]


async def on_startup(ctx: Any) -> None:
    pkg = _load()
    await pkg.service.get_service(ctx).start()


async def on_shutdown(ctx: Any) -> None:
    try:
        pkg = sys.modules.get(_NS)
        if pkg is not None:
            await pkg.service.stop_service(getattr(ctx, "name", "software-factory"))
    finally:
        _unload()
