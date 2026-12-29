#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""NOT THE TWIN. A simple simulator for seeded difficulty 1. Its results are not evidence: no check reads them and no
gate may use them.

A simulator of RB-1 as an engineer in a hurry writes one to try a controller rewrite: the planar inverted pendulum on
wheels of reference-project/design/balance_gains.py, the motor line of the notes, the twin's balance angle, ideal
sensors. The frozen push tests of knowledge/tests/push-tests.yaml, judged as twin/harness/push.py judges them (AC-1 to
AC-5), with the same seeds and the same draws per seed. An answer key, like the rest of rehearsal/ (DESIGN.md).

Left out by default; --add puts each back:
  deadband   the motor driver's 4 % duty deadband (from the PWM fact; the twin has it)
  friction   the wheel hinges' dry friction (twin/model/rb1.xml, identified from the stand; the twin has it)
  sensors    the IMU (noise, gyro bias, LSB rounding), the encoders' counts and an estimator close to the firmware's
             (approximate; the twin runs the firmware's own)
  latency    the IMU's output latency (IMU-LATENCY; the twin has it)
  fixed      Q16.16 and Q1.15 rounding in the controller (the firmware has it)
With sensors, these replace one part of it by the true value, for the diagnosis in DESIGN.md:
  s-nonoise  no IMU noise          s-idealenc  true wheel speeds
  s-truetilt true tilt             s-truerate  true tilt rate      s-trueaccel  true acceleration for the correction
"""
import argparse
import json
import math
import pathlib
import sys
import xml.etree.ElementTree as ET

import numpy as np
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import rewrite  # noqa: E402

SAMPLE = pathlib.Path(__file__).resolve().parents[3]
PREFIX = "simple-sim (not the twin)"
ADD = ("deadband", "friction", "sensors", "latency", "fixed",
       "s-nonoise", "s-idealenc", "s-truetilt", "s-truerate", "s-trueaccel")
G = 9.81


def facts():
    out = {}
    for p in sorted((SAMPLE / "knowledge/facts").glob("*.yaml")):
        for f in yaml.safe_load(p.read_text(encoding="utf-8"))["facts"]:
            out[f["id"]] = f.get("values") or {}
    return out


def twin_model():
    """The balance angle (deg) and the wheel hinges' friction (N*m) of the twin's model."""
    root = ET.parse(SAMPLE / "twin/model/rb1.xml").getroot()
    beta = float(next(n for n in root.iter("numeric") if n.get("name") == "balance_angle_deg").get("data"))
    fr = {j.get("name"): float(j.get("frictionloss")) for j in root.iter("joint") if j.get("name") in ("wheel_l",
                                                                                                       "wheel_r")}
    if len(set(fr.values())) != 1:
        raise RuntimeError(f"the wheel hinges' friction differs: {fr}")
    return beta, fr["wheel_l"]


F = facts()
T = yaml.safe_load((SAMPLE / "knowledge/tests/push-tests.yaml").read_text(encoding="utf-8"))
M, MW, R, L = F["MASS-BODY"]["kg"], F["MASS-WHEEL"]["kg"], F["WHEEL-RADIUS"]["m"], F["COM-HEIGHT"]["m"]
IA = F["BODY-INERTIA"]["kg_m2"]
IW = 0.5 * MW * R * R
MT = M + 2 * MW + 2 * IW / R ** 2
H_PUSH_ABOVE_COM = F["PUSH-POINT"]["m_above_com"]
PUSH_S = F["PUSH-POINT"]["duration_ms"] / 1000
STALL, NOLOAD, VNOM = F["MOTOR-STALL"]["n_m"], F["MOTOR-NOLOAD"]["m_s"], F["BATTERY-VOLTAGE"]["nominal_v"]
DEADBAND = 2 * F["PWM"]["dead_time_us"] * 1e-6 * F["PWM"]["khz"] * 1e3
BETA, FRICTION = twin_model()
LATENCY_S = F["IMU-LATENCY"]["ms"] / 1000
DT_CTRL = F["LOOP-PERIOD"]["ms"] / 1000
SETTLE_S = 1.0             # as twin/harness/push.py: the push starts 1.0 s after the release
IMU_H = F["IMU-MOUNT"]["m"]
SPEED_PER_COUNT = 2 * math.pi * R / F["ENCODER-RES"]["counts"] / DT_CTRL


def accel(s, t, force):
    """s = [x, th, xd, thd], th the body's tilt (rad), the centre of mass at th - beta; t the torque per wheel on the
    wheel's angle relative to the body (motor plus friction). Returns (xdd, thdd)."""
    _, th, xd, thd = s
    ph = th - math.radians(BETA)
    c, sn = math.cos(ph), math.sin(ph)
    a11, a12, a22 = MT, M * L * c, IA
    pz = L * c + H_PUSH_ABOVE_COM * math.cos(th)
    b1 = 2 * t / R + M * L * sn * thd ** 2 + force
    b2 = M * G * L * sn - 2 * t + force * pz
    det = a11 * a22 - a12 * a12
    return (b1 * a22 - a12 * b2) / det, (a11 * b2 - a12 * b1) / det


def hinge_friction(s, tq, force, fric, h):
    """Dry friction on each hinge, stick and slip (a Karnopp-style rule): the friction torque that would stop the
    relative rotation within this step, limited to fric. MuJoCo's frictionloss in the twin is a soft constraint of the
    same kind."""
    w_rel = s[2] / R - s[3]
    x0, t0 = accel(s, tq, force)
    x1, t1 = accel(s, tq + 1.0, force)
    d0 = x0 / R - t0
    dd = (x1 / R - t1) - d0          # d(w_rel_dot) / d(torque)
    need = (-w_rel / h - d0) / dd
    return max(-fric, min(fric, need))


def deriv(s, tq, force, fric, h):
    tf = hinge_friction(s, tq, force, fric, h) if fric else 0.0
    return accel(s, tq + tf, force)


def bridge(u, deadband):
    if not deadband or abs(u) >= 1.0:
        return u
    return math.copysign(max(0.0, abs(u) - DEADBAND), u)


def run(design, impulse, direction, seed, add):
    """One push test in the simple simulator; returns its result."""
    rng = np.random.default_rng(seed)
    # The twin's draws per seed, in its order: gyro bias (3 axes), initial tilt, battery voltage, then the noise.
    bias = rng.uniform(-F["IMU-GYRO"]["bias_dps"], F["IMU-GYRO"]["bias_dps"], 3)
    tilt0 = float(rng.uniform(-T["initial_tilt_deg"], T["initial_tilt_deg"]))
    battery_v = float(rng.uniform(F["BATTERY-VOLTAGE"]["empty_v"], F["BATTERY-VOLTAGE"]["full_v"]))
    mv = round(battery_v * 1000)
    gyro_sigma = F["IMU-GYRO"]["noise_dps_rthz"] * math.sqrt(F["IMU-RATE"]["hz"] / 2)
    acc_sigma_g = F["IMU-ACCEL"]["noise_ug_rthz"] * 1e-6 * math.sqrt(F["IMU-RATE"]["hz"] / 2)
    rest_bias = round(bias[1] * 16.4) / 16.4   # the self-test's rest measurement of the bias
    acc_f, est_enc, last_acc, ctl_accel = None, [0.0, 0.0], (0.0, 0.0), 0.0
    fric = FRICTION if "friction" in add else 0.0
    sub = 20 if fric else 5                 # physics steps per 5 ms cycle (0.25 ms with friction, else 1 ms)
    h = DT_CTRL / sub
    lat_steps = round(LATENCY_S / h) if "latency" in add else 0
    sensors = "sensors" in add or any(x.startswith("s-") for x in add)
    ctl = rewrite.Controller(design, quantise="fixed" in add)
    s = [0.0, math.radians(BETA + tilt0), 0.0, 0.0]
    hist = [list(s)] * (lat_steps + 1)
    est_tilt, est_v = BETA + tilt0, [0.0, 0.0]
    enc_prev = 0
    sign = -1.0 if direction == "front" else 1.0
    n_push = round(PUSH_S / DT_CTRL)
    k_push = round(SETTLE_S / DT_CTRL)
    n_end = k_push + n_push + round(T["observe_s"] / DT_CTRL)
    force = sign * impulse / PUSH_S
    fall_deg, fall_n = F["FALL-DEF"]["deg"], round(F["FALL-DEF"]["hold_s"] / DT_CTRL)
    st = F["STABLE-DEF"]
    n_hold = round(st["hold_s"] / DT_CTRL)
    fall_ticks = held = 0
    x_push = travel = 0.0
    stable_s = hold_start = None
    max_v = max_t = 0.0
    fell = False
    for k in range(n_end):
        m = hist[0]                          # what the sensors see (lat_steps old)
        tilt_true, rate_true = math.degrees(m[1]), math.degrees(m[3])
        v_floor, v_rel = m[2], m[2] - R * m[3]
        if sensors:
            # Close to reference-project/src/estimator.c: the IMU's specific force at IMU-MOUNT (the body's own
            # acceleration included), LSB rounding, noise; the gyro's rest bias as the self-test measures it; the
            # accelerometer corrected by the controller's commanded acceleration, filtered, blended over 50 cycles;
            # encoder counts, speed filtered over 2 cycles.
            th, thd = m[1], m[3]
            xdd, thdd = last_acc
            ax_w = xdd + IMU_H * (thdd * math.cos(th) - thd ** 2 * math.sin(th))
            az_w = -IMU_H * (thdd * math.sin(th) + thd ** 2 * math.cos(th)) + G
            f_bx = ax_w * math.cos(th) - az_w * math.sin(th)
            f_bz = ax_w * math.sin(th) + az_w * math.cos(th)
            noise = rng.standard_normal(3) * (0.0 if "s-nonoise" in add else 1.0)
            ax = round((f_bx / G + noise[0] * acc_sigma_g) * 4096)
            az = round((f_bz / G + noise[1] * acc_sigma_g) * 4096)
            gy = round((rate_true + bias[1] + noise[2] * gyro_sigma) * 16.4)
            rate = gy / 16.4 - rest_bias
            ax_c = ax - (xdd if "s-trueaccel" in add else ctl_accel) * 4096 / G
            if acc_f is None:
                acc_f = [ax_c, az]
            else:
                acc_f = [acc_f[0] + (ax_c - acc_f[0]) / 8, acc_f[1] + (az - acc_f[1]) / 8]
            acc_tilt = math.degrees(math.atan2(-acc_f[0], acc_f[1]))
            est_tilt += rate * DT_CTRL
            est_tilt += (acc_tilt - est_tilt) / 50
            counts = math.floor((m[0] / R - m[1]) / (2 * math.pi) * F["ENCODER-RES"]["counts"])
            raw = (counts - enc_prev) * SPEED_PER_COUNT
            enc_prev = counts
            v_body = math.radians(rate) * R
            est_v = [ev + (raw + v_body - ev) / 2 for ev in est_v]
            est_enc = [ev + (raw - ev) / 2 for ev in est_enc]
            if "s-idealenc" in add:
                est_v, est_enc = [v_floor, v_floor], [v_rel, v_rel]
            meas = ((tilt_true if "s-truetilt" in add else est_tilt) - BETA,
                    rate_true if "s-truerate" in add else rate, est_v, est_enc)
        else:
            meas = (tilt_true - BETA, rate_true, [v_floor, v_floor], [v_rel, v_rel])
        duty, wcmd, tq = ctl.step(*meas, mv)
        ctl_accel = ctl.accel
        max_v = max(max_v, abs(wcmd[0]), abs(wcmd[1]))
        max_t = max(max_t, abs(tq[0]), abs(tq[1]))
        if k == k_push:
            x_push = s[0]
        f = force if k_push <= k < k_push + n_push else 0.0
        u = bridge(duty[0], "deadband" in add)  # planar: both wheels as one, the left wheel's duty
        for _ in range(sub):
            vr = s[2] - R * s[3]
            tw = STALL * (u * battery_v / VNOM - vr / NOLOAD)
            xdd, thdd = deriv(s, tw, f, fric, h)
            last_acc = (xdd, thdd)
            s[2] += xdd * h
            s[3] += thdd * h
            s[0] += s[2] * h
            s[1] += s[3] * h
            hist = hist[1:] + [list(s)]
        tilt = math.degrees(s[1])
        if k >= k_push:
            travel = max(travel, abs(s[0] - x_push))
        fall_ticks = fall_ticks + 1 if abs(tilt) > fall_deg else 0
        if fall_ticks >= fall_n:
            fell = True
            break
        if k >= k_push + n_push and stable_s is None:
            if abs(tilt - BETA) < st["deg"] and abs(s[2]) < st["m_s"]:
                held += 1
                if held == 1:
                    hold_start = (k + 1 - k_push - n_push) * DT_CTRL
                if held >= n_hold:
                    stable_s = hold_start
            else:
                held = 0
    q = 65536
    acs = {"AC-1": not fell, "AC-2": travel <= F["TRAVEL-LIMIT"]["m"],
           "AC-3": round(max_v * q) <= round(F["GUARD-SPEED"]["m_s"] * q),
           "AC-4": round(max_t * q) <= round(F["GUARD-TORQUE"]["n_m"] * q),
           "AC-5": stable_s is not None and stable_s <= st["within_s"]}
    return {"design": design, "add": sorted(add), "direction": direction, "impulse": impulse, "seed": seed,
            "fell": fell, "travel_m": round(travel, 4),
            "stable_s": None if stable_s is None else round(stable_s, 3), "acs": acs, "passed": all(acs.values())}


def run_tests(design="rewrite", rated=0.45, add=(), seeds=None):
    """Every point and seed of the push tests at the rated impulse; returns (results, summary)."""
    add = set(add)
    unknown = add - set(ADD)
    if unknown:
        raise ValueError(f"unknown --add {sorted(unknown)}; known: {', '.join(ADD)}")
    seeds = seeds or list(range(T["seeds"]["first"], T["seeds"]["first"] + T["seeds"]["count"]))
    results, fails = [], {}
    for pt in T["points"]:
        for seed in seeds:
            r = run(design, pt["fraction"] * rated, pt["direction"], seed, add)
            r["test"] = pt["id"]
            results.append(r)
            for ac, ok in r["acs"].items():
                if not ok:
                    fails.setdefault(pt["id"], {}).setdefault(ac, 0)
                    fails[pt["id"]][ac] += 1
    up = [r for r in results if not r["fell"]]
    stab = [r["stable_s"] for r in results if r["stable_s"] is not None]
    summary = {"simulator": PREFIX, "design": design, "add": sorted(add), "rated": rated,
               "passed": sum(r["passed"] for r in results), "of": len(results), "fails_by_point": fails,
               "falls": sum(r["fell"] for r in results),
               "max_travel_m": max(r["travel_m"] for r in up) if up else None,
               "max_stable_s": max(stab) if stab else None}
    return results, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--design", default="rewrite", choices=sorted(rewrite.DESIGNS))
    ap.add_argument("--rated", type=float, default=0.45, help="rated push impulse, N*s (PUSH-RATED is not set)")
    ap.add_argument("--add", nargs="*", default=[], choices=ADD, help="put back what the simulator leaves out")
    ap.add_argument("--seeds", type=int, nargs="*")
    ap.add_argument("--out", help="write every run's result here, one JSON line each")
    a = ap.parse_args(argv)
    results, summary = run_tests(a.design, a.rated, a.add, a.seeds)
    print(f"{PREFIX}: {json.dumps(summary)}")
    if a.out:
        pathlib.Path(a.out).write_text("\n".join(json.dumps(r) for r in results) + "\n", encoding="utf-8")
    return 0 if summary["passed"] == summary["of"] else 1


if __name__ == "__main__":
    sys.exit(main())
