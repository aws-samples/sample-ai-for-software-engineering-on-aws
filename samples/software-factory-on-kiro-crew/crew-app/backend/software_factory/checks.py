"""Checks the engine runs itself: the example repository's tests, in a fresh checkout.

The code under test was written by a model, so it runs inside Kiro Crew's process sandbox
(``run_sandboxed_async`` from the backend SDK), with a timeout and an output cap. When that SDK is not
available the check fails closed: nothing runs, and the result says why.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_SECS = 120
MAX_OUTPUT_BYTES = 200_000


@dataclass
class CheckResult:
    passed: bool
    output: str


class SandboxedTests:
    """Runs ``python -m unittest discover`` for the checkout in the gateway's sandbox."""

    async def run(self, check_dir: Path) -> CheckResult:
        try:
            from kiro_crew.apps.backend_sdk import run_sandboxed_async
        except ImportError:
            return CheckResult(False, "Kiro Crew's sandbox is not available, so the tests were not run.")
        argv = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]
        try:
            proc = await run_sandboxed_async(
                argv,
                cwd=str(check_dir),
                timeout=TIMEOUT_SECS,
                max_output_bytes=MAX_OUTPUT_BYTES,
                strip_python_env=True,
                hide_data_home_secrets=True,
            )
        except subprocess.TimeoutExpired:
            return CheckResult(False, f"The tests did not finish within {TIMEOUT_SECS} seconds.")
        except Exception as exc:  # the sandbox refused or the output cap was hit
            return CheckResult(False, f"The tests could not run: {type(exc).__name__}: {str(exc)[:300]}")
        out = (proc.stdout or b"").decode("utf-8", "replace") + (proc.stderr or b"").decode("utf-8", "replace")
        return CheckResult(proc.returncode == 0, out[-20_000:])
