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
# The names this folder adds, and the rewrite's design: its candidate and its gain literals.
NAMES = [
    r"simple[-_ ]sim", r"rewritten controller", r"twin_diag", r"seed-checks", r"travel-term",
    r"GAIN\(-25421, 1\)", r"GAIN\(-21211, -2\)", r"GAIN\(-25057, 6\)", r"GAIN\(-22880, 7\)",
]
PATTERN = re.compile("|".join(NAMES), re.IGNORECASE)


def agent_readable_files():
    for top in AGENT_READABLE:
        for p in sorted((SAMPLE / top).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts:
                yield p


class AgentReadablePaths(unittest.TestCase):
    def test_there_are_files_to_scan(self):
        self.assertGreater(sum(1 for _ in agent_readable_files()), 50)

    def test_no_agent_readable_file_names_the_answer_key(self):
        found = []
        for p in agent_readable_files():
            rel = p.relative_to(SAMPLE).as_posix()
            if PATTERN.search(rel):
                found.append(f"{rel}: its path")
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue  # binary data names nothing
            for n, line in enumerate(text.splitlines(), 1):
                m = PATTERN.search(line)
                if m:
                    found.append(f"{rel}:{n}: {m.group(0)!r}")
        self.assertEqual(found, [], "\n".join(found))

    def test_the_pattern_finds_each_name(self):
        for text in ("the simple simulator", "simple-sim/", "sim_simple_sim", "the rewritten controller", "twin_diag",
                     "rehearsal/seed-checks/", "travel-term-uncompensated", "#define K_POS_GAIN GAIN(-22880, 7)"):
            with self.subTest(text=text):
                self.assertIsNotNone(PATTERN.search(text))


if __name__ == "__main__":
    unittest.main()
