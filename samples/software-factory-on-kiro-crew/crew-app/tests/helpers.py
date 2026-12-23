"""Test doubles: an agent runner that edits files the way the real agents would, and a local test runner."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

APP_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_ROOT / "backend"))

from software_factory.checks import CheckResult  # noqa: E402
from software_factory.runner import AgentResult  # noqa: E402

SHIPPING_FIX = (
    "    if subtotal_cents(items) >= FREE_SHIPPING_THRESHOLD_CENTS:",
    "    if qualifying_cents(items) >= FREE_SHIPPING_THRESHOLD_CENTS:",
)
LOYALTY_FIX = (
    "    if total >= LOYALTY_BONUS_THRESHOLD_CENTS:",
    "    if qualifying_cents(items) >= LOYALTY_BONUS_THRESHOLD_CENTS:",
)
HELPER = '''

def qualifying_cents(items: list[Item]) -> int:
    """The amount that counts toward a threshold: gift cards never count."""
    return sum(i.price_cents * i.quantity for i in items if i.kind != "gift_card")
'''


def verdict(result: str = "pass", cited: list[str] | None = None, feedback: str = "") -> str:
    return "Checked.\n```json\n" + json.dumps({
        "judge": "x", "stage": "x", "result": result,
        "criteria": [{"id": "AC1", "met": result == "pass", "evidence": "tests"}],
        "feedback": feedback, "knowledge_cited": cited or [],
    }) + "\n```"


@dataclass
class FakeRunner:
    """Plays the three agents. ``judge_results`` is consumed in order; when empty, judges pass."""

    judge_results: list[str] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    fix: bool = True

    async def run(self, *, agent, label, prompt, work_dir, max_turns, max_credits):
        work = Path(work_dir)
        self.calls.append({"agent": agent, "label": label, "work": work, "prompt": prompt})
        if agent == "sf-builder":
            task = (work / "task.md").read_text()
            text = (work / "repo" / "storefront" / "pricing.py").read_text()
            if self.fix:
                if "def qualifying_cents" not in text:
                    text = text.replace("\n\ndef subtotal_cents", HELPER + "\n\ndef subtotal_cents", 1)
                old, new = SHIPPING_FIX if "STO-T101" in task else LOYALTY_FIX
                text = text.replace(old, new)
            else:
                text += "\n# touched\n"
            assert "=== FILE: repo/storefront/pricing.py ===" in prompt
            return AgentResult(f"<<<FILE storefront/pricing.py\n{text}>>>END\nChanged storefront/pricing.py.", credits=1.5, turns=6)
        if agent == "sf-retro":
            notes = prompt
            if "gift-card" in notes and "never count" in notes:
                return AgentResult(
                    "<<<PROPOSAL\n---\ntitle: Gift cards never count toward a threshold\napplies_to: [anycompany-storefront]\n"
                    "source_correction: \"gift-card items and gift-card balance never count toward any order threshold\"\n---\n\n"
                    "Gift-card items and gift-card balance never count toward any order threshold: free shipping, the loyalty "
                    "bonus or a promotion. For example, 40.00 of products and a 25.00 gift card is 40.00 toward the 50.00 "
                    "free shipping threshold.\n>>>END\nPROPOSED: Gift cards never count toward a threshold", credits=0.5, turns=3)
            return AgentResult("NO_ENTRY: no correction", credits=0.3, turns=2)
        # judge
        if self.judge_results:
            return AgentResult(self.judge_results.pop(0), credits=0.4, turns=3)
        known = sorted(p.stem for p in (work / "knowledge").glob("*.md"))
        return AgentResult(verdict("pass", cited=known[-1:]), credits=0.4, turns=3)


class LocalTests:
    """Runs the example's unittest suite directly (the real app runs it in Kiro Crew's sandbox)."""

    async def run(self, check_dir: Path) -> CheckResult:
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
            cwd=check_dir, capture_output=True, text=True, timeout=60,
        )
        return CheckResult(proc.returncode == 0, proc.stdout + proc.stderr)


def ctx(data_dir: Path) -> SimpleNamespace:
    return SimpleNamespace(name="software-factory", data_dir=data_dir)
