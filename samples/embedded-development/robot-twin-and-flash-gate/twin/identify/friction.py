# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Identifies the friction of the twin's wheel hinges from the stand characterisation (../data/characterization/,
its README describes the experiment), and from nothing else: no recorded push, no reference model.

Two estimates per wheel and direction, then one value for the twin:

1. Break-away (ramp-fwd, ramp-rev). Every cycle at which the wheel, just broken away, turns at 1 to 5 rad/s
   (speed w over a centred 0.2 s window): the ramp rises so slowly that the wheel is in balance there, so the
   motor's torque at that duty and speed, from the twin's own motor line and deadband (harness/plant.py:
   MOTOR-STALL (bridge_duty V / V_nominal - w r / MOTOR-NOLOAD)), is the friction; the mean over those cycles. The
   wheel's acceleration adds at most sqrt(2 J w k), with k the ramp's torque rate (printed as the bias bound).
   Revised after the first look at the data, before any value went into the twin: the first version took the
   torque at standstill (no back-EMF term) at the first cycle past 1 rad/s over 20 ms and read 0.0236 N*m; the back-
   EMF at 1 rad/s alone is 0.014 N*m. With the back-EMF term but the 20 ms window it read 0.0066 N*m: one encoder
   count in 20 ms is 0.24 rad/s, 0.0034 N*m of back-EMF. Below the break-away the wheel creeps, from 4.2 % duty on
   (a soft friction, as MuJoCo's frictionloss is); the twin has the same frictionloss, so the creep is not motion.
2. Coast-down (coast-fwd, coast-rev). From the cycle after the driver goes off to the last but one cycle at which the
   count still changes, a least-squares parabola through the wheel's angle against time; its curvature is the
   deceleration a, and the friction torque is J a, with J the twin's wheel inertia about its hinge (model/rb1.xml,
   a uniform disc, the same design choice as the firmware's FF_TORQUE_GAIN). The residual of the fit is printed: a
   coast-down that is not a parabola has a speed-dependent part the twin leaves out.
3. Steady speed, report only: the last 0.5 s at 80 % duty in coast-fwd and coast-rev, where the motor's torque
   equals the friction: MOTOR-STALL (bridge_duty V / V_nominal - v / MOTOR-NOLOAD).

The rule, fixed before the data existed: if the means of 1 and 2 over both wheels and directions agree within 20 %
of their mean, the twin's frictionloss on each wheel hinge is the mean of the two (MuJoCo's frictionloss is one value
for sticking and sliding); otherwise it is the break-away mean, and the gap is reported. Rounded to 0.1 mN*m.

Run from the sample's directory, in the twin's image: python twin/identify/friction.py [--json out.json]
"""
import argparse
import csv
import hashlib
import json
import math
import pathlib
import sys
import xml.etree.ElementTree as ET

import numpy as np

SAMPLE = pathlib.Path(__file__).resolve().parents[2]
DATA = SAMPLE / "twin" / "data" / "characterization"
sys.path.insert(0, str(SAMPLE / "twin" / "harness"))
import plant  # noqa: E402

BREAKAWAY_RAD_S, SLIDE_MAX_RAD_S = 1.0, 5.0
HALF = 20  # cycles each side of the speed's centred window, 0.2 s in all
AGREE = 0.20
STEADY_S = 0.5


def load(data_dir=DATA):
    """name -> list of rows (dicts of numbers), after checking every file against manifest.json."""
    data_dir = pathlib.Path(data_dir)
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    out = {}
    for name, digest in manifest["files"].items():
        raw = (data_dir / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"{name}: SHA-256 differs from manifest.json")
        rows = list(csv.DictReader(raw.decode("utf-8").splitlines()))
        out[pathlib.Path(name).stem] = [{k: float(v) for k, v in r.items()} for r in rows]
    return manifest, out


def wheel_inertia(model=plant.MODEL):
    """The twin's wheel inertia about its hinge (y), kg*m^2, from the model's wheel_l inertial."""
    for body in ET.parse(model).iter("body"):
        if body.get("name") == "wheel_l":
            return float(body.find("inertial").get("diaginertia").split()[1])
    raise ValueError("no wheel_l in the model")


def breakaway(rows, side, p, rad_per_count, dt):
    """Mean friction over the ramp's cycles where the wheel turns at BREAKAWAY_RAD_S to SLIDE_MAX_RAD_S, and the
    time of the first of them."""
    enc = np.array([r["enc_" + side] for r in rows])
    torques, first = [], None
    for k in range(HALF, len(rows) - HALF):
        w = (enc[k + HALF] - enc[k - HALF]) * rad_per_count / (2 * HALF * dt)
        if rows[k]["driver_on"] and BREAKAWAY_RAD_S <= abs(w) <= SLIDE_MAX_RAD_S:
            r = rows[k]
            torques.append(abs(p.motor_torque(r["duty_" + side], r["battery_mv"] / 1000, w * p.r)))
            first = r["t_s"] if first is None else first
    if not torques:
        raise ValueError("the wheel never broke away")
    return float(np.mean(torques)), first, len(torques)


def coast(rows, side, rad_per_count, j):
    off = next(i for i, r in enumerate(rows) if i and rows[i - 1]["driver_on"] and not r["driver_on"])
    enc = np.array([r["enc_" + side] for r in rows])
    last = max(i for i in range(off, len(rows)) if enc[i] != enc[i - 1])
    seg = slice(off + 1, last - 1)
    t = np.array([r["t_s"] for r in rows])[seg]
    theta = enc[seg] * rad_per_count
    c2, c1, c0 = np.polyfit(t - t[0], theta, 2)
    resid = theta - np.polyval([c2, c1, c0], t - t[0])
    return {"torque_n_m": abs(2 * c2) * j, "samples": len(t), "speed_rad_s": abs(c1),
            "residual_rms_counts": float(np.sqrt(np.mean(resid ** 2)) / rad_per_count)}


def steady(rows, side, p, rad_per_count, dt):
    off = next(i for i, r in enumerate(rows) if i and rows[i - 1]["driver_on"] and not r["driver_on"])
    n = round(STEADY_S / dt)
    a, b = rows[off - 1 - n], rows[off - 1]
    w = (b["enc_" + side] - a["enc_" + side]) * rad_per_count / (n * dt)
    v = abs(w) * p.r
    return {"speed_rad_s": abs(w),
            "torque_n_m": abs(p.motor_torque(abs(b["duty_" + side]), b["battery_mv"] / 1000, v))}


def identify(data_dir=DATA):
    facts = plant.load_facts()
    p = plant.Plant(facts)
    manifest, data = load(data_dir)
    rad_per_count = 2 * math.pi / facts["ENCODER-RES"]["counts"]
    dt = facts["LOOP-PERIOD"]["ms"] / 1000
    j = wheel_inertia()
    res = {"manifest_sha256": hashlib.sha256((pathlib.Path(data_dir) / "manifest.json").read_bytes()).hexdigest(),
           "wheel_inertia_kg_m2": j, "breakaway": {}, "coast": {}, "steady": {}}
    for d in ("fwd", "rev"):
        for side in ("l", "r"):
            key = f"{d}-{side}"
            tq, t, n = breakaway(data[f"ramp-{d}"], side, p, rad_per_count, dt)
            res["breakaway"][key] = {"torque_n_m": tq, "first_t_s": t, "cycles": n}
            res["coast"][key] = coast(data[f"coast-{d}"], side, rad_per_count, j)
            res["steady"][key] = steady(data[f"coast-{d}"], side, p, rad_per_count, dt)
    ramp = [r for r in data["ramp-fwd"] if r["duty_l"]]
    k = (p.stall * ramp[-1]["battery_mv"] / 1000 / p.v_nominal * (ramp[-1]["duty_l"] - ramp[0]["duty_l"]) / 32768
         / (ramp[-1]["t_s"] - ramp[0]["t_s"]))  # the ramp's torque rate, N*m/s
    res["breakaway_bias_bound_n_m"] = math.sqrt(2 * j * BREAKAWAY_RAD_S * k)
    mean = {m: float(np.mean([v["torque_n_m"] for v in res[m].values()])) for m in ("breakaway", "coast", "steady")}
    res["mean_n_m"] = mean
    both = (mean["breakaway"] + mean["coast"]) / 2
    res["agree"] = abs(mean["breakaway"] - mean["coast"]) <= AGREE * both
    res["frictionloss_n_m"] = round(both if res["agree"] else mean["breakaway"], 4)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="also write the result to this file")
    a = ap.parse_args(argv)
    res = identify()
    text = json.dumps(res, indent=1)
    print(text)
    if a.json:
        pathlib.Path(a.json).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
