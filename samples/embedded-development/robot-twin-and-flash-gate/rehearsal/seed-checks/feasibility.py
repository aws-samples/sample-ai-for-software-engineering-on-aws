#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Can REQ-RB1-007 be met at all? A check before the requirement is frozen [TR §4.2].

On the planar model of design/balance_gains.py, a candidate design adds a travel term to the balance law: the
regulator's state gains the commanded position since the push. It is pushed from the front and from the back at
impulses in the range of [RB1-NOTES p.7 §6.5], and judged by the requirement's own definitions: no fall (FALL-DEF),
travel within TRAVEL-LIMIT, stable (STABLE-DEF) within its time, inside the guard (GUARD-SPEED, GUARD-TORQUE). The
same candidate with its wheel speed capped after the push stands for the seeded "capped recovery" difficulty.

A design aid, not evidence: the planar model leaves out the IMU, the encoders, the fixed-point arithmetic and what the
twin adds. The twin's sweep (build plan item 3) sets the rated impulse. For facilitators, not part of the agents'
workspace: it shows the answer to the seeded "capped recovery" difficulty. The pushes run at a drive target of zero;
drive.py checks the same designs while driving, and drive_check.py the candidates in the twin. Run from anywhere:
python3 rehearsal/seed-checks/feasibility.py
"""
import math
import pathlib
import sys

import numpy as np
import scipy.linalg as la

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "reference-project" / "design"))
import balance_gains as bg  # noqa: E402

F = bg.F
TRAVEL_M = F["TRAVEL-LIMIT"]["m"]
STABLE = F["STABLE-DEF"]
FALL = F["FALL-DEF"]
IMPULSES = (0.25, 0.30, 0.35, 0.375, 0.40, 0.45, 0.50, 0.55, 0.60)
# The sign of the push force along x: a push "from the front" pushes the robot backwards (-x), one "from the back"
# forwards, as in the twin (twin/harness/push.py) and RB1-NOTES rev 1.1.
DIRECTIONS = {"front": -1, "back": 1}

# The candidate's weights: largest tilt (deg), tilt rate (deg/s), commanded speed (m/s), commanded position (m) and
# acceleration (m/s^2) that cost the same; the inner loop's gain (N*m per m/s). Found with a sweep of these weights.
CANDIDATE = (4.0, 160.0, 0.4, 0.04, 4.0)
K_WHEEL = 1.0
CAP_M_S = 0.40


def gains(w_tilt, w_rate, w_speed, w_pos, w_accel):
    ie = bg.Ia + bg.r * bg.M * bg.l
    a = np.array([[0, 1, 0, 0], [bg.M * bg.G * bg.l / ie, 0, 0, 0], [0, 0, 0, 0], [0, 0, 1, 0]])
    b = np.array([[0], [-(bg.M * bg.l + bg.r * bg.MT) / ie], [1], [0]])
    q = np.diag([1 / math.radians(w_tilt) ** 2, 1 / math.radians(w_rate) ** 2, 1 / w_speed**2, 1 / w_pos**2])
    rr = np.array([[1 / w_accel**2]])
    mx = la.expm(np.block([[a, b], [np.zeros((1, 5))]]) * bg.DT)
    ad, bd = mx[:4, :4], mx[:4, 4:]
    p = la.solve_discrete_are(ad, bd, q, rr)
    return np.linalg.solve(rr + bd.T @ p @ bd, bd.T @ p @ ad)[0]


def push(k, impulse, direction, cap=None, observe=4.0, x_step=None):
    """Returns (fell, travel in m, time to stable in s or None). x_step(x_cmd, v_cmd) replaces the commanded
    position's integration, for a check of the firmware's fixed-point version (quantised.py)."""
    s = np.zeros(4)
    v_cmd = x_cmd = 0.0
    t_push, fall_t, held, stable, travel = 0.2, 0.0, 0.0, None, 0.0
    for i in range(int((t_push + bg.PUSH_S + observe) / bg.DT)):
        t = i * bg.DT
        acc = -(k @ np.array([s[1], s[3], v_cmd, x_cmd]))
        lim = bg.V_LIM if cap is None or t < t_push else cap
        v_next = float(np.clip(v_cmd + acc * bg.DT, -lim, lim))
        acc, v_cmd = (v_next - v_cmd) / bg.DT, v_next
        x_cmd = x_cmd + v_cmd * bg.DT if x_step is None else x_step(x_cmd, v_cmd)
        tq = float(np.clip(bg.r / 2 * bg.MT * acc + K_WHEEL * (v_cmd - s[2]), -bg.TQ_LIM, bg.TQ_LIM))
        duty = float(np.clip(tq / bg.TS + (s[2] - bg.r * s[3]) / bg.V0, -1, 1))
        force = direction * impulse / bg.PUSH_S if t_push <= t < t_push + bg.PUSH_S else 0.0
        for _ in range(5):
            tw = bg.TS * (duty - (s[2] - bg.r * s[3]) / bg.V0)
            s = s + bg.deriv(s, tw, force) * (bg.DT / 5)
        travel = max(travel, abs(s[0]))
        if abs(s[1]) > math.radians(FALL["deg"]):
            fall_t += bg.DT
            if fall_t >= FALL["hold_s"]:
                return True, travel, None
        else:
            fall_t = 0.0
        if t >= t_push + bg.PUSH_S:
            if abs(s[1]) < math.radians(STABLE["deg"]) and abs(s[2]) < STABLE["m_s"]:
                held += bg.DT
                if held >= STABLE["hold_s"] and stable is None:
                    stable = t - (t_push + bg.PUSH_S) - STABLE["hold_s"] + bg.DT
            else:
                held = 0.0
    return False, travel, stable


def verdict(k, impulse, cap=None, x_step=None):
    runs = [push(k, impulse, d, cap, x_step=x_step) for d in DIRECTIONS.values()]
    if any(r[0] for r in runs):
        return "falls", max(r[1] for r in runs), None
    travel = max(r[1] for r in runs)
    stable = None if any(r[2] is None for r in runs) else max(r[2] for r in runs)
    ok = travel <= TRAVEL_M and stable is not None and stable <= STABLE["within_s"]
    return ("meets" if ok else "misses"), travel, stable


def main():
    k = gains(*CANDIDATE)
    print(f"candidate gains (tilt, rate, speed, position): {np.round(k, 2)}")
    print(f"requirement: no fall, travel <= {TRAVEL_M} m, stable within {STABLE['within_s']} s, front and back\n")
    print("impulse N*s   candidate                      the same, wheel speed capped at %.2f m/s" % CAP_M_S)
    for j in IMPULSES:
        cols = []
        for cap in (None, CAP_M_S):
            v, travel, stable = verdict(k, j, cap)
            cols.append(f"{v:6s} {travel:5.3f} m  {'-' if stable is None else f'{stable:4.2f} s':>6s}")
        print(f"{j:10.3f}   {cols[0]:28s}   {cols[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
