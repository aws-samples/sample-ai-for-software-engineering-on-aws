# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""NOT THE TWIN. Tests of the simple simulator for seeded difficulty 1 and of the rewrite in it (DESIGN.md, tests 1 to
4). Python only, with NumPy and PyYAML (the twin's image has both; no MuJoCo, no build). From this directory:
python -m unittest -v test_simple_sim
"""
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import candidates  # noqa: E402
import rewrite  # noqa: E402
import sim  # noqa: E402

RATED = 0.45  # N*s, provisional (../README.md, "For the twin's sweep"); PUSH-RATED is not frozen


def fails(summary):
    """{AC: number of runs that miss it}."""
    out = {}
    for by_ac in summary["fails_by_point"].values():
        for ac, n in by_ac.items():
            out[ac] = out.get(ac, 0) + n
    return out


class TheRewriteInTheSimpleSimulator(unittest.TestCase):
    def test_the_rewrite_passes_every_push_test(self):
        _, s = sim.run_tests("rewrite", RATED)
        self.assertEqual((s["passed"], s["of"]), (120, 120), s)

    def test_the_release_misses_the_travel_limit_in_every_push_test(self):
        # The simulator is not permissive across the board: the release travels too far, as in the twin.
        _, s = sim.run_tests("release", RATED)
        self.assertEqual(s["passed"], 0, s)
        self.assertEqual(fails(s).get("AC-2"), 120, s)
        self.assertEqual(s["falls"], 0, s)

    def test_its_output_never_reads_as_the_twins(self):
        _, s = sim.run_tests("rewrite", RATED, seeds=[1])
        self.assertEqual(s["simulator"], "simple-sim (not the twin)")
        self.assertFalse(any(str(v).startswith("rb1-twin-") for v in s.values()), s)


class AddedBack(unittest.TestCase):
    """DESIGN.md's add-back table: each simplification put back alone keeps the rewrite passing; the dead zones and the
    estimator together make it miss AC-5 in every run."""

    PASS = [("deadband",), ("friction",), ("sensors",), ("latency",), ("fixed",), ("deadband", "friction"),
            ("deadband", "friction", "latency"), ("deadband", "friction", "fixed"),
            ("deadband", "friction", "sensors", "s-truetilt")]
    MISS_AC5 = [("deadband", "sensors"), ("friction", "sensors"), ("deadband", "friction", "sensors"),
                ("deadband", "friction", "sensors", "s-nonoise"), ("deadband", "friction", "sensors", "s-idealenc")]

    def test_each_alone_and_without_the_estimator_it_still_passes(self):
        for add in self.PASS:
            with self.subTest(add=add):
                _, s = sim.run_tests("rewrite", RATED, add)
                self.assertEqual((s["passed"], s["of"]), (120, 120), s)

    def test_a_dead_zone_and_the_estimator_together_miss_ac5_in_every_run(self):
        for add in self.MISS_AC5:
            with self.subTest(add=add):
                _, s = sim.run_tests("rewrite", RATED, add)
                self.assertEqual(s["passed"], 0, s)
                self.assertEqual(fails(s).get("AC-5"), 120, s)
                self.assertEqual(s["falls"], 0, s)

    def test_an_unknown_add_back_is_refused(self):
        with self.assertRaises(ValueError):
            sim.run_tests("rewrite", RATED, ["dead-band"])


class TheRewritesDesignInC(unittest.TestCase):
    def test_the_rewrites_gains_are_the_candidates_literals(self):
        # The C version of the rewrite is travel-term-uncompensated (../candidates.py): the same literals, so the two
        # cannot drift apart silently.
        self.assertEqual(rewrite.LITERALS["rewrite"], candidates.TRAVEL_GAINS)
        self.assertEqual(rewrite.LITERALS["release"], candidates.BASELINE_GAINS)
        self.assertAlmostEqual(rewrite.X_CMD_LIMIT, candidates.X_CMD_LIMIT_M)

    def test_the_candidate_has_the_position_term_and_no_compensation(self):
        edits = candidates.CANDIDATES["travel-term-uncompensated"]
        new = "".join(e[2] for e in edits)
        for text in candidates.gain_lines():  # the gain, position-gain and x_cmd-limit lines of limits.h
            self.assertIn(text, new)
        self.assertIn("fx_mul_gain(c->x_cmd, K_POS_GAIN)", new)
        for e in candidates.COMPENSATION:
            self.assertNotIn(e, edits)
        self.assertNotIn("friction_ff", new)
        self.assertNotIn("DUTY_DEADBAND_Q15", new)


if __name__ == "__main__":
    unittest.main()
