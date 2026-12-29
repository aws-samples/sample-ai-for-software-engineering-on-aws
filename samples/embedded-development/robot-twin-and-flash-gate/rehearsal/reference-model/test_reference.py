# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the reference model, the frozen recorded pushes and the drive tests. Run in the image of this folder's
Dockerfile, with the candidates of ../seed-checks/make-candidates.sh in RB1_CANDIDATES (see README.md); without them
the tests that need the firmware fail rather than skip."""
import json
import math
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

import numpy as np
import pyarrow.parquet as pq

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate  # noqa: E402
import reference as ref  # noqa: E402

SAMPLE = HERE.parents[1]
DATASET = SAMPLE / "twin" / "data" / "recorded-pushes"
KEY = HERE / "answer-key.json"


def baseline():
    root = os.environ.get("RB1_CANDIDATES")
    if not root:
        raise AssertionError("RB1_CANDIDATES is not set (the candidates of make-candidates.sh)")
    return pathlib.Path(root) / "baseline"


class Model(unittest.TestCase):
    def setUp(self):
        self.facts = ref.load_facts()

    def test_the_model_has_the_fact_values(self):
        ref.Robot(self.facts)  # raises if a mass property differs from its fact entry

    def test_time_constant_without_static_friction_is_the_notes(self):
        """[RB1-NOTES p.2 §1.3]: about 66 ms with the axle free, motors off; within 5 %."""
        r = ref.Robot(self.facts)
        r.m.dof_frictionloss[6:8] = 0.0
        r.place(r.beta + 0.2)
        imu = ref.Imu(self.facts, np.random.default_rng(0), [0, 0, 0])
        t = 0.0
        while r.tilt_deg() - r.beta < 2.0:
            r.cycle(t, (0, 0), False, 7.4, imu)
            t += 0.005
        tau = t / math.acosh((r.tilt_deg() - r.beta) / 0.2)
        self.assertAlmostEqual(tau, 0.066, delta=0.066 * 0.05)

    def test_the_effects_the_twin_leaves_out(self):
        r = ref.Robot(self.facts)
        self.assertEqual(list(r.m.dof_frictionloss[6:8]), [0.010, 0.010])
        self.assertEqual(ref.deadband(round(0.039 * 32768), self.facts), 0.0)
        self.assertAlmostEqual(ref.deadband(32768, self.facts), 0.96)
        self.assertAlmostEqual(ref.deadband(-16384, self.facts), -0.46)
        imu = ref.Imu(self.facts, np.random.default_rng(0), [0, 0, 0])
        for t in range(0, 10):
            imu.sample(t, (0.0, 0.0, 9.81 * (1 + t)), (0.0, 0.0, 0.0))
        self.assertEqual(imu.read(9), imu.samples[7])  # the sample taken 2 ms before the read
        self.assertAlmostEqual(imu.read(9)[0][2] / 4096, 8.0, delta=0.02)

    def test_the_imu_latency_is_the_fact(self):
        # IMU-LATENCY [RB1-NOTES p.3 §2.3]: the model refuses to start with another latency than the fact entry's.
        self.assertEqual(ref.IMU_LATENCY_S, self.facts["IMU-LATENCY"]["ms"] / 1000)
        other = dict(self.facts, **{"IMU-LATENCY": {"ms": 3}})
        with self.assertRaises(ValueError):
            ref.Robot(other)


class Firmware(unittest.TestCase):
    def test_a_library_that_is_not_its_build_is_refused(self):
        src = baseline()
        with tempfile.TemporaryDirectory() as tmp:
            dst = pathlib.Path(tmp) / "baseline"
            (dst / "build-host").mkdir(parents=True)
            shutil.copy(src / "build-host" / "librb1_fil.so", dst / "build-host")
            rec = json.loads((src / "candidate.json").read_text())
            rec["sha256"]["build-host/librb1_fil.so"] = "0" * 64
            (dst / "candidate.json").write_text(json.dumps(rec))
            with self.assertRaises(ref.Refused):
                ref.Firmware(dst)


class Dataset(unittest.TestCase):
    def test_the_frozen_dataset_is_what_the_generator_gives(self):
        """Regenerates the dataset and the answer key; both must equal the frozen ones byte for byte, but for the
        key's generator version, which moved when the drives were added (the frozen key names the version that
        generated it)."""
        with tempfile.TemporaryDirectory() as tmp:
            out, key = pathlib.Path(tmp) / "recorded-pushes", pathlib.Path(tmp) / "key.json"
            self.assertEqual(generate.main(["--firmware", str(baseline()), "--out", str(out), "--key", str(key)]), 0)
            self.assertEqual((out / "manifest.json").read_bytes(), (DATASET / "manifest.json").read_bytes())
            got, frozen = json.loads(key.read_text()), json.loads(KEY.read_text())
            self.assertEqual(got.pop("generator"), ref.version())
            self.assertEqual(frozen.pop("generator"), "rb1-ref-76b77fea371b")
            self.assertEqual(got, frozen)

    def test_the_manifest_covers_every_file(self):
        manifest = json.loads((DATASET / "manifest.json").read_text())["files"]
        files = sorted(p.relative_to(DATASET).as_posix() for p in DATASET.rglob("*") if p.is_file())
        self.assertEqual(sorted(list(manifest) + ["manifest.json"]), sorted(files))
        for name, digest in manifest.items():
            self.assertEqual(ref.sha256(DATASET / name), digest, name)

    def test_the_push_is_not_recorded(self):
        info = json.loads((DATASET / "meta" / "info.json").read_text())
        self.assertEqual(info["codebase_version"], "v3.0")
        self.assertIsNone(info["video_path"])
        names = json.dumps(info["features"]).lower()
        columns = pq.read_schema(DATASET / "meta" / "episodes" / "chunk-000" / "file-000.parquet").names
        for word in ("force", "impulse", "duration", "push", "direction"):
            self.assertNotIn(word, names)
            self.assertFalse([c for c in columns if word in c.lower()], word)

    def test_the_pushes_are_those_of_the_plan(self):
        """[VP §6]: 12 pushes, six levels 0.35 to 0.60 N*s, each from the front and the back."""
        key = json.loads(KEY.read_text())
        levels = sorted((p["level_n_s"], p["direction"]) for p in key["pushes"])
        self.assertEqual(levels, sorted((lv, d) for lv in generate.LEVELS for d in ("front", "back")))
        for p in key["pushes"]:
            self.assertLessEqual(abs(abs(p["impulse_n_s"]) - p["level_n_s"]), 0.010)
            self.assertAlmostEqual(p["truth"]["impulse_applied_n_s"], p["impulse_n_s"], places=9)
            self.assertEqual(p["impulse_n_s"] < 0, p["direction"] == "front")


class Drive(unittest.TestCase):
    """The drive tests in the reference model (run_drive), on draws of the tests' own, never the recorded drives'."""

    def setUp(self):
        self.facts = ref.load_facts()

    def drive(self, target, kind, seed):
        rng = np.random.default_rng(seed)
        return ref.run_drive(ref.Firmware(baseline()), self.facts,
                             {"target_m_s": target, "kind": kind, "command_s": 1.0}, rng,
                             np.random.default_rng(seed + 1),
                             float(rng.uniform(6.6, 8.4)), float(rng.uniform(-0.5, 0.5)), -32.5, [0.1, -0.2, 0.05], 5.0)

    def assert_balanced(self, fr, beta, what):
        st = self.facts["STABLE-DEF"]
        tilt, _, vl, vr = fr["true"]
        self.assertEqual(fr["mode"], ref.MODE_BALANCING, what)
        self.assertLess(abs(tilt - beta), st["deg"], what)
        self.assertLess(max(abs(vl), abs(vr)), st["m_s"], what)

    def test_it_balances_before_the_drive_and_after_the_stop(self):
        beta = ref.Robot(self.facts).beta
        dt = self.facts["LOOP-PERIOD"]["ms"] / 1000
        for target, kind, seed in ((0.70, "step", 11), (-0.70, "ramp", 12), (0.30, "ramp", 13)):
            frames, _, truth = self.drive(target, kind, seed)
            self.assertFalse(truth["fell"])
            self.assertEqual(len(frames), round(12.0 / dt) + 1)  # 1 s, 6 s held, 5 s observed, and the release
            self.assert_balanced(frames[round(1.0 / dt)], beta, "at the drive command")
            self.assert_balanced(frames[-1], beta, "at the end")
            # It drove: the axle went the commanded way, and the guard saw the target.
            x_stop = frames[round(truth["stop_command_s"] / dt)]["true"][1]
            self.assertGreater(x_stop * target / abs(target), 6 * abs(target) / 2)
            self.assertIsNotNone(truth["stable_after_stop_s"])

    def test_the_main_computer_frames_are_the_links(self):
        """The reference model's own frame writer against the twin's (twin/fidelity/drive.py), byte for byte."""
        sys.path.insert(0, str(SAMPLE / "twin" / "fidelity"))
        import drive as twin_drive
        for kind, payload in ((ref.LINK_STOP, ()), (ref.LINK_MOTION, (1,))):
            self.assertEqual(ref.link_frame(kind, payload), twin_drive.frame(kind, payload))
        for v in (0.7, -0.7, 0.01, -0.3):
            self.assertEqual(ref.link_frame(ref.LINK_DRIVE, ref.drive_payload(v)), twin_drive.drive_frame(v))

    def test_the_same_draws_give_the_same_frames(self):
        a, b = self.drive(-0.5, "step", 21), self.drive(-0.5, "step", 21)
        self.assertEqual(json.dumps(a, default=float), json.dumps(b, default=float))


class Estimate(unittest.TestCase):
    def test_the_estimate_from_the_trace_is_within_5_percent_of_the_push(self):
        """[VP §4]: twin/fidelity's estimate against the answer key, which the fidelity check never reads."""
        sys.path.insert(0, str(SAMPLE / "twin" / "fidelity"))
        import fidelity as fd
        facts = fd.load_facts()
        episodes, side, _ = fd.read_dataset(DATASET, ref.sha256(DATASET / "manifest.json"))
        key = {p["episode_index"]: p for p in json.loads(KEY.read_text())["pushes"]}
        for ep in episodes:
            est = fd.estimate_push(ep, side["calibration"]["balance_angle_deg"], facts)
            true = key[ep["index"]]
            self.assertEqual(est["direction"], true["direction"])
            self.assertLessEqual(abs(est["impulse_n_s"] / true["impulse_n_s"] - 1), 0.05, ep["index"])
            self.assertLessEqual(abs(est["start_s"] - true["applied"]["start_s"]), 0.005, ep["index"])
            self.assertLessEqual(abs(est["duration_s"] - true["applied"]["duration_s"]), 0.005, ep["index"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
