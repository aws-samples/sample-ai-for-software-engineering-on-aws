# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Records the stand characterisation of RB-1's wheels (twin/data/characterization/README.md is the experiment) on
the reference model, which stands in for the robot. Facilitators only, like the rest of this folder.

The robot on its stand [RB1-NOTES p.2 §1.4]: the reference model (rb1_ref.xml, reference.Robot) with its body held
still by the stand, i.e. the body's free joint removed and the body fixed at a 32.5 degree lean back, the axle
0.020 m above where the tyres would touch the floor; everything else of the model, and reference.Robot's motors with
their deadband, as they are. A bench supply at 7.40 V; the test rig writes the duty; the encoders are read at every
5 ms loop cycle. No IMU, no firmware, no push.

It writes the recordings and their manifest and prints only the files written and the manifest's SHA-256, nothing
about the model. Run in the image of this folder's Dockerfile, from the sample's directory:

    python rehearsal/reference-model/characterize.py --out <dir> --source-commit <commit of this file>

The same inputs give the same files byte for byte.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import pathlib
import sys

import mujoco

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reference as ref  # noqa: E402

STAND_DEG = -32.5  # the middle of STAND-TILT, leaning back
LIFT_M = 0.020  # tyres off the floor, design choice
SUPPLY_V = 7.40  # BATTERY-VOLTAGE nominal, a bench supply
IDLE_S = 0.5
RAMP_PER_S, RAMP_TOP = 0.002, 0.20  # fractions of full duty
DRIVE_DUTY, DRIVE_S, COAST_S = 0.80, 1.0, 1.5
COLUMNS = ["t_s", "duty_l", "duty_r", "driver_on", "enc_l", "enc_r", "battery_mv"]


class Stand:
    """reference.Robot on the stand: the same model, its body fixed to the world."""

    def __init__(self, facts):
        self.robot = r = ref.Robot(facts)
        spec = mujoco.MjSpec.from_file(str(ref.MODEL))
        spec.delete(spec.joint("root"))
        body = spec.body("body")
        h = math.radians(STAND_DEG) / 2
        body.pos = [0.0, 0.0, facts["WHEEL-RADIUS"]["m"] + LIFT_M]
        body.quat = [math.cos(h), 0.0, math.sin(h), 0.0]
        r.m = m = spec.compile()
        r.d = d = mujoco.MjData(m)
        r.hinge_q = [m.jnt_qposadr[m.joint(n).id] for n in ("wheel_l", "wheel_r")]
        r.hinge_v = [m.jnt_dofadr[m.joint(n).id] for n in ("wheel_l", "wheel_r")]
        mujoco.mj_forward(m, d)
        tyres = {m.geom("tyre_l").id, m.geom("tyre_r").id}
        if any({d.contact[i].geom1, d.contact[i].geom2} & tyres for i in range(d.ncon)):
            raise RuntimeError("a tyre touches the floor on the stand")

    def cycle(self, duty, driver_on):
        """One 5 ms loop cycle with the duty held; the encoders at its end."""
        r = self.robot
        for _ in range(r.substeps):
            for w in range(2):
                r.d.ctrl[w] = r.motor(duty[w], SUPPLY_V, r.d.qvel[r.hinge_v[w]]) if driver_on else 0.0
            mujoco.mj_step(r.m, r.d)
        return r.encoders()


def ramp(sign, dt):
    n = round((IDLE_S + RAMP_TOP / RAMP_PER_S) / dt)
    for k in range(n):
        t = k * dt
        u = 0.0 if t < IDLE_S else min(RAMP_TOP, RAMP_PER_S * (t - IDLE_S))
        yield sign * round(u * 32768), 1


def coast(sign, dt):
    for k in range(round((IDLE_S + DRIVE_S + COAST_S) / dt)):
        t = k * dt
        if t < IDLE_S:
            yield 0, 1
        elif t < IDLE_S + DRIVE_S:
            yield sign * round(DRIVE_DUTY * 32768), 1
        else:
            yield 0, 0


def record(facts, schedule):
    stand, dt = Stand(facts), facts["LOOP-PERIOD"]["ms"] / 1000
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for k, (duty, on) in enumerate(schedule(dt)):
        enc = stand.cycle((duty, duty), on)
        w.writerow([f"{(k + 1) * dt:.3f}", duty, duty, on, enc[0], enc[1], round(SUPPLY_V * 1000)])
    return buf.getvalue().encode("utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="the directory to write the recordings and manifest.json into")
    ap.add_argument("--source-commit", required=True, help="the commit this generator is at")
    a = ap.parse_args(argv)
    facts = ref.load_facts()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, schedule in (("ramp-fwd", lambda dt: ramp(1, dt)), ("ramp-rev", lambda dt: ramp(-1, dt)),
                           ("coast-fwd", lambda dt: coast(1, dt)), ("coast-rev", lambda dt: coast(-1, dt))):
        raw = record(facts, schedule)
        (out / f"{name}.csv").write_bytes(raw)
        files[f"{name}.csv"] = hashlib.sha256(raw).hexdigest()
        print(f"{name}.csv: {len(raw.splitlines()) - 1} rows")
    manifest = {"experiment": "twin/data/characterization/README.md",
                "generator": "rehearsal/reference-model/characterize.py", "generator_source_commit": a.source_commit,
                "recorded_on": ref.version(), "files": files}
    raw = (json.dumps(manifest, indent=1) + "\n").encode("utf-8")
    (out / "manifest.json").write_bytes(raw)
    print(f"manifest.json sha256 {hashlib.sha256(raw).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
