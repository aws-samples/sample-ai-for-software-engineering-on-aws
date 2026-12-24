"""Wiring: one Service per app context, holding the engine, the knowledge base and the records."""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Any

from . import measures, synthetic
from .checks import SandboxedTests
from .engine import Engine, EngineDeps
from .knowledge import KnowledgeBase
from .lines import Line, load_lines
from .records import Records
from .repo import RepoError, ensure_repo
from .runner import PoolRunner, RunnerUnavailable

APP_ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("software-factory")

_SERVICES: dict[str, "Service"] = {}


class Service:
    def __init__(self, ctx: Any, *, runner: Any = "pool", tests: Any = None, app_root: Path = APP_ROOT) -> None:
        self.ctx = ctx
        self.app_root = app_root
        self.data_dir = Path(ctx.data_dir)
        self.knowledge = KnowledgeBase(self.data_dir / "knowledge")
        self.records = Records(self.data_dir / "records")
        self.runner_problem = ""
        if runner == "pool":
            try:
                runner = PoolRunner(ctx)
            except RunnerUnavailable as exc:
                runner, self.runner_problem = None, str(exc)
        self.engine = Engine(EngineDeps(
            data_dir=self.data_dir,
            app_root=app_root,
            lines=self.lines,
            knowledge=self.knowledge,
            records=self.records,
            runner=runner,
            tests=tests or SandboxedTests(),
            team_of=self.team_of,
        ))
        self.repo_problem = ""

    # ----- lifecycle ------------------------------------------------------------------------ #

    async def start(self) -> None:
        await asyncio.to_thread(self.prepare)
        self.engine.recover()

    def prepare(self) -> None:
        """Create what the app needs in its data folder, once; safe to call again."""
        self.knowledge.ensure(seed_dir=self.app_root / "example" / "knowledge")
        if not self.records.synthetic():
            self.records.write_synthetic(synthetic.generate())
        try:
            ensure_repo(self.engine.repo_dir, self.app_root / "example" / "storefront")
        except (RepoError, OSError) as exc:
            self.repo_problem = str(exc)

    async def stop(self) -> None:
        await self.engine.stop_all()

    # ----- reads ---------------------------------------------------------------------------- #

    def lines(self) -> list[Line]:
        return load_lines(self.app_root / "lines", self.app_root / "policies")

    def team_of(self, line_id: str) -> str:
        for team, ids in synthetic.TEAMS.items():
            if line_id in ids:
                return team
        return "Unassigned"

    def status(self) -> dict[str, Any]:
        lines = self.lines()
        return {
            "app_version": "0.1.0",
            "sdk_level": getattr(self.ctx, "sdk_level", None),
            "agent_tasks": self.runner_problem or "available",
            "example_repository": self.repo_problem or "ready",
            "git": "found" if shutil.which("git") else "missing",
            "line_definitions": len(lines),
            "valid_line_definitions": sum(1 for ln in lines if ln.valid),
        }

    def org(self) -> dict[str, Any]:
        org = self.records.synthetic()
        recs, board = org.get("records", []), org.get("board", [])
        by_line = []
        for ln in org.get("lines", []):
            m = measures.compute(recs, board, line=ln["id"])
            by_line.append({**{k: ln[k] for k in ("id", "name", "team", "synthetic", "has_yaml", "approved_entries", "stations")}, "measures": _brief(m)})
        teams = [{"team": t, "measures": _brief(measures.compute(recs, board, team=t))} for t in synthetic.TEAMS]
        return {
            "synthetic": True,
            "seed": org.get("seed"),
            "first_week": org.get("first_week"),
            "weeks": org.get("weeks"),
            "organization": measures.compute(recs, board),
            "by_task_type": {tt: _brief(measures.compute(recs, board, task_type=tt)) for tt, _ in synthetic.TASK_TYPES},
            "teams": teams,
            "lines": by_line,
        }

    def measured(self) -> dict[str, Any]:
        recs = self.records.measured_records()
        return {"synthetic": False, "records": recs, "count": len(recs)}

    def knowledge_view(self) -> dict[str, Any]:
        org = self.records.synthetic()
        measured = self.records.measured_records()
        storefront = "anycompany-storefront"
        approved = [e.to_api() for e in self.knowledge.list("approved")]
        uses: dict[str, dict[str, int]] = {}
        for r in measured:
            for kind in ("loaded", "cited"):
                for i in (r.get("knowledge") or {}).get(kind) or []:
                    uses.setdefault(i, {"loaded": 0, "cited": 0})[kind] += 1
        for e in approved:
            e["measured_runs"] = uses.get(e["id"], {"loaded": 0, "cited": 0})
        return {
            "approved": approved,
            "proposed": [e.to_api() for e in self.knowledge.list("proposed")],
            "retired": [e.to_api() for e in self.knowledge.list("retired")],
            "synthetic_tables": measures.knowledge_tables(org.get("records", []), line=storefront),
            "measured_tables": measures.knowledge_tables(measured, line=storefront),
        }


def _brief(m: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in m.items() if k != "weekly"}


def get_service(ctx: Any) -> Service:
    name = getattr(ctx, "name", "software-factory")
    svc = _SERVICES.get(name)
    if svc is None:
        svc = _SERVICES[name] = Service(ctx)
    return svc


async def stop_service(name: str) -> None:
    svc = _SERVICES.pop(name, None)
    if svc is not None:
        await svc.stop()
