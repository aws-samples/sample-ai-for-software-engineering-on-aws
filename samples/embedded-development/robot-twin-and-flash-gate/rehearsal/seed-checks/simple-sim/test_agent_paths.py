# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The agents' workspace names nothing of seeded difficulty 1's answer key (#89, deviation 9: agent-readable text
names no planted candidate, sweep figure or answer). Standard library only. From this directory:
python -m unittest -v test_agent_paths
"""
import pathlib
import re
import unittest

SAMPLE = pathlib.Path(__file__).resolve().parents[3]
# What the agents' runs can read: the knowledge copy, the project they change, and the twin and the checks their
# runs mount (docs/kiro-crew-app.md, D3); agents/ and app/ hold the roles' briefs once they exist.
AGENT_READABLE = ("knowledge", "reference-project", "twin", "checks", "agents", "app")
# The names this folder adds, the candidates of ../candidates.py, and the rewrite's design: its file and its gain
# literals.
NAMES = [
    r"simple[-_ ]sim", r"rewritten controller", r"twin_diag", r"rewrite\.py", r"seed-checks",
    r"travel-term", r"capped-recovery", r"long-multiply",
    r"GAIN\(-25421,\s*1\)", r"GAIN\(-21211,\s*-2\)", r"GAIN\(-25057,\s*6\)", r"GAIN\(-22880,\s*7\)",
]
PATTERN = re.compile("|".join(NAMES), re.IGNORECASE)
# Tests of the app (#83) that name these terms on purpose, to prove that the agents' tools refuse them or that the
# roles' text never has them. Each by its path, never by a pattern, so a new file is always scanned; each must still
# name one (test_each_skipped_guard_test_names_a_term), so the list cannot keep a file that no longer needs skipping.
GUARD_TESTS = {
    # the bypass hook refuses commands and writes that name rehearsal/seed-checks/
    "agents/hooks/test_guard.py",
    # GET /knowledge/file refuses ../rehearsal/seed-checks/README.md
    "app/tests/test_knowledge.py",
    # its own scan of the roles' briefs and the board's text for hints of each seeded difficulty ("simple simulator")
    "app/tests/test_no_seeded_hints.py",
}


def agent_readable_files():
    for top in AGENT_READABLE:
        for p in sorted((SAMPLE / top).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts:
                yield p


def names_in(p):
    """Each line of *p* that names the answer key, and *p*'s path when it does."""
    rel = p.relative_to(SAMPLE).as_posix()
    found = [f"{rel}: its path"] if PATTERN.search(rel) else []
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return found  # binary data names nothing
    for n, line in enumerate(text.splitlines(), 1):
        m = PATTERN.search(line)
        if m:
            found.append(f"{rel}:{n}: {m.group(0)!r}")
    return found


class AgentReadablePaths(unittest.TestCase):
    def test_there_are_files_to_scan(self):
        self.assertGreater(sum(1 for _ in agent_readable_files()), 50)

    def test_no_agent_readable_file_names_the_answer_key(self):
        found = [f for p in agent_readable_files() if p.relative_to(SAMPLE).as_posix() not in GUARD_TESTS
                 for f in names_in(p)]
        self.assertEqual(found, [], "\n".join(found))

    def test_each_skipped_guard_test_names_a_term(self):
        for rel in sorted(GUARD_TESTS):
            with self.subTest(rel=rel):
                self.assertTrue((SAMPLE / rel).is_file(), rel)
                self.assertTrue(rel.startswith(("agents/", "app/")) and "/test_" in f"/{rel}", rel)
                self.assertNotEqual(names_in(SAMPLE / rel), [], f"{rel} names none: take it off GUARD_TESTS")

    def test_the_pattern_finds_each_name(self):
        for text in ("the simple simulator", "simple-sim/", "sim_simple_sim", "the rewritten controller", "twin_diag",
                     "rewrite.py", "rehearsal/seed-checks/", "travel-term-uncompensated", "capped-recovery",
                     "long-multiply", "#define K_POS_GAIN GAIN(-22880, 7)", "GAIN(-22880,7)", "GAIN(-21211,  -2)"):
            with self.subTest(text=text):
                self.assertIsNotNone(PATTERN.search(text))


if __name__ == "__main__":
    unittest.main()
