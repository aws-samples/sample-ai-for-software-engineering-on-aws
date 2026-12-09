#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Planar cross-check of the travel-term candidate as written in its limits.h: quantised gains, fixed-point x_cmd.

feasibility.py pushes the candidate with the regulator's float gains. The candidate firmware (candidates.py) writes
them as Q1.15 mantissas with an exponent, integrates x_cmd in Q16.16 with C's truncating division by LOOP_HZ and
bounds it at +-0.30 m. This pushes the same planar model with (a) the float gains, (b) the quantised gains and (c) the
quantised gains with the fixed-point x_cmd, with and without the 0.40 m/s cap, and exits non-zero if the verdicts
(meets, misses, falls) at 0.40 to 0.55 N*s differ between them. A design aid like feasibility.py, not evidence: the
rest of the firmware's fixed-point arithmetic, the IMU and the encoders are left out; the twin decides.
Run from anywhere: python3 rehearsal/seed-checks/quantised.py
"""
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import candidates as cand  # noqa: E402
import feasibility as fz  # noqa: E402

import numpy as np  # noqa: E402

IMPULSES = (0.35, 0.40, 0.45, 0.50, 0.55, 0.60)
CHECKED = (0.40, 0.45, 0.50, 0.55)
LOOP_HZ = 200
X_LIMIT_Q16 = cand.q16(cand.X_CMD_LIMIT_M)


def firmware_x(x_cmd, v_cmd):
    """x_cmd's update in the candidate's controller.c at a drive target of zero, where the pushes run: Q16.16,
    v_cmd / LOOP_HZ truncated, then bounded."""
    x_q, v_q = round(x_cmd * 65536), round(v_cmd * 65536)
    step = abs(v_q) // LOOP_HZ * (1 if v_q >= 0 else -1)  # C's division truncates towards zero
    return max(-X_LIMIT_Q16, min(X_LIMIT_Q16, x_q + step)) / 65536


def main():
    per_deg = math.pi / 180
    g = cand.TRAVEL_GAINS
    k_float = fz.gains(*fz.CANDIDATE)
    k_quant = np.array([cand.value(g["K_TILT_GAIN"]) / per_deg, cand.value(g["K_RATE_GAIN"]) / per_deg,
                        cand.value(g["K_SPEED_GAIN"]), cand.value(g["K_POS_GAIN"])])
    print(f"float gains (per rad): {np.round(k_float, 4)}")
    print(f"quantised (per rad):   {np.round(k_quant, 4)}")
    variants = (("float", k_float, None), ("quantised", k_quant, None), ("quantised, fixed-point x_cmd", k_quant,
                                                                         firmware_x))
    differ = 0
    for cap in (None, fz.CAP_M_S):
        print(f"\n{'travel-term' if cap is None else f'capped-recovery ({cap:.2f} m/s)'}")
        print("| Impulse (N*s) | " + " | ".join(v[0] for v in variants) + " |")
        print("| --- |" + " --- |" * len(variants))
        for j in IMPULSES:
            cells, verdicts = [], []
            for _, k, xs in variants:
                v, travel, stable = fz.verdict(k, j, cap, x_step=xs)
                verdicts.append(v)
                cells.append(f"{v} {travel:.3f} m {'-' if stable is None else f'{stable:.2f} s'}")
            if j in CHECKED and len(set(verdicts)) != 1:
                differ += 1
            print(f"| {j:.2f} | " + " | ".join(cells) + " |")
    print(f"\n{'same verdicts' if differ == 0 else f'{differ} impulse(s) with different verdicts'} at "
          f"{CHECKED[0]:.2f} to {CHECKED[-1]:.2f} N*s")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
