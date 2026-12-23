"""The agent runner: one pooled Kiro Crew agent task per stage or judge.

Each task runs one of the app's own agents (agents/*.json) on a session of its own, in a work folder
under the app's data folder, with a step cap and a credit cap. The agents declare no tools at all:
the engine puts the files a step needs into the prompt and applies the files the builder returns,
so no agent reads, writes or runs anything itself.

Why no tools: on the kiro-cli harness, reads and searches (fs_read, grep, glob) run without a
permission request, so Kiro Crew refuses to run them in an unattended task, where it could not check
their paths (agent_turn_unattended.unasked_tools_refusal). Asking a person for every call would stop
the line. With no tools there is nothing to approve.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass
class AgentResult:
    reply: str
    credits: float = 0.0
    turns: int = 0
    stopped: str = ""


class AgentRunner(Protocol):
    async def run(
        self, *, agent: str, label: str, prompt: str, work_dir: Path, max_turns: int, max_credits: float
    ) -> AgentResult: ...


class RunnerUnavailable(RuntimeError):
    pass


class PoolRunner:
    def __init__(self, ctx: Any, max_concurrent: int = 2) -> None:
        turns = getattr(ctx, "turns", None)
        if turns is None or not hasattr(turns, "pool"):
            raise RunnerUnavailable(
                "this Kiro Crew does not give the app pooled agent tasks (permissions.agentTurns, 0.15.0 or later)"
            )
        self._pool = turns.pool(max_concurrent=max_concurrent)

    async def run(
        self, *, agent: str, label: str, prompt: str, work_dir: Path, max_turns: int, max_credits: float
    ) -> AgentResult:
        done = await self._pool.run(
            prompt,
            agent=agent,
            label=label,
            work_dir=work_dir,
            max_turns=max_turns,
            max_credits=max_credits,
            timeout_secs=900,
        )
        return AgentResult(
            reply=getattr(done, "reply", "") or "",
            credits=float(getattr(done, "credits", 0.0) or 0.0),
            turns=int(getattr(done, "turns", 0) or 0),
            stopped=str(getattr(done, "stopped", "") or ""),
        )
