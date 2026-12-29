# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of twin/fidelity/drive_fidelity.py on made-up recordings and made-up twin results only: the recorded metrics,
D1 to D4 with the guard band, the replay's refusal, and the use of the result (S⁺, L, the proposals, A⁺, Q⁺).
They never read the recorded drives. Run in the image of ../Dockerfile with RB1_CANDIDATES (see ../README.md)."""
import os
import pathlib
import sys
import unittest

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import drive_fidelity as dfd  # noqa: E402
import fidelity as fd  # noqa: E402

FACTS = fd.load_facts()
BETA = 1.7
DT = 0.005
STOP_S = 7.0


def episode(peak=5.0, travel=0.30, stable=1.5, command_s=1.0, fell_at_s=None, index=0):
    """A made-up recording: a release at 0, the stop command at 7.0 s, 5.0 s observed after it. The tilt peaks at
    `peak` from the balance angle at 2.5 s; after the stop the axle moves `travel` and the wheels stop `stable` s
    after the command (never, with None). fell_at_s cuts the recording there."""
    n = round((STOP_S + 5.0) / DT) + 1
    t = np.arange(n) * DT
    k = round(STOP_S / DT)
    tilt = np.full(n, BETA + 0.5)
    tilt[500] = BETA + peak
    x = np.zeros(n)
    x[k + 1:] = travel * np.minimum(1.0, np.arange(1, n - k) / 100)
    v = np.full(n, 0.3)
    if stable is not None:
        v[k + round(stable / DT):] = 0.0
    ep = {"index": index, "t": t, "tilt_deg": tilt, "tilt_rate_dps": np.zeros(n), "axle_x_m": x,
          "wheel_l_m_s": v, "wheel_r_m_s": v.copy(), "battery_v": np.full(n, 7.0),
          "rb1/drive/test": "DT-01", "rb1/drive/target_m_s": 0.3, "rb1/drive/kind": "step",
          "rb1/drive/command_s": command_s, "rb1/drive/stop_s": STOP_S}
    if fell_at_s is not None:
        m = round(fell_at_s / DT)
        ep.update({key: val[:m] for key, val in ep.items() if isinstance(val, np.ndarray)})
    return ep


def run(peak=5.0, travel=0.30, stable=1.5, acs=None, seed=1):
    """A made-up twin result, as drive.run returns it."""
    return {"started": True, "fell": False, "seed": seed, "tilt_peak_deg": peak, "stop_travel_m": travel,
            "stable_after_stop_s": stable, "acs": dict({"AC-8": True, "AC-9": True}, **(acs or {}))}


MET = {"AC-8": True, "AC-9": True}
REC = {"tilt_peak_deg": 5.0, "stop_travel_m": 0.30, "stable_after_stop_s": 1.5}
SPREAD = {"runs": 400, "t_max_m": 0.6068, "tilt_max_deg": 7.93, "stable_max_s": 2.32,
          "by_speed_m": {0.3: 0.2358, 0.4: 0.3281, 0.5: 0.4205, 0.6: 0.5121, 0.7: 0.6068}}


def drive(passed=True, s_err=0.0, a_err=0.0, q_err=0.0, target=0.3, kind="step"):
    """One drive's comparison, as measure() keeps it, for use()."""
    return {"passed": passed, "s_err_m": s_err, "a_err_rel": a_err, "q_err_s": q_err, "target_m_s": target,
            "kind": kind}


class Recorded(unittest.TestCase):
    def test_the_metrics_from_the_trace_and_the_stop_commands_time(self):
        self.assertEqual(dfd.recorded_metrics(episode(), BETA, FACTS),
                         {"tilt_peak_deg": 5.0, "stop_travel_m": 0.3, "stable_after_stop_s": 1.5})

    def test_not_stable_and_a_recording_that_ends_before_the_stop(self):
        self.assertIsNone(dfd.recorded_metrics(episode(stable=None), BETA, FACTS)["stable_after_stop_s"])
        rec = dfd.recorded_metrics(episode(fell_at_s=4.0), BETA, FACTS)
        self.assertEqual((rec["stop_travel_m"], rec["stable_after_stop_s"]), (None, None))


class Compare(unittest.TestCase):
    def test_every_threshold_met(self):
        cmp = dfd.compare(REC, MET, [run(5.4, 0.34, 1.7), run(4.7, 0.27, 1.3)], FACTS)
        self.assertTrue(cmp["passed"], cmp)
        self.assertEqual(cmp["verdicts_checked"], 2)
        self.assertEqual((cmp["s_err_m"], cmp["q_err_s"]), (-0.005, 0.0))

    def test_d1_peak_tilt(self):
        self.assertTrue(dfd.compare(REC, MET, [run(peak=5.49)], FACTS)["passed"])
        cmp = dfd.compare(REC, MET, [run(peak=5.55)], FACTS)
        self.assertFalse(cmp["passed"])
        self.assertTrue(cmp["problems"][0].startswith("D1"), cmp)

    def test_d2_stop_travel(self):
        self.assertTrue(dfd.compare(REC, MET, [run(travel=0.349)], FACTS)["passed"])
        cmp = dfd.compare(REC, MET, [run(travel=0.36)], FACTS)
        self.assertFalse(cmp["passed"])
        self.assertTrue(cmp["problems"][0].startswith("D2"), cmp)
        self.assertEqual(cmp["s_err_m"], -0.06)

    def test_d3_time_to_stable(self):
        self.assertTrue(dfd.compare(REC, MET, [run(stable=1.74)], FACTS)["passed"])
        for twin in ([run(stable=1.76)], [run(stable=None)], [run(), run(stable=None, seed=2)]):
            cmp = dfd.compare(REC, MET, twin, FACTS)
            self.assertFalse(cmp["passed"])
            self.assertTrue(cmp["problems"][0].startswith("D3"), cmp)
        both = dict(REC, stable_after_stop_s=None)
        self.assertTrue(dfd.compare(both, {"AC-8": True, "AC-9": False}, [run(stable=None, acs={"AC-9": False})],
                                    FACTS)["passed"])

    def test_d4_a_verdict_outside_the_guard_band(self):
        for ac in ("AC-8", "AC-9"):
            cmp = dfd.compare(REC, MET, [run(), run(acs={ac: False}, seed=2)], FACTS)
            self.assertFalse(cmp["passed"])
            self.assertEqual(cmp["problems"], [f"D4 {ac}: recorded met, twin not met/met over the replay seeds"])

    def test_a_verdict_in_the_guard_band_is_listed_not_counted(self):
        near_travel = dict(REC, stop_travel_m=0.68)        # within 0.05 m of STOP-TRAVEL's 0.70 m
        cmp = dfd.compare(near_travel, MET, [run(travel=0.69), run(travel=0.71, acs={"AC-9": False}, seed=2)],
                          FACTS)
        self.assertTrue(cmp["passed"], cmp)
        self.assertEqual(len(cmp["guard_band"]), 1)
        self.assertEqual(cmp["verdicts_checked"], 1)
        near_stable = dict(REC, stable_after_stop_s=2.9)   # within 0.25 s of STOP-STABLE's 3.0 s
        cmp = dfd.compare(near_stable, MET, [run(stable=2.95, acs={"AC-9": False})], FACTS)
        self.assertTrue(cmp["passed"], cmp)
        near_tilt = dict(REC, tilt_peak_deg=14.0)          # within 10 % of DRIVE-TILT's 15°
        cmp = dfd.compare(near_tilt, MET, [run(peak=14.5, acs={"AC-8": False})], FACTS)
        self.assertTrue(cmp["passed"], cmp)
        self.assertEqual(cmp["verdicts_checked"], 1)
        outside = dict(REC, stop_travel_m=0.64)
        self.assertFalse(dfd.compare(outside, MET, [run(travel=0.64, acs={"AC-9": False})], FACTS)["passed"])

    # [VP §9.3] "within X" holds at exactly X, whatever the float subtraction gives (1.07 - 0.82 > 0.25 in floats).
    def test_d3_within_at_exactly_the_bound(self):
        cmp = dfd.compare(dict(REC, stable_after_stop_s=1.07), MET, [run(stable=0.82)], FACTS)
        self.assertTrue(cmp["passed"], cmp)                                 # 0.250 s, allowed 0.25 s

    def test_d2_within_at_exactly_the_bound(self):
        cmp = dfd.compare(dict(REC, stop_travel_m=0.40), MET, [run(travel=0.35)], FACTS)
        self.assertTrue(cmp["passed"], cmp)                                 # 0.05 m, allowed 0.05 m

    def test_the_guard_band_includes_its_ends(self):
        cmp = dfd.compare(dict(REC, stop_travel_m=0.75), MET, [run(travel=0.75, acs={"AC-9": False})], FACTS)
        self.assertTrue(cmp["passed"], cmp)                                 # 0.75 m: in the band, 0.65 to 0.75 m
        self.assertEqual((len(cmp["guard_band"]), cmp["verdicts_checked"]), (1, 1))

    def test_a_replay_that_does_not_start_or_falls(self):
        self.assertFalse(dfd.compare(REC, MET, [dict(run(), started=False)], FACTS)["passed"])
        fell = {"started": True, "fell": True, "seed": 1, "acs": {"AC-8": False, "AC-9": False}}
        cmp = dfd.compare(REC, MET, [fell], FACTS)
        self.assertFalse(cmp["passed"])
        self.assertTrue(cmp["problems"][0].startswith("D1"), cmp)


class Replay(unittest.TestCase):
    def test_a_drive_command_not_at_1_s_is_blocked(self):
        dfd.replayable([episode(), episode(index=1)])
        with self.assertRaisesRegex(fd.Refused, "episode 1: the drive command was sent 1.2 s"):
            dfd.replayable([episode(), episode(command_s=1.2, index=1)])

    def test_the_replay_has_the_recordings_conditions_and_leaves_the_twin_as_it_was(self):
        root = os.environ.get("RB1_CANDIDATES")
        self.assertTrue(root, "RB1_CANDIDATES is not set")
        b = pathlib.Path(root) / "baseline"
        tw = fd.twin(str(b / "build-host" / "librb1_fil.so"), str(b / "candidate.json"))
        _, push = fd._twin_modules()
        original = push.draw
        dtests = dfd.drive.load_drive_tests(tw.facts)
        runs = dfd.replay(tw, dtests, -0.3, "step", 0.25, 7.0, [1])
        self.assertIs(push.draw, original)
        self.assertEqual((runs[0]["initial_tilt_deg"], runs[0]["battery_v"], runs[0]["target_m_s"]), (0.25, 7.0, -0.3))
        self.assertTrue(runs[0]["started"])


class Use(unittest.TestCase):
    def test_l_is_rounded_up_and_e_is_0_on_a_pass(self):
        u = dfd.use([drive(s_err=0.02), drive(s_err=-0.03)], SPREAD, FACTS)
        self.assertEqual((u["passed"], u["e_m"], u["s_plus_m"], u["l_m"]), (True, 0.0, 0.02, 0.63))
        self.assertTrue(u["stop_travel_confirmed"])
        self.assertIsNone(u["proposals"])
        exact = dict(SPREAD, t_max_m=0.6)
        self.assertEqual(dfd.use([drive(s_err=0.05)], exact, FACTS)["l_m"], 0.65)
        self.assertEqual(dfd.use([drive(s_err=0.0035)], SPREAD, FACTS)["l_m"], 0.62)   # 0.6103 m, up, not nearest
        self.assertEqual(dfd.use([drive(s_err=-0.01)], SPREAD, FACTS)["s_plus_m"], 0.0)

    def test_e_is_d2s_bound_on_a_fail(self):
        u = dfd.use([drive(s_err=0.02), drive(passed=False)], SPREAD, FACTS)
        self.assertEqual((u["passed"], u["e_m"], u["l_m"]), (False, 0.05, 0.66))
        self.assertFalse(u["stop_travel_confirmed"])
        self.assertIsNone(u["proposals"]["a_stop_travel_m"])   # L within 0.70 m: no new STOP-TRAVEL to propose
        u = dfd.use([drive(s_err=0.07), drive(passed=False)], SPREAD, FACTS)
        self.assertEqual(u["l_m"], 0.68)

    def test_a_pass_with_l_above_the_limit_proposes_a_and_b(self):
        u = dfd.use([drive(s_err=0.1)], SPREAD, FACTS)
        self.assertEqual(u["l_m"], 0.71)
        self.assertFalse(u["stop_travel_confirmed"])
        self.assertEqual(u["proposals"], {"a_stop_travel_m": 0.71, "b_envelope_m_s": 0.6})
        self.assertNotIn("c_context", u["proposals"])

    def test_b_is_the_highest_speed_within_the_limit(self):
        # The limits of SPREAD's speeds: 0.70 m less 0.5121, 0.4205, 0.3281 and 0.2358 m.
        for s_plus, v in ((0.15, 0.6), (0.1879, 0.6), (0.188, 0.5), (0.2795, 0.5), (0.28, 0.4), (0.3719, 0.4),
                          (0.372, 0.3), (0.4642, 0.3), (0.4643, None)):
            u = dfd.use([drive(s_err=s_plus)], SPREAD, FACTS)
            self.assertEqual(u["proposals"]["b_envelope_m_s"], v, s_plus)

    def test_c_keeps_the_directions_and_kinds_in_which_every_drive_met_d1_to_d4(self):
        drives = [drive(target=0.3), drive(target=0.7), drive(target=-0.4, passed=False),
                  drive(target=-0.6), drive(target=0.4, kind="ramp"), drive(target=-0.5, kind="ramp")]
        c = dfd.use(drives, SPREAD, FACTS)["proposals"]["c_context"]
        self.assertEqual(c, [{"direction": "back", "kind": "ramp", "speeds_m_s": [0.5]},
                             {"direction": "forward", "kind": "ramp", "speeds_m_s": [0.4]},
                             {"direction": "forward", "kind": "step", "speeds_m_s": [0.3, 0.7]}])

    def test_a_plus_and_q_plus(self):
        u = dfd.use([drive(a_err=0.1, q_err=0.1), drive(a_err=-0.2, q_err=-0.3)], SPREAD, FACTS)
        self.assertEqual((u["a_plus_rel"], u["tilt_with_a_plus_deg"], u["tilt_with_a_plus_within"]),
                         (0.1, 8.723, True))
        self.assertEqual((u["q_plus_s"], u["stable_with_q_plus_s"], u["stable_with_q_plus_within"]), (0.1, 2.42, True))
        u = dfd.use([drive(a_err=0.9, q_err=0.7)], SPREAD, FACTS)
        self.assertFalse(u["tilt_with_a_plus_within"])
        self.assertFalse(u["stable_with_q_plus_within"])


class Spread(unittest.TestCase):
    def test_t_max_and_the_largest_stop_travel_up_to_each_speed(self):
        runs = [dict(run(travel=0.25, peak=4.0, stable=1.2), target_m_s=-0.3),
                dict(run(travel=0.22), target_m_s=0.3),
                dict(run(travel=0.24, peak=7.9, stable=2.3), target_m_s=0.5)]
        s = dfd.spread_summary(runs)
        self.assertEqual(s["by_speed_m"], {0.3: 0.25, 0.5: 0.25})
        self.assertEqual((s["t_max_m"], s["tilt_max_deg"], s["stable_max_s"]), (0.25, 7.9, 2.3))
        with self.assertRaises(fd.Refused):
            dfd.spread_summary(runs + [dict(run(), target_m_s=0.7, fell=True)])

    def test_the_committed_spread_is_of_the_plans_twin(self):
        version, runs = dfd.read_spread()
        self.assertEqual(version, dfd.TWIN_VERSION)
        s = dfd.spread_summary(runs)
        self.assertEqual((s["runs"], s["t_max_m"]), (400, 0.60679))   # [VP §9.7] T_max 0.6068 m


if __name__ == "__main__":
    unittest.main(verbosity=2)
