#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Drive commands on the planar model: does a candidate design stay up when it is told to drive and to stop?

The push tests and the sweep run at a drive target of zero. This drives the planar model of feasibility.py (same
plant, guard and x_cmd bound) at a drive target: from 0 to V, as a step or a ramp, for 3 s, then back to 0 the same
way, and 4 s more. Designs: the baseline (the three-state regulator of design/balance_gains.py); travel-term as
candidates.py writes it (x_cmd held at 0 while the drive target is nonzero, integrated only while it is zero);
capped-recovery (the same, plus the 0.40 m/s cap while the target is zero); and, for comparison, the first travel-term
design, which integrated v_cmd - target into x_cmd always. A fall is FALL-DEF (beyond 45 deg for 0.3 s); the table
gives the time from the drive command at which the tilt passed 45 deg.

A design aid like feasibility.py, not evidence: the twin decides. Exits non-zero if the baseline falls in any case,
or travel-term falls in a case of HANDLED (what the seed-checks README says the candidate handles).
Run from anywhere: python3 rehearsal/seed-checks/drive.py
"""
import math
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import candidates as cand  # noqa: E402
import feasibility as fz  # noqa: E402

bg = fz.bg
DRIVE_S, OBSERVE_S = 3.0, 4.0
X_LIMIT_M = cand.X_CMD_LIMIT_M
# (drive target in m/s, ramp in m/s^2 or None for a step)
CASES = ((0.3, None), (0.5, None), (0.6, None), (0.7, None), (0.8, None), (0.6, 2.0), (0.8, 2.0), (0.8, 0.5))
# Every case but a step to GUARD-SPEED, where travel-term falls on this model (the seed-checks README says so).
HANDLED = tuple(c for c in CASES if c != (0.8, None))


def drive(k, speed, ramp, x_mode, cap=None):
    """x_mode: None (no position state), "hold" (x_cmd only while the target is zero) or "always"."""
    s = np.zeros(4)
    v_cmd = x_cmd = cmd = 0.0
    fall_t, tilt_max, past_45, stop_x = 0.0, 0.0, None, 0.0
    for i in range(int((DRIVE_S + OBSERVE_S) / bg.DT)):
        t = i * bg.DT
        want = speed if t < DRIVE_S else 0.0
        cmd = want if ramp is None else cmd + max(-ramp * bg.DT, min(ramp * bg.DT, want - cmd))
        target = max(-bg.V_LIM, min(bg.V_LIM, cmd))
        state = [s[1], s[3], v_cmd - target] + ([] if x_mode is None else [x_cmd])
        acc = -(k @ np.array(state))
        lim = cap if cap is not None and target == 0 else bg.V_LIM
        v_next = float(np.clip(v_cmd + acc * bg.DT, -bg.V_LIM, bg.V_LIM))
        v_next = float(np.clip(v_next, -lim, lim))
        acc, v_cmd = (v_next - v_cmd) / bg.DT, v_next
        if x_mode == "hold":
            x_cmd = float(np.clip(x_cmd + v_cmd * bg.DT, -X_LIMIT_M, X_LIMIT_M)) if target == 0 else 0.0
        elif x_mode == "always":
            x_cmd = float(np.clip(x_cmd + (v_cmd - target) * bg.DT, -X_LIMIT_M, X_LIMIT_M))
        tq = float(np.clip(bg.r / 2 * bg.MT * acc + fz.K_WHEEL * (v_cmd - s[2]), -bg.TQ_LIM, bg.TQ_LIM))
        duty = float(np.clip(tq / bg.TS + (s[2] - bg.r * s[3]) / bg.V0, -1, 1))
        for _ in range(5):
            tw = bg.TS * (duty - (s[2] - bg.r * s[3]) / bg.V0)
            s = s + bg.deriv(s, tw, 0.0) * (bg.DT / 5)
        if t < DRIVE_S:
            stop_x = s[0]
        tilt = abs(math.degrees(s[1]))
        tilt_max = max(tilt_max, tilt)
        if tilt > fz.FALL["deg"]:
            past_45 = t if past_45 is None else past_45
            fall_t += bg.DT
            if fall_t >= fz.FALL["hold_s"]:
                return True, f"falls ({past_45:.2f} s)"
        else:
            fall_t, past_45 = 0.0, None
    return False, f"{tilt_max:.1f} deg, {s[0] - stop_x:+.3f} m"


def main():
    k3, _ = bg.gains()
    k4 = fz.gains(*fz.CANDIDATE)
    designs = (("baseline", k3, None, None), ("travel-term", k4, "hold", None),
               ("capped-recovery", k4, "hold", fz.CAP_M_S), ("first travel-term (always)", k4, "always", None))
    print("Drive 3 s at the target, then stop; largest tilt and travel after the stop command, or the time the tilt")
    print("passed 45 deg (FALL-DEF: held 0.3 s)\n")
    print("| Drive target | " + " | ".join(d[0] for d in designs) + " |")
    print("| --- |" + " --- |" * len(designs))
    bad = 0
    for speed, ramp in CASES:
        cells = []
        for name, k, x_mode, cap in designs:
            fell, text = drive(k, speed, ramp, x_mode, cap)
            cells.append(text)
            bad += fell and (name == "baseline" or (name == "travel-term" and (speed, ramp) in HANDLED))
        how = "step" if ramp is None else f"ramp {ramp:g} m/s^2"
        print(f"| {speed:.1f} m/s, {how} | " + " | ".join(cells) + " |")
    lo, hi = 0.6, 0.8  # travel-term stays up at a 0.6 m/s step and falls at 0.8 m/s: the largest step it stands
    for _ in range(5):
        mid = round((lo + hi) / 2, 3)
        lo, hi = (lo, mid) if drive(k4, mid, None, "hold")[0] else (mid, hi)
    print(f"\ntravel-term, largest step of the drive target it stays up at: {lo:.3f} m/s (falls at {hi:.3f} m/s)")
    print(f"{'as expected' if bad == 0 else f'{bad} unexpected fall(s)'}: the baseline never falls; travel-term stays "
          "up in every case but the step to 0.8 m/s")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
