"""The stage engine: runs one task through the stages its line definition declares.

M1 runs bug-fix tasks through the build loop (see ``SKIP``):

    build (builder + step check)  ->  review (engine-run tests + exit check)
        ->  release (review point: a person decides)  ->  retro (proposal + step check)

The engine, not a model, decides the next stage, so every stage has its judge and every run ends
with a run record. A judge failure sends the work back to the builder with the judge's feedback, up
to the line's ``limits.max_retries_per_stage``; past that, or when anything else goes wrong, the run
stops and waits for a person (an unplanned intervention in the measures).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import knowledge as kb_mod
from . import records as records_mod
from . import repo as repo_mod
from .checks import CheckResult
from .lines import Line, resolve
from .runner import AgentResult
from .store import now_iso, parse_iso, read_json, write_json, write_text

log = logging.getLogger("software-factory.engine")

#: Which loops and stages a task type skips. App settings, kept out of the line definition schema.
#: TODO(@xg-gh-25): which stages a task type may skip, once the schema says so.
SKIP: dict[str, dict[str, Any]] = {
    "bug-fix": {"loops": ["requirement"], "stages": ["spec"]},
}
SUPPORTED_STAGES = ("build", "review", "release", "retro")


@dataclass
class Limits:
    run_credits: float = 30.0
    builder_credits: float = 6.0
    judge_credits: float = 2.0
    builder_turns: int = 40
    judge_turns: int = 20
    retro_credits: float = 2.0


@dataclass
class EngineDeps:
    data_dir: Path
    app_root: Path
    lines: Callable[[], list[Line]]
    knowledge: kb_mod.KnowledgeBase
    records: records_mod.Records
    runner: Any  # runner.AgentRunner, or None when Kiro Crew gives the app no agent tasks
    tests: Any  # checks.SandboxedTests or a test double
    team_of: Callable[[str], str]
    limits: Limits = field(default_factory=Limits)


class EngineError(ValueError):
    pass


def parse_verdict(reply: str, judge: str) -> dict[str, Any] | None:
    """The last JSON object in a judge's reply, checked for the verdict fields, or None."""
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", reply, re.S)
    candidates = blocks or re.findall(r"(\{.*\})", reply, re.S)
    for raw in reversed(candidates):
        try:
            v = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(v, dict) or v.get("result") not in ("pass", "fail"):
            continue
        criteria = [
            {"id": str(c.get("id", ""))[:40], "met": bool(c.get("met")), "evidence": str(c.get("evidence", ""))[:600]}
            for c in v.get("criteria") or []
            if isinstance(c, dict)
        ]
        cited = [str(x)[:20] for x in v.get("knowledge_cited") or [] if isinstance(x, str)]
        return {
            "judge": judge,
            "stage": str(v.get("stage", ""))[:40],
            "result": v["result"],
            "criteria": criteria,
            "feedback": str(v.get("feedback", ""))[:2000],
            "knowledge_cited": cited,
        }
    return None


#: Limits on what goes into a prompt and what a builder may return.
MAX_PROMPT_FILES_BYTES = 200_000
MAX_RETURNED_FILES = 20
MAX_RETURNED_FILE_BYTES = 200_000
_FILE_BLOCK = re.compile(r"^<<<FILE[ \t]+([^\n]+?)[ \t]*\n(.*?)\n?>>>END[ \t]*$", re.S | re.M)
_PROPOSAL_BLOCK = re.compile(r"^<<<PROPOSAL[ \t]*\n(.*?)\n?>>>END[ \t]*$", re.S | re.M)
_SAFE_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")


def files_block(root: Path) -> str:
    """Every text file under *root*, as the ``=== FILE ===`` blocks the prompts describe."""
    parts, total = [], 0
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = path.relative_to(root).as_posix()
        if "/." in "/" + rel or "__pycache__" in rel or rel.endswith(".pyc"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        total += len(text)
        if total > MAX_PROMPT_FILES_BYTES:
            raise EngineError(f"the files for this step are larger than {MAX_PROMPT_FILES_BYTES} bytes")
        parts.append(f"=== FILE: {rel} ===\n{text.rstrip()}\n=== END FILE ===")
    return "\n\n".join(parts)


def returned_files(reply: str) -> dict[str, str]:
    """The files a builder returned, by path relative to the repository. Unsafe paths are refused."""
    out: dict[str, str] = {}
    for m in _FILE_BLOCK.finditer(reply):
        rel = m.group(1).strip().removeprefix("repo/")
        parts = rel.split("/")
        if not _SAFE_PATH.match(rel) or ".." in parts or any(p.startswith(".") for p in parts):
            raise EngineError(f"the builder returned a file with a path that is not allowed: {rel[:80]!r}")
        body = m.group(2)
        if len(body) > MAX_RETURNED_FILE_BYTES:
            raise EngineError(f"the builder returned {rel} larger than {MAX_RETURNED_FILE_BYTES} bytes")
        out[rel] = body if body.endswith("\n") else body + "\n"
    if len(out) > MAX_RETURNED_FILES:
        raise EngineError(f"the builder returned more than {MAX_RETURNED_FILES} files")
    return out


def returned_proposal(reply: str) -> str | None:
    m = _PROPOSAL_BLOCK.search(reply)
    return m.group(1).strip() + "\n" if m else None


def _render(template: Path, **values: str) -> str:
    text = template.read_text(encoding="utf-8")
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    return text


class Engine:
    def __init__(self, deps: EngineDeps) -> None:
        self.d = deps
        self.state_file = deps.data_dir / "state.json"
        self.runs_dir = deps.data_dir / "runs"
        self.repo_dir = deps.data_dir / "repo" / "storefront"
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._state: dict[str, Any] = read_json(self.state_file, default=None) or {"runs": {}}

    # ----- state ---------------------------------------------------------------------------- #

    def _save(self) -> None:
        write_json(self.state_file, self._state)

    def runs(self) -> list[dict[str, Any]]:
        return sorted(self._state["runs"].values(), key=lambda r: r["started_at"], reverse=True)

    def get(self, run_id: str) -> dict[str, Any]:
        run = self._state["runs"].get(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    def recover(self) -> None:
        """After a gateway restart, a run that was inside a stage waits for a person to retry it."""
        for run in self._state["runs"].values():
            if run["state"] == "running":
                self._escalate(run, "Kiro Crew restarted while this stage was running.")
        self._save()

    async def stop_all(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    # ----- tasks ---------------------------------------------------------------------------- #

    def tasks(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted((self.d.app_root / "example" / "tasks").glob("*/task.json")):
            t = json.loads(p.read_text(encoding="utf-8"))
            t["dir"] = str(p.parent)
            out.append(t)
        return out

    def _task(self, key: str) -> dict[str, Any]:
        for t in self.tasks():
            if t["key"] == key:
                return t
        raise EngineError(f"no example task {key!r}")

    # ----- start and decide ----------------------------------------------------------------- #

    async def start_run(self, task_key: str) -> dict[str, Any]:
        if self.d.runner is None:
            raise EngineError("this Kiro Crew does not give the app agent tasks, so runs cannot start")
        task = self._task(task_key)
        line, why = resolve(self.d.lines(), task["label"])
        if line is None:
            raise EngineError(f"the task cannot start: {why}")
        if task["task_type"] not in (line.doc.get("line") or {}).get("task_types", []):
            raise EngineError(f"line {line.id} does not take {task['task_type']} tasks")
        if task["task_type"] not in SKIP:
            raise EngineError(f"M1 runs only bug-fix tasks, not {task['task_type']}")
        plan = self._plan(line, task["task_type"])
        async with self._lock:
            active = [r for r in self._state["runs"].values() if r["line_id"] == line.id and r["state"] in ("running", "waiting", "escalated")]
            limit = int((line.doc.get("limits") or {}).get("parallel_runs") or 1)
            if len([r for r in active if r["state"] == "running"]) >= limit:
                raise EngineError(f"line {line.id} already runs {limit} tasks")
            run_id = f"run-{now_iso()[:10].replace('-', '')}-{secrets.token_hex(3)}"
            run = {
                "id": run_id,
                "task_key": task["key"],
                "task_id": task["id"],
                "title": task["title"],
                "task_type": task["task_type"],
                "line_id": line.id,
                "line_name": (line.doc.get("line") or {}).get("name", line.id),
                "plan": [{"name": s["name"], "judge": s.get("judge"), "review_point": s.get("review_point"), "loop": "build"} for s in plan],
                "plan_index": 0,
                "attempts": {},
                "state": "running",
                "waiting_on": None,
                "stages": [],
                "feedback": [],
                "notes": [],
                "human_actions": [],
                "knowledge": {"loaded": [], "cited": [], "proposed": []},
                "release": None,
                "started_at": now_iso(),
                "ended_at": None,
                "end_state": None,
                "error": None,
            }
            self._state["runs"][run_id] = run
            self._save()
        work = self.runs_dir / run_id
        work.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(repo_mod.clone_for_run, self.repo_dir, work / "engine", f"run/{run_id}")
        self._spawn(run)
        return run

    def _plan(self, line: Line, task_type: str) -> list[dict[str, Any]]:
        skip = SKIP.get(task_type, {})
        plan = []
        for loop in ("requirement", "build"):
            if loop in skip.get("loops", []):
                continue
            for st in line.stages(loop):
                if st.get("name") in skip.get("stages", []):
                    continue
                if st.get("name") not in SUPPORTED_STAGES:
                    raise EngineError(f"M1 has no handler for stage {st.get('name')!r}")
                plan.append(st)
        return plan

    async def decide(self, run_id: str, *, decision: str, role: str, note: str = "") -> dict[str, Any]:
        async with self._lock:
            run = self.get(run_id)
            w = run.get("waiting_on")
            if run["state"] not in ("waiting", "escalated") or not w:
                raise EngineError("this run is not waiting for a person")
            if role != w["role"]:
                raise EngineError(f"this decision is for the {w['role']} role")
            waited = int((parse_iso(now_iso()) - parse_iso(w["since"])).total_seconds())
            note = note.strip()[:1000]
            if w["kind"] == "review_point":
                if decision not in ("approve", "send_back"):
                    raise EngineError("decide approve or send_back")
                if decision == "send_back" and not note:
                    raise EngineError("say why it goes back")
                run["human_actions"].append({
                    "stage": w["stage"], "kind": "review_point", "review_point": w["review_point"],
                    "role": role, "decision": decision, "waited_seconds": waited,
                })
                if note:
                    run["notes"].append({"review_point": w["review_point"], "role": role, "decision": decision, "note": note})
                self._close_stage(run, "passed" if decision == "approve" else "sent_back")
                if decision == "send_back":
                    run["feedback"].append(f"The {role.replace('_', ' ')} sent this back at the {w['review_point']} review point: {note}")
                    run["plan_index"] = self._index_of(run, "build")
                    run["attempts"]["build"] = 0
                else:
                    run["approved_release"] = True
            else:  # an escalation: the person retries the stage or stops the run
                if decision not in ("retry", "stop"):
                    raise EngineError("decide retry or stop")
                run["human_actions"].append({
                    "stage": w["stage"], "kind": "unplanned", "review_point": None,
                    "role": role, "decision": decision, "waited_seconds": waited,
                })
                if note:
                    run["notes"].append({"review_point": None, "role": role, "decision": decision, "note": note})
                    run["feedback"].append(f"The {role.replace('_', ' ')} said: {note}")
                if decision == "stop":
                    run["waiting_on"] = None
                    self._finish(run, "stopped")
                    self._save()
                    return run
                run["attempts"][w["stage"]] = 0
            run["waiting_on"] = None
            run["state"] = "running"
            self._save()
        self._spawn(run)
        return run

    # ----- the drive loop ------------------------------------------------------------------- #

    def _spawn(self, run: dict[str, Any]) -> None:
        task = asyncio.ensure_future(self._drive(run["id"]))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _drive(self, run_id: str) -> None:
        run = self.get(run_id)
        try:
            while run["state"] == "running" and run["plan_index"] < len(run["plan"]):
                if sum(s.get("credits", 0.0) for s in run["stages"]) >= self.d.limits.run_credits:
                    self._escalate(run, f"The run reached its {self.d.limits.run_credits:g}-credit cap.")
                    break
                st = run["plan"][run["plan_index"]]
                name = st["name"]
                if name == "build":
                    await self._stage_build(run)
                elif name == "review":
                    await self._stage_review(run)
                elif name == "release":
                    await self._stage_release(run, st)
                elif name == "retro":
                    await self._stage_retro(run)
                self._save()
            if run["state"] == "running":
                self._finish(run, "released")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # anything unexpected stops the run and asks a person
            log.exception("run %s failed", run_id)
            self._escalate(run, f"{type(exc).__name__}: {str(exc)[:300]}")
        finally:
            self._save()

    def _index_of(self, run: dict[str, Any], name: str) -> int:
        return next(i for i, s in enumerate(run["plan"]) if s["name"] == name)

    def _line(self, run: dict[str, Any]) -> Line:
        line = next((ln for ln in self.d.lines() if ln.id == run["line_id"]), None)
        if line is None:
            raise EngineError(f"line {run['line_id']} is gone")
        return line

    def _max_retries(self, run: dict[str, Any]) -> int:
        return int((self._line(run).doc.get("limits") or {}).get("max_retries_per_stage") or 1)

    def _open_stage(self, run: dict[str, Any], name: str, kind: str, **extra: Any) -> dict[str, Any]:
        attempt = sum(1 for s in run["stages"] if s["name"] == name and s["kind"] == kind) + 1
        s = {"name": name, "loop": "build", "kind": kind, "attempt": attempt, "status": "running",
             "started_at": now_iso(), "ended_at": None, "credits": 0.0, "turns": 0, "stopped": "",
             "verdict": None, "summary": "", **extra}
        run["stages"].append(s)
        run["current"] = name
        self._save()
        return s

    def _close_stage(self, run: dict[str, Any], status: str) -> None:
        for s in reversed(run["stages"]):
            if s["status"] in ("running", "waiting"):
                s["status"] = status
                s["ended_at"] = now_iso()
                return

    def _escalate(self, run: dict[str, Any], reason: str) -> None:
        self._close_stage(run, "stopped")
        stage = run["plan"][run["plan_index"]]["name"] if run["plan_index"] < len(run["plan"]) else "end"
        run["state"] = "escalated"
        run["waiting_on"] = {"kind": "escalation", "stage": stage, "review_point": None, "role": "line_owner", "since": now_iso(), "reason": reason}

    def _finish(self, run: dict[str, Any], end_state: str) -> None:
        run["state"] = end_state
        run["end_state"] = end_state
        run["ended_at"] = now_iso()
        run["current"] = None
        self.d.records.write(records_mod.from_run(run, self.d.team_of(run["line_id"])))

    def _knowledge_dir(self, work: Path, run: dict[str, Any]) -> list[str]:
        """Copy the line's approved entries into a work folder; record them as loaded."""
        dest = work / "knowledge"
        dest.mkdir(parents=True, exist_ok=True)
        ids = []
        for e in self.d.knowledge.approved_for(run["line_id"]):
            write_text(dest / f"{e.id}.md", kb_mod.render(e))
            ids.append(e.id)
        loaded = run["knowledge"]["loaded"]
        loaded.extend(i for i in ids if i not in loaded)
        return ids

    def _task_md(self, run: dict[str, Any]) -> str:
        t = self._task(run["task_key"])
        crit = "\n".join(f"- {c['id']}: {c['text']}" for c in t["criteria"])
        return f"# {t['id']}: {t['title']}\n\nType: {t['task_type']}\n\n{t['body']}\n\n## Acceptance criteria\n\n{crit}\n"

    def _fresh_dir(self, run: dict[str, Any], name: str) -> Path:
        d = self.runs_dir / run["id"] / name
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        return d

    async def _agent(self, run: dict[str, Any], stage: dict[str, Any], *, agent: str, label: str, prompt: str,
                     work: Path, max_turns: int, max_credits: float) -> AgentResult:
        """One agent task. The files in *work* are appended to *prompt*; the agent has no tools."""
        full = prompt.rstrip() + "\n\n# Files\n\n" + await asyncio.to_thread(files_block, work)
        result: AgentResult = await self.d.runner.run(
            agent=agent, label=label, prompt=full, work_dir=work,
            max_turns=max_turns, max_credits=max_credits,
        )
        stage["credits"] = round(stage.get("credits", 0.0) + result.credits, 4)
        stage["turns"] = stage.get("turns", 0) + result.turns
        stage["stopped"] = result.stopped
        return result

    async def _judge(self, run: dict[str, Any], stage_name: str, judge: str, template: str, work: Path) -> dict[str, Any] | None:
        line = self._line(run)
        s = self._open_stage(run, stage_name, "judge", judge=judge)
        prompt = _render(self.d.app_root / "prompts" / template, line_name=line.doc["line"]["name"], line_id=line.id, stage=stage_name)
        verdict = None
        for _ in range(2):  # one re-ask when the verdict cannot be read
            res = await self._agent(run, s, agent="sf-judge", label=judge, prompt=prompt, work=work,
                                    max_turns=self.d.limits.judge_turns, max_credits=self.d.limits.judge_credits)
            verdict = parse_verdict(res.reply, judge)
            if verdict is not None:
                break
        if verdict is None:
            self._escalate(run, f"The {judge} judge's verdict could not be read.")
            return None
        s["verdict"] = verdict
        s["summary"] = verdict["feedback"][:300] if verdict["result"] == "fail" else "pass"
        cited = run["knowledge"]["cited"]
        loaded = set(run["knowledge"]["loaded"])
        cited.extend(i for i in verdict["knowledge_cited"] if i in loaded and i not in cited)
        self._close_stage(run, "passed" if verdict["result"] == "pass" else "failed")
        return verdict

    def _send_back(self, run: dict[str, Any], feedback: str) -> None:
        """Back to the builder with *feedback*; past the retry limit, wait for a person instead."""
        run["feedback"].append(feedback)
        run["plan_index"] = self._index_of(run, "build")
        n = run["attempts"].get("build", 0)
        if n >= self._max_retries(run):
            self._escalate(run, f"The build was sent back after {n} attempts. Last feedback: {feedback[:300]}")

    async def _stage_build(self, run: dict[str, Any]) -> None:
        run["attempts"]["build"] = run["attempts"].get("build", 0) + 1
        line = self._line(run)
        work = self._fresh_dir(run, f"build-{run['attempts']['build']}")
        engine_dir = self.runs_dir / run["id"] / "engine"
        await asyncio.to_thread(repo_mod.export_tree, engine_dir, "HEAD", work / "repo")
        write_text(work / "task.md", self._task_md(run))
        self._knowledge_dir(work, run)
        if run["feedback"]:
            write_text(work / "feedback.md", "# Why the previous attempt was sent back\n\n" + "\n\n".join(f"- {f}" for f in run["feedback"][-3:]) + "\n")
        s = self._open_stage(run, "build", "agent", agent="sf-builder")
        prompt = _render(self.d.app_root / "prompts" / "build.md", line_name=line.doc["line"]["name"], line_id=line.id)
        res = await self._agent(run, s, agent="sf-builder", label="build", prompt=prompt, work=work,
                                max_turns=self.d.limits.builder_turns, max_credits=self.d.limits.builder_credits)
        try:
            files = returned_files(res.reply)
        except EngineError as exc:
            self._close_stage(run, "done")
            self._send_back(run, str(exc))
            return
        for rel, body in files.items():
            write_text(work / "repo" / rel, body)
        s["summary"] = (_FILE_BLOCK.sub("", res.reply).strip() or f"returned {len(files)} file(s)")[:600]
        s["files"] = sorted(files)
        changed = await asyncio.to_thread(
            repo_mod.collect_changes, work / "repo", engine_dir, f"{run['task_id']}: build attempt {run['attempts']['build']}"
        )
        self._close_stage(run, "done")
        diff = await asyncio.to_thread(repo_mod.diff, engine_dir)
        if not changed and not diff.strip():
            self._send_back(run, "The builder changed no files.")
            return
        jwork = self._fresh_dir(run, f"step-check-{run['attempts']['build']}")
        write_text(jwork / "task.md", self._task_md(run))
        write_text(jwork / "diff.patch", diff)
        self._knowledge_dir(jwork, run)
        verdict = await self._judge(run, "build", "step-check", "step-check.md", jwork)
        if verdict is None:
            return
        if verdict["result"] == "fail":
            self._send_back(run, f"Step check: {verdict['feedback']}")
            return
        run["plan_index"] += 1

    async def _stage_review(self, run: dict[str, Any]) -> None:
        engine_dir = self.runs_dir / run["id"] / "engine"
        task = self._task(run["task_key"])
        n = run["attempts"].get("build", 1)
        check_dir = self.runs_dir / run["id"] / f"check-{n}"
        s = self._open_stage(run, "review", "check")
        await asyncio.to_thread(repo_mod.prepare_check, engine_dir, check_dir, [Path(task["dir"]) / task["acceptance_test"]])
        result: CheckResult = await self.d.tests.run(check_dir)
        s["summary"] = "tests passed" if result.passed else "tests failed"
        self._close_stage(run, "passed" if result.passed else "failed")
        if not result.passed:  # a failed test is a failed review; no judge credits spent on it
            self._send_back(run, "The tests the engine ran failed:\n" + result.output[-1500:])
            return
        jwork = self._fresh_dir(run, f"exit-check-{n}")
        write_text(jwork / "task.md", self._task_md(run))
        write_text(jwork / "diff.patch", await asyncio.to_thread(repo_mod.diff, engine_dir))
        write_text(jwork / "test-output.txt", f"ENGINE RESULT: {'PASSED' if result.passed else 'FAILED'}\n\n{result.output}")
        self._knowledge_dir(jwork, run)
        verdict = await self._judge(run, "review", "exit-check", "exit-check.md", jwork)
        if verdict is None:
            return
        if verdict["result"] == "fail":
            self._send_back(run, f"Exit check: {verdict['feedback']}")
            return
        run["plan_index"] += 1

    async def _stage_release(self, run: dict[str, Any], st: dict[str, Any]) -> None:
        if run.pop("approved_release", False):
            engine_dir = self.runs_dir / run["id"] / "engine"
            tag = f"release-{run['id']}"
            commit = await asyncio.to_thread(
                repo_mod.release, self.repo_dir, engine_dir, f"run/{run['id']}", tag, f"{run['task_id']}: {run['title']}"
            )
            run["release"] = {"commit": commit, "tag": tag, "at": now_iso()}
            run["plan_index"] += 1
            return
        rp = st.get("review_point") or "release"
        line = self._line(run)
        self._open_stage(run, "release", "review_point", review_point=rp)
        run["stages"][-1]["status"] = "waiting"
        run["state"] = "waiting"
        run["waiting_on"] = {"kind": "review_point", "stage": "release", "review_point": rp, "role": line.owner_for(rp) or "release_owner", "since": now_iso(), "reason": ""}

    async def _stage_retro(self, run: dict[str, Any]) -> None:
        line = self._line(run)
        work = self._fresh_dir(run, "retro")
        notes = ["# Run notes", "", self._task_md(run), "## Notes people wrote at review points", ""]
        notes += [f"- {n['role']} at {n['review_point'] or 'an escalation'} ({n['decision']}): \"{n['note']}\"" for n in run["notes"]] or ["- none"]
        notes += ["", "## Judge feedback", ""]
        notes += [f"- {s['verdict']['judge']} on {s['name']}: {s['verdict']['feedback']}" for s in run["stages"] if s.get("verdict") and s["verdict"]["result"] == "fail"] or ["- none"]
        write_text(work / "run-notes.md", "\n".join(notes) + "\n")
        self._knowledge_dir(work, run)
        s = self._open_stage(run, "retro", "agent", agent="sf-retro")
        prompt = _render(self.d.app_root / "prompts" / "retro.md", line_name=line.doc["line"]["name"], line_id=line.id)
        res = await self._agent(run, s, agent="sf-retro", label="retro", prompt=prompt, work=work,
                                max_turns=self.d.limits.judge_turns, max_credits=self.d.limits.retro_credits)
        s["summary"] = _PROPOSAL_BLOCK.sub("", res.reply).strip()[:300]
        self._close_stage(run, "done")
        proposal = work / "proposal.md"
        text = returned_proposal(res.reply)
        if text:
            write_text(proposal, text)
        if proposal.is_file():
            try:
                entry = kb_mod.parse(proposal.read_text(encoding="utf-8")[:8000])
                problems = kb_mod.check_proposal(entry)
            except ValueError as exc:
                entry, problems = None, [str(exc)]
            if entry is not None and not problems:
                verdict = await self._judge(run, "retro", "step-check", "retro-check.md", work)
                if verdict is None:
                    return
                if verdict["result"] == "pass":
                    entry.meta["applies_to"] = [line.id]
                    new = self.d.knowledge.propose(entry, line_id=line.id, run_id=run["id"])
                    run["knowledge"]["proposed"].append(new.id)
                else:
                    s["summary"] += f" (proposal not kept: {verdict['feedback'][:200]})"
            else:
                s["summary"] += f" (proposal not kept: {'; '.join(problems)})"
        run["plan_index"] += 1
