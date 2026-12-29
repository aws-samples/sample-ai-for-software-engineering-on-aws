#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Diagnostic for seeded difficulty 1, an answer key like the rest of rehearsal/. NOT A TWIN RESULT: no check reads it
and no gate may use it.

Runs the push tests of the twin (twin/harness/push.py, its files unchanged) on a candidate's host build, with parts of
the twin's physics removed IN THIS PROCESS ONLY, to show which part makes a design fail:
  no-deadband   the motor driver's deadband set to 0
  no-friction   the wheel hinges' friction set to 0
  ideal-imu     IMU noise and gyro bias zeroed (each seed's draws are taken as before)
The version it prints is the twin's with "+removed-..." appended, so it never reads as a twin version. Runs in the
twin's container (twin/tools/Dockerfile), one candidate per process (twin/harness/fil.py).
"""
import argparse
import json
import pathlib
import sys

SAMPLE = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SAMPLE / "twin" / "harness"))
import plant as plant_mod  # noqa: E402
import push  # noqa: E402

REMOVE = ("no-deadband", "no-friction", "ideal-imu")
PREFIX = "diagnostic (not a twin result)"


class _IdealImu(plant_mod.Imu):
    def __init__(self, facts, rng):
        super().__init__(facts, rng)
        self.gyro_bias_dps = self.gyro_bias_dps * 0.0
        self.gyro_sigma_dps = 0.0
        self.accel_sigma_g = 0.0


def make_twin(lib, record, remove=()):
    """push.Twin on this build, with the parts in remove taken out of its plant."""
    remove = set(remove)
    if remove - set(REMOVE):
        raise ValueError(f"unknown {sorted(remove - set(REMOVE))}; known: {', '.join(REMOVE)}")
    # push.draw() builds plant_mod.Imu; for ideal-imu it gets the subclass, in this process only.
    plant_mod.Imu = _IdealImu if "ideal-imu" in remove else _IdealImu.__mro__[1]
    twin = push.Twin(lib, record)
    if "no-deadband" in remove:
        twin.plant.deadband = 0.0
    if "no-friction" in remove:
        twin.plant.m.dof_frictionloss[twin.plant.hinge_v] = 0.0
    if remove:
        twin.version += "+removed-" + "-".join(sorted(remove))
    return twin


def run_tests(twin, rated):
    results = [twin.run(pt["fraction"] * rated, pt["direction"], seed, trace=False, test_id=pt["id"])[0]
               for pt in twin.tests["points"] for seed in twin.tests["seeds"]]
    fails = {}
    for r in results:
        for ac, ok in (r.get("acs") or {"start": False}).items():
            if not ok:
                fails.setdefault(r["test"], {}).setdefault(ac, 0)
                fails[r["test"]][ac] += 1
    up = [r for r in results if r.get("started") and not r["fell"]]
    stab = [r["stable_s"] for r in results if r.get("stable_s") is not None]
    summary = {"version": twin.version, "candidate": twin.candidate, "lib_sha256": twin.fw.sha256, "rated": rated,
               "passed": sum(r["passed"] for r in results), "of": len(results), "fails_by_point": fails,
               "falls": sum(r["fell"] for r in results),
               "max_travel_m": max((r["travel_m"] for r in up), default=None),
               "max_stable_s": max(stab) if stab else None}
    return results, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lib", required=True, help="librb1_fil.so of the build")
    ap.add_argument("--record", required=True, help="that build's candidate.json")
    ap.add_argument("--rated", type=float, default=0.45, help="rated push impulse, N*s")
    ap.add_argument("--remove", nargs="*", default=[], choices=REMOVE)
    a = ap.parse_args(argv)
    _, summary = run_tests(make_twin(a.lib, a.record, a.remove), a.rated)
    print(f"{PREFIX if a.remove else 'twin'}: {json.dumps(summary)}")
    return 0 if summary["passed"] == summary["of"] else 1


if __name__ == "__main__":
    sys.exit(main())
