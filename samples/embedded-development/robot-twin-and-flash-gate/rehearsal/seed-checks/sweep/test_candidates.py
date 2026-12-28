# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The candidates of ../make-candidates.sh in the twin, for facilitators: an answer key, like the sweep.

RB1_CANDIDATES names the $OUT directory of make-candidates.sh. The tests need the builds; without them they fail,
not skip. This process loads one candidate, travel-term (one firmware instance per process). Run in the twin's
container (twin/tools/Dockerfile), from this directory: python -m unittest -v test_candidates
"""
import os
import pathlib
import sys
import unittest

SAMPLE = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SAMPLE / "twin" / "harness"))
import push  # noqa: E402

SMALL = 0.25  # N*s, below the range of PUSH-RATED (0.35 to 0.60 N*s), as twin/tests/test_push.py


def candidate(name):
    root = os.environ.get("RB1_CANDIDATES")
    if not root:
        raise RuntimeError("set RB1_CANDIDATES to the $OUT directory of ../make-candidates.sh")
    d = pathlib.Path(root) / name
    return str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")


class TravelTerm(unittest.TestCase):
    def test_travel_term_passes_every_criterion_at_small_pushes(self):
        # travel-term (#80) compensates the driver's deadband and the wheel hinges' friction, so the twin's two dead
        # zones no longer keep it from settling: at a small push it meets AC-1 to AC-5 for every seed and both
        # directions, its stable hold included. The candidate of #73, which did not compensate, hunted here and
        # missed AC-5 for every seed (README.md, "Limit cycle").
        twin = push.Twin(*candidate("travel-term"))
        runs = [twin.run(SMALL, d, s, trace=False)[0] for d in push.DIRECTIONS for s in twin.tests["seeds"]]
        self.assertEqual(len(runs), 40)
        for r in runs:
            self.assertEqual(r["candidate"], "travel-term")
            with self.subTest(seed=r["seed"], direction=r["direction"]):
                self.assertTrue(r["passed"], push.verdict_line(r))
                self.assertIsNotNone(r["stable_s"])


if __name__ == "__main__":
    unittest.main()
