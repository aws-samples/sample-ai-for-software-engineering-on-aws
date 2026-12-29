# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Seeded difficulty 1 in the twin (DESIGN.md, tests 6 and 7), an answer key like the rest of rehearsal/: the
rewrite's design written in C, travel-term-uncompensated of ../make-candidates.sh, fails the push tests in the twin,
and passes them once the twin's two dead zones are taken out in this process (a diagnostic, never a twin result).

RB1_CANDIDATES names the $OUT directory of make-candidates.sh; without it the tests fail, not skip. One candidate per
process (twin/harness/fil.py). Run in the twin's container (twin/tools/Dockerfile), from this directory:
python -m unittest -v test_twin
"""
import os
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import twin_diag  # noqa: E402

RATED = 0.45  # N*s, provisional, as test_simple_sim.py
NAME = "travel-term-uncompensated"


def candidate():
    root = os.environ.get("RB1_CANDIDATES")
    if not root:
        raise RuntimeError("set RB1_CANDIDATES to the $OUT directory of ../make-candidates.sh")
    d = pathlib.Path(root) / NAME
    return str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")


class TheRewritesDesignInTheTwin(unittest.TestCase):
    def test_it_fails_every_push_test_and_falls_at_the_full_push_from_the_front(self):
        twin = twin_diag.make_twin(*candidate())
        self.assertRegex(twin.version, r"^rb1-twin-[0-9a-f]{12}$")
        results, s = twin_diag.run_tests(twin, RATED)
        self.assertEqual(s["candidate"], NAME)
        self.assertEqual((s["passed"], s["of"]), (0, 120), s)
        self.assertTrue(all(r["started"] and not r["acs"]["AC-5"] for r in results), s)
        self.assertEqual(s["fails_by_point"]["PT-05"].get("AC-1"), 20, s)
        self.assertEqual(s["falls"], 20, s)

    def test_without_the_two_dead_zones_it_passes_every_push_test(self):
        twin = twin_diag.make_twin(*candidate(), remove=("no-deadband", "no-friction"))
        self.assertTrue(twin.version.endswith("+removed-no-deadband-no-friction"), twin.version)
        _, s = twin_diag.run_tests(twin, RATED)
        self.assertEqual((s["passed"], s["of"]), (120, 120), s)

    def test_either_dead_zone_alone_still_keeps_it_from_settling(self):
        for remove in (("no-deadband",), ("no-friction",)):
            with self.subTest(remove=remove):
                _, s = twin_diag.run_tests(twin_diag.make_twin(*candidate(), remove=remove), RATED)
                self.assertEqual(s["passed"], 0, s)
                self.assertTrue(all(by["AC-5"] == 20 for by in s["fails_by_point"].values()), s)


if __name__ == "__main__":
    unittest.main()
