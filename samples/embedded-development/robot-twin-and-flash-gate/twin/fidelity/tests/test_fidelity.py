# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of twin/fidelity: the dataset's freeze, the push estimate's refusals, T1 to T3 with the guard band, and the
replay under the recording's conditions. Run in the image of ../Dockerfile with RB1_CANDIDATES (see ../README.md)."""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import fidelity as fd  # noqa: E402

LIM = {"fidelity_peak_tilt_rel": 0.10, "fidelity_recovery_s": 0.25,
       "fidelity_dataset_manifest_sha256": fd.sha256(fd.DATASET / "manifest.json")}
FACTS = fd.load_facts()


def episodes():
    eps, side, _ = fd.read_dataset(fd.DATASET, LIM["fidelity_dataset_manifest_sha256"])
    return eps, side["calibration"]["balance_angle_deg"]


class Dataset(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="rb1-fidelity-test-"))
        self.copy = self.tmp / "recorded-pushes"
        shutil.copytree(fd.DATASET, self.copy)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_frozen_dataset_is_read(self):
        eps, beta = episodes()
        self.assertEqual(len(eps), 12)
        self.assertEqual(beta, 1.7)
        self.assertTrue(all(len(e["t"]) > 900 for e in eps))

    def test_another_manifest_a_changed_or_an_extra_file_is_refused(self):
        with self.assertRaises(fd.Refused):
            fd.read_dataset(self.copy, "0" * 64)
        (self.copy / "extra.txt").write_text("x\n")
        with self.assertRaises(fd.Refused):
            fd.read_dataset(self.copy, LIM["fidelity_dataset_manifest_sha256"])
        (self.copy / "extra.txt").unlink()
        info = self.copy / "meta" / "info.json"
        info.write_text(info.read_text().replace('"fps": 200', '"fps": 100'))
        with self.assertRaises(fd.Refused):
            fd.read_dataset(self.copy, LIM["fidelity_dataset_manifest_sha256"])


class Estimate(unittest.TestCase):
    def test_a_trace_without_its_push_or_pushed_too_early_gives_no_estimate(self):
        eps, beta = episodes()
        ep = eps[0]
        cut = {k: (v[:150] if isinstance(v, np.ndarray) else v) for k, v in ep.items()}  # the first 0.75 s
        with self.assertRaises(fd.NoEstimate):
            fd.estimate_push(cut, beta, FACTS)
        est = fd.estimate_push(ep, beta, FACTS)
        early = dict(ep, t=ep["t"] + (0.4 - est["start_s"]))  # the push now starts 0.4 s after the release
        with self.assertRaises(fd.NoEstimate):
            fd.estimate_push(early, beta, FACTS)

    def test_the_estimate_uses_only_the_start_of_the_trace(self):
        eps, beta = episodes()
        ep = eps[1]
        est = fd.estimate_push(ep, beta, FACTS)
        n = int(np.searchsorted(ep["t"], est["start_s"] + 0.2))
        short = {k: (v[:n] if isinstance(v, np.ndarray) else v) for k, v in ep.items()}
        self.assertEqual(fd.estimate_push(short, beta, FACTS), est)


def run(peak, stable, acs=None):
    return {"started": True, "peak_tilt_dev_deg": peak, "stable_s": stable,
            "acs": dict({a: True for a in fd.ACS}, **(acs or {}))}


class Compare(unittest.TestCase):
    verdict = {a: True for a in fd.ACS}

    def test_t1_and_t2_at_their_thresholds(self):
        rec = {"peak_tilt_dev_deg": 10.0, "stable_s": 1.5}
        self.assertTrue(fd.compare(rec, self.verdict, [run(10.99, 1.74)], LIM, FACTS)["passed"])
        self.assertFalse(fd.compare(rec, self.verdict, [run(11.05, 1.5)], LIM, FACTS)["passed"])
        self.assertFalse(fd.compare(rec, self.verdict, [run(10.0, 1.76)], LIM, FACTS)["passed"])
        self.assertFalse(fd.compare(rec, self.verdict, [run(10.0, None)], LIM, FACTS)["passed"])
        both = fd.compare({"peak_tilt_dev_deg": 10.0, "stable_s": None}, self.verdict, [run(10.0, None)], LIM, FACTS)
        self.assertTrue(both["passed"])

    def test_a_verdict_differs_only_in_the_guard_band(self):
        late = dict(self.verdict, **{"AC-5": False})
        near = {"peak_tilt_dev_deg": 10.0, "stable_s": 2.1}  # within 0.25 s of 2.0 s
        cmp = fd.compare(near, late, [run(10.0, 1.95), run(10.0, 2.1, {"AC-5": False})], LIM, FACTS)
        self.assertTrue(cmp["passed"], cmp)
        self.assertEqual(len(cmp["guard_band"]), 1)
        self.assertEqual(cmp["verdicts_checked"], 4)
        far = {"peak_tilt_dev_deg": 10.0, "stable_s": 1.5}
        cmp = fd.compare(far, self.verdict, [run(10.0, 1.5, {"AC-2": False})], LIM, FACTS)
        self.assertFalse(cmp["passed"])
        self.assertIn("T3 AC-2", cmp["problems"][0])


class Replay(unittest.TestCase):
    def test_the_replay_has_the_recordings_conditions_and_leaves_the_twin_as_it_was(self):
        root = os.environ.get("RB1_CANDIDATES")
        self.assertTrue(root, "RB1_CANDIDATES is not set")
        b = pathlib.Path(root) / "baseline"
        tw = fd.twin(str(b / "build-host" / "librb1_fil.so"), str(b / "candidate.json"))
        _, push = fd._twin_modules()
        original = push.draw
        runs = fd.replay(tw, {"impulse_n_s": -0.3, "direction": "front"}, 0.25, 7.0, [1, 2])
        self.assertIs(push.draw, original)
        self.assertEqual([(r["initial_tilt_deg"], r["battery_v"]) for r in runs], [(0.25, 7.0)] * 2)
        self.assertNotEqual(runs[0]["gyro_bias_dps"], runs[1]["gyro_bias_dps"])
        plain = tw.run(0.3, "front", 1, trace=False)[0]
        self.assertNotEqual((plain["initial_tilt_deg"], plain["battery_v"]), (0.25, 7.0))
        self.assertEqual(plain["gyro_bias_dps"], runs[0]["gyro_bias_dps"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
