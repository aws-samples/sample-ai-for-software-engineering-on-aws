"""Routes under /api/apps/software-factory/. The gateway serves them; the app opens no port.

Every route that changes something (start a run, decide at a review point, approve a knowledge
entry) first asks the gateway whether the request comes from the dashboard owner
(``ctx.require_owner``) and returns the gateway's own refusal when it does not.
"""

from __future__ import annotations

import json
import re
from typing import Any, Awaitable, Callable

from aiohttp import web

from .engine import EngineError

ROLES = ("product_owner", "engineers", "release_owner", "domain_expert", "line_owner")
_RUN_ID = re.compile(r"^run-\d{8}-[0-9a-f]{6}$")
_ENTRY_ID = re.compile(r"^[A-Z]{2,5}-\d{3}$")
MAX_BODY = 16_384

Handler = Callable[[web.Request, Any], Awaitable[web.StreamResponse]]


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda d: json.dumps(d, ensure_ascii=False))


def _err(message: str, status: int = 400) -> web.Response:
    return _json({"error": message}, status)


async def _body(request: web.Request) -> dict[str, Any]:
    if request.content_length is not None and request.content_length > MAX_BODY:
        raise EngineError("the request body is too large")
    raw = await request.content.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise EngineError("the request body is too large")
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise EngineError("the request body is not JSON") from None
    if not isinstance(data, dict):
        raise EngineError("the request body is not a JSON object")
    return data


def _owner_only(svc: Any, operation: str, fn: Handler) -> Handler:
    async def wrapped(request: web.Request, ctx: Any) -> web.StreamResponse:
        check = getattr(svc.ctx, "require_owner", None)
        if check is None:  # fail closed on a host that cannot say who is asking
            return _err("this Kiro Crew cannot confirm the request comes from the owner", 403)
        refusal = await check(request, operation)
        if refusal is not None:
            return refusal
        try:
            return await fn(request, ctx)
        except EngineError as exc:
            return _err(str(exc), 409)
        except KeyError:
            return _err("not found", 404)
    return wrapped


def routes(svc: Any) -> list[tuple[str, str, Handler]]:
    async def status(_r: web.Request, _c: Any) -> web.Response:
        return _json(svc.status())

    async def org(_r: web.Request, _c: Any) -> web.Response:
        return _json(svc.org())

    async def lines(_r: web.Request, _c: Any) -> web.Response:
        return _json({"lines": [ln.to_api() for ln in svc.lines()]})

    async def knowledge(_r: web.Request, _c: Any) -> web.Response:
        return _json(svc.knowledge_view())

    async def measured(_r: web.Request, _c: Any) -> web.Response:
        return _json(svc.measured())

    async def tasks(_r: web.Request, _c: Any) -> web.Response:
        return _json({"tasks": [{k: v for k, v in t.items() if k != "dir"} for t in svc.engine.tasks()]})

    async def runs(_r: web.Request, _c: Any) -> web.Response:
        return _json({"runs": svc.engine.runs()})

    async def run(request: web.Request, _c: Any) -> web.Response:
        run_id = request.match_info.get("run_id", "")
        if not _RUN_ID.match(run_id):
            return _err("not found", 404)
        try:
            return _json(svc.engine.get(run_id))
        except KeyError:
            return _err("not found", 404)

    async def start(request: web.Request, _c: Any) -> web.Response:
        body = await _body(request)
        return _json(await svc.engine.start_run(str(body.get("task", ""))[:40]), 201)

    async def decide(request: web.Request, _c: Any) -> web.Response:
        run_id = request.match_info.get("run_id", "")
        if not _RUN_ID.match(run_id):
            return _err("not found", 404)
        body = await _body(request)
        role = str(body.get("role", ""))
        if role not in ROLES:
            return _err("unknown role")
        return _json(await svc.engine.decide(
            run_id, decision=str(body.get("decision", "")), role=role, note=str(body.get("note", ""))[:1000]
        ))

    async def decide_entry(request: web.Request, _c: Any) -> web.Response:
        entry_id = request.match_info.get("entry_id", "")
        if not _ENTRY_ID.match(entry_id):
            return _err("not found", 404)
        body = await _body(request)
        if body.get("role") != "domain_expert":
            return _err("knowledge entries are approved by the domain expert role", 403)
        decision = body.get("decision")
        if decision not in ("approve", "reject"):
            return _err("decide approve or reject")
        try:
            entry = svc.knowledge.decide(entry_id, approve=decision == "approve", role="domain_expert", note=str(body.get("note", "")))
        except ValueError as exc:
            raise EngineError(str(exc)) from None
        return _json(entry.to_api())

    return [
        ("GET", "/status", status),
        ("GET", "/org", org),
        ("GET", "/lines", lines),
        ("GET", "/knowledge", knowledge),
        ("GET", "/measured", measured),
        ("GET", "/tasks", tasks),
        ("GET", "/runs", runs),
        ("GET", "/runs/{run_id}", run),
        ("POST", "/runs", _owner_only(svc, "start_run", start)),
        ("POST", "/runs/{run_id}/decision", _owner_only(svc, "decide", decide)),
        ("POST", "/knowledge/{entry_id}/decision", _owner_only(svc, "decide_entry", decide_entry)),
    ]
