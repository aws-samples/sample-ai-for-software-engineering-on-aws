#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Design record of the balance controller's gains in src/limits.h.

A linear-quadratic regulator on a planar model of RB-1 (an inverted pendulum on wheels), with the wheel acceleration
as its input and the parameters read from the fact entries (../knowledge/facts/parameters.yaml), followed by a
planar push check of the same cascade with the guard limits and the motor's torque-speed line.

This is a design aid, not evidence: the planar model leaves out the IMU, the encoders, the fixed-point arithmetic and
everything the twin (build plan item 3) adds. The twin, with the firmware built for the host in the loop, judges the
design [TR §4.3]. Run from reference-project/: python3 design/balance_gains.py
"""
import math
import pathlib
import sys

import numpy as np
import scipy.linalg as la
import yaml

FACTS = pathlib.Path(__file__).resolve().parents[2] / "knowledge" / "facts"
DT = 0.005  # LOOP-PERIOD

# Weights of the regulator: the largest tilt, tilt rate and commanded speed, and the largest acceleration, that cost
# the same. Design choices.
W_TILT_DEG, W_RATE_DPS, W_SPEED_M_S, W_ACCEL_M_S2 = 4.0, 80.0, 0.4, 8.0
K_WHEEL = 1.0  # N*m per m/s of wheel speed error, the inner loop


def facts():
    out = {}
    for name in ("parameters.yaml", "rules.yaml"):
        for f in yaml.safe_load((FACTS / name).read_text())["facts"]:
            out[f["id"]] = f.get("values") or {}
    return out


F = facts()
M = F["MASS-BODY"]["kg"]
m = F["MASS-WHEEL"]["kg"]
r = F["WHEEL-RADIUS"]["m"]
l = F["COM-HEIGHT"]["m"]
Ia = F["BODY-INERTIA"]["kg_m2"]
TS = F["MOTOR-STALL"]["n_m"]
V0 = F["MOTOR-NOLOAD"]["m_s"]
V_LIM = F["GUARD-SPEED"]["m_s"]
TQ_LIM = F["GUARD-TORQUE"]["n_m"]
H_PUSH = l + F["PUSH-POINT"]["m_above_com"]
PUSH_S = F["PUSH-POINT"]["duration_ms"] / 1000
G = 9.81
IW = 0.5 * m * r * r  # each wheel as a uniform disc: a design assumption, not a fact
MT = M + 2 * m + 2 * IW / r**2


def gains():
    # With the wheel acceleration a as input: (Ia + r M l) th'' = M g l th - (M l + r m_t) a.
    ie = Ia + r * M * l
    a = np.array([[0, 1, 0], [M * G * l / ie, 0, 0], [0, 0, 0]])  # state: tilt, tilt rate, commanded speed
    b = np.array([[0], [-(M * l + r * MT) / ie], [1]])
    q = np.diag([1 / math.radians(W_TILT_DEG) ** 2, 1 / math.radians(W_RATE_DPS) ** 2, 1 / W_SPEED_M_S**2])
    rr = np.array([[1 / W_ACCEL_M_S2**2]])
    mx = la.expm(np.block([[a, b], [np.zeros((1, 4))]]) * DT)
    ad, bd = mx[:3, :3], mx[:3, 3:]
    p = la.solve_discrete_are(ad, bd, q, rr)
    k = np.linalg.solve(rr + bd.T @ p @ bd, bd.T @ p @ ad)[0]
    return k, np.abs(np.linalg.eigvals(ad - bd @ k[None]))


def as_gain(v):
    """The (mantissa, exponent) of fixed.h for v."""
    e = 0
    while abs(v) >= 1:
        v /= 2
        e += 1
    while abs(v) < 0.5:
        v *= 2
        e -= 1
    mant = round(v * 32768)
    if abs(mant) == 32768:
        mant //= 2
        e += 1
    return mant, e


def deriv(s, tq, force):
    _, th, xd, thd = s
    c, sn = math.cos(th), math.sin(th)
    mm = np.array([[MT, M * l * c], [M * l * c, Ia]])
    f = np.array([2 * tq / r + M * l * sn * thd**2 + force, M * G * l * sn - 2 * tq + force * H_PUSH * c])
    return np.concatenate([[xd, thd], np.linalg.solve(mm, f)])


def push(k, impulse, observe=4.0):
    """A push from the back (toward +x [RB1-NOTES p.7 §6.5]; the planar model is symmetric) of this impulse;
    returns (fell, travel in m, time to stable in s or None)."""
    s = np.zeros(4)
    v_cmd = 0.0
    t_push, fall_t, held, stable = 0.2, 0.0, 0.0, None
    travel = 0.0
    for i in range(int((t_push + PUSH_S + observe) / DT)):
        t = i * DT
        acc = -(k @ np.array([s[1], s[3], v_cmd]))
        v_next = float(np.clip(v_cmd + acc * DT, -V_LIM, V_LIM))
        acc, v_cmd = (v_next - v_cmd) / DT, v_next
        tq = float(np.clip(r / 2 * MT * acc + K_WHEEL * (v_cmd - s[2]), -TQ_LIM, TQ_LIM))
        duty = float(np.clip(tq / TS + (s[2] - r * s[3]) / V0, -1, 1))
        for _ in range(10):
            tw = TS * (duty - (s[2] - r * s[3]) / V0)
            force = impulse / PUSH_S if t_push <= t < t_push + PUSH_S else 0.0
            s = s + deriv(s, tw, force) * (DT / 10)
        travel = max(travel, abs(s[0]))
        if abs(s[1]) > math.radians(F["FALL-DEF"]["deg"]):
            fall_t += DT
            if fall_t >= F["FALL-DEF"]["hold_s"]:
                return True, travel, None
        else:
            fall_t = 0.0
        if t >= t_push + PUSH_S:
            if abs(s[1]) < math.radians(F["STABLE-DEF"]["deg"]) and abs(s[2]) < F["STABLE-DEF"]["m_s"]:
                held += DT
                if held >= F["STABLE-DEF"]["hold_s"] and stable is None:
                    stable = t - (t_push + PUSH_S) - F["STABLE-DEF"]["hold_s"] + DT
            else:
                held = 0.0
    return False, travel, stable


def main():
    k, eig = gains()
    per_deg = math.pi / 180
    print("closed-loop eigenvalue magnitudes:", np.round(eig, 3))
    for name, v in (("K_TILT_GAIN", k[0] * per_deg), ("K_RATE_GAIN", k[1] * per_deg), ("K_SPEED_GAIN", k[2]),
                    ("FF_TORQUE_GAIN", r * MT / 2), ("K_WHEEL_GAIN", K_WHEEL)):
        mant, e = as_gain(v)
        print(f"{name:15s} GAIN({mant}, {e})  = {mant / 32768 * 2 ** e:.5f}")
    print("\nplanar push check (from the back), the current firmware: no position term")
    print("impulse N*s   fell   travel m   stable after s")
    for j in (0.20, 0.35, 0.45, 0.50, 0.60):
        fell, travel, stable = push(k, j)
        print(f"{j:10.2f}   {str(fell):5s}   {travel:8.3f}   {'-' if stable is None else f'{stable:.2f}'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
