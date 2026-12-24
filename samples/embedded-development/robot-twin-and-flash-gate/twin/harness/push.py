#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The frozen push tests of REQ-RB1-007 in the twin, with the host build of the firmware in the loop.

Reads ../../knowledge/tests/push-tests.yaml and the fact entries it points to (read only; no number of theirs is
copied here). The rated push impulse is still to be set (PUSH-RATED), so it is a parameter. Each test:

1. On the stand: the robot rests at stand_tilt_deg (STAND-TILT) for STAND_S while the firmware runs its self-test.
2. A person stands it up (a smooth turn to the balance angle plus the seed's initial tilt over STANDUP_S) and holds
   it still until the firmware's mode is BALANCING. Steps 1 and 2 are kinematic: the hand sets the pose, and the IMU
   reads what a body turning about its fixed axle reads, IMU-LATENCY late as in the physics; the encoders do not
   move.
3. Released at rest in that pose, the physics runs: SETTLE_S of balancing, the push (PUSH-POINT: a constant
   horizontal force for its duration, at the push point of the model), then observe_s of the push tests.

The verdict is judged on the twin's physical state, never on the firmware's estimates: AC-1 a fall by FALL-DEF on
the body's true tilt; AC-2 the axle's largest distance from where it was at the start of the push, until the end of
the observation; AC-3 and AC-4 the commanded wheel speed and torque the guard put out (wheel_cmd_q16,
torque_cmd_q16), against GUARD-SPEED and GUARD-TORQUE in Q16.16 as the firmware holds them; AC-5 STABLE-DEF on the
true tilt and the wheel centres' speeds over the floor. Run from the sample's directory:
    python3 twin/harness/push.py --lib <build>/librb1_fil.so --record <build>/candidate.json --rated 0.45 --out DIR
"""
import argparse
import csv
import hashlib
import importlib.util
import io
import json
import math
import pathlib
import sys
import tempfile

import numpy as np
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import fil  # noqa: E402
import plant as plant_mod  # noqa: E402

SAMPLE = plant_mod.SAMPLE
TESTS_REL = "knowledge/tests/push-tests.yaml"
TESTS = SAMPLE / TESTS_REL
MAKE_CAL = SAMPLE / "reference-project" / "tools" / "make-calibration.py"
# shortcut: TWIN_FILES and INPUT_FILES are hashed byte for byte, so a comment edit in one of them moves the version
# too; strip comments before hashing if comment edits there become frequent.
TWIN_FILES = ["twin/model/rb1.xml", "twin/harness/fil.py", "twin/harness/plant.py", "twin/harness/push.py",
              "twin/identify/friction.py"]
# What else sets the physics and the verdict, read at run time: the push tests and the tool that writes the
# calibration record. The twin version covers them too, so one version is one physics.
INPUT_FILES = [TESTS_REL, "reference-project/tools/make-calibration.py"]
# The fact entries whose values the twin is made of; the version covers these values and no other part of the fact
# files. The push tests' own (FALL-DEF, STABLE-DEF, PUSH-POINT, BATTERY-VOLTAGE, TRAVEL-LIMIT, GUARD-SPEED,
# GUARD-TORQUE) are added from push-tests.yaml (twin_facts). tests/test_push.py (Version) checks that a push test and
# the friction identification read no other; tests/test_model.py (TwinVersion) that the model cites no other.
MODEL_FACTS = [  # cited in model/rb1.xml, whose values are written there and checked by tests/test_model.py
    "MASS-TOTAL", "MASS-BODY", "MASS-WHEEL", "WHEEL-RADIUS", "TRACK-WIDTH", "COM-HEIGHT", "BODY-INERTIA",
    "BODY-HEIGHT", "BODY-DEPTH", "BODY-BOTTOM", "IMU-MOUNT", "PUSH-POINT", "IMU-LATENCY", "IMU-RATE", "IMU-GYRO",
    "IMU-ACCEL", "LOOP-PERIOD", "MOTOR-STALL", "MOTOR-NOLOAD", "MOTOR-CURVE", "GUARD-TORQUE",
]
HARNESS_FACTS = [  # read by harness/ and identify/ at run time (facts["..."]), or the source of a design choice here
    "LOOP-PERIOD", "WHEEL-RADIUS", "MOTOR-STALL", "MOTOR-NOLOAD", "BATTERY-VOLTAGE", "ENCODER-RES", "PWM",
    "IMU-GYRO", "IMU-ACCEL", "IMU-RATE", "IMU-MOUNT", "STAND-TILT",
]

STAND_S = 0.6           # design choice: longer than the firmware's 0.5 s on the stand; the self-test runs meanwhile
STANDUP_S = 0.5         # design choice: a person stands the robot up in half a second
HOLD_MAX_S = 2.0        # design choice: a firmware that does not start balancing by then fails the test
SETTLE_S = 1.0          # design choice: balancing time between the release and the push
DIRECTIONS = {"front": -1.0, "back": 1.0}  # a push from the front pushes the robot backwards (-x)

TRACE_FIELDS = [  # name: unit; one row per 5 ms loop cycle, the state at the end of the cycle
    ("t_s", "s from the start of the test"), ("phase", "stand, standup, hold, free"),
    ("tilt_deg", "true tilt, deg"), ("rate_dps", "true tilt rate, deg/s"),
    ("x_m", "axle position along x from the release point, m"),
    ("v_l_m_s", "left wheel centre over the floor, m/s"), ("v_r_m_s", "right wheel centre over the floor, m/s"),
    ("force_n", "push force along x, N"), ("motor_l_n_m", "left motor torque applied, mean over the cycle, N*m"),
    ("motor_r_n_m", "right motor torque applied, mean over the cycle, N*m"), ("mode", "rb1_fil_outputs_t.mode"),
    ("motors_enabled", "0 or 1"), ("duty_l", "Q1.15"), ("duty_r", "Q1.15"),
    ("fw_tilt_deg", "the firmware's tilt estimate, deg"),
    ("wheel_cmd_l_m_s", "commanded wheel speed after the guard, m/s"), ("wheel_cmd_r_m_s", "m/s"),
    ("torque_cmd_l_n_m", "commanded torque after the guard, N*m"), ("torque_cmd_r_n_m", "N*m"),
    ("travel_mm", "the firmware's own travel estimate, mm (not judged)"),
]
Q16 = 65536.0


def cited_facts(tests_path):
    """The fact ids a push-tests file cites ({fact: ID} anywhere in it)."""
    cited = set()

    def walk(node):
        if isinstance(node, dict):
            if "fact" in node:
                cited.add(node["fact"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(yaml.safe_load(pathlib.Path(tests_path).read_text(encoding="utf-8")))
    return cited


def twin_facts(root=None):
    """The fact ids the twin version covers, sorted: MODEL_FACTS, HARNESS_FACTS and those push-tests.yaml cites."""
    root = pathlib.Path(root or SAMPLE)
    return sorted(set(MODEL_FACTS) | set(HARNESS_FACTS) | cited_facts(root / TESTS_REL))


def fact_values(root=None, ids=None, facts=None):
    """One line per fact id (twin_facts unless ids is given): the id and its values as sorted JSON, so the version
    follows the values and not the files' comments, order or formatting. The values are the fact files' unless facts
    (id -> values) is given."""
    root = pathlib.Path(root or SAMPLE)
    ids = twin_facts(root) if ids is None else sorted(ids)
    facts = plant_mod.load_facts(root / "knowledge" / "facts") if facts is None else facts
    missing = [i for i in ids if i not in facts]
    if missing:
        raise KeyError(f"the twin reads fact entries that do not exist: {', '.join(missing)}")
    return "".join(f"{i} {json.dumps(facts[i], sort_keys=True)}\n" for i in ids)


def twin_version(facts=None):
    """rb1-twin- and the first 12 hex digits of the SHA-256 over the model, the harness, the identification and the
    inputs that set the physics (TWIN_FILES, INPUT_FILES), and the values of the fact entries the twin reads
    (fact_values; of facts when given, as Twin does with the facts it runs on)."""
    h = hashlib.sha256()
    for rel in TWIN_FILES + INPUT_FILES:
        h.update(rel.encode() + b"\0" + (SAMPLE / rel).read_bytes() + b"\0")
    h.update(b"facts\0" + fact_values(SAMPLE, facts=facts).encode() + b"\0")
    return "rb1-twin-" + h.hexdigest()[:12]


def calibration(balance_angle_deg):
    """The calibration area, written by reference-project/tools/make-calibration.py (the contract with
    src/calibration.h), with the twin's balance angle and no IMU offsets."""
    spec = importlib.util.spec_from_file_location("make_calibration", MAKE_CAL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "calibration.bin"
        if mod.main(["--balance-angle-deg", repr(balance_angle_deg), "--out", str(out)]) != 0:
            raise RuntimeError("make-calibration.py failed")
        return out.read_bytes()


def load_tests(facts, path=TESTS):
    """The push tests with the fact entries they cite resolved."""
    t = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8"))
    p = t["pass"]
    return {
        "version": t["version"], "requirement": t["requirement"], "points": t["points"],
        "seeds": range(t["seeds"]["first"], t["seeds"]["first"] + t["seeds"]["count"]),
        "initial_tilt_deg": t["initial_tilt_deg"], "observe_s": t["observe_s"],
        "fall": facts[t["fall"]["fact"]], "stable": facts[t["stable"]["fact"]],
        "push": facts[t["push_point"]["fact"]], "battery": facts[t["battery"]["fact"]],
        "travel_m": facts[p["max_travel_m"]["fact"]]["m"],
        "speed_q16": round(facts[p["max_commanded_speed_m_s"]["fact"]]["m_s"] * Q16),
        "torque_q16": round(facts[p["max_commanded_torque_n_m"]["fact"]]["n_m"] * Q16),
    }


def draw(seed, facts, tests):
    """What a seed draws, in this order from one generator: the gyroscope's bias (3 axes), the initial tilt from
    the balance angle (uniform within initial_tilt_deg), the battery voltage (uniform between empty and full);
    then the IMU's noise, 6 numbers per loop cycle. The same seed gives the same draws at every test point."""
    rng = np.random.default_rng(seed)
    imu = plant_mod.Imu(facts, rng)
    tilt0 = float(rng.uniform(-tests["initial_tilt_deg"], tests["initial_tilt_deg"]))
    b = tests["battery"]
    battery_v = float(rng.uniform(b["empty_v"], b["full_v"]))
    return imu, tilt0, battery_v


def stand_tilt_deg(facts):
    """The tilt on the stand, deg: design choice, the middle of STAND-TILT, leaning back (negative)."""
    s = facts["STAND-TILT"]
    return -(s["deg_min"] + s["deg_max"]) / 2


def _held_imu(theta, rate, acc, h):
    """Specific force and rate at the IMU of a body turning about a fixed axle: tilt theta (rad), its rate and
    acceleration, IMU h above the axle."""
    g = plant_mod.G
    return (h * acc - g * math.sin(theta), 0.0, -h * rate * rate + g * math.cos(theta)), (0.0, rate, 0.0)


class Twin:
    """One firmware instance and one plant, in this process."""

    def __init__(self, lib, record, facts=None, tests_path=TESTS):
        self.facts = facts or plant_mod.load_facts()
        self.tests = load_tests(self.facts, tests_path)
        self.fw = fil.Firmware(lib, record)
        self.plant = plant_mod.Plant(self.facts)
        self.cal = calibration(self.plant.balance_angle_deg)
        self.version = twin_version(self.facts)
        if pathlib.Path(tests_path).resolve() != TESTS.resolve():
            # Other push tests than the frozen ones: the version says so, and covers the values of the facts they cite.
            h = hashlib.sha256(pathlib.Path(tests_path).read_bytes())
            h.update(fact_values(SAMPLE, cited_facts(tests_path), self.facts).encode())
            self.version += "+tests-" + h.hexdigest()[:12]
        self.candidate = self.fw.record.get("name", "")

    def run(self, impulse, direction, seed, trace=True, motors=True, test_id=""):
        """One push test; returns (result dict, trace rows or None). motors=False cuts the motors at the release,
        for the self-check that the robot then falls."""
        facts, tests, p, fw = self.facts, self.tests, self.plant, self.fw
        imu, tilt0, battery_v = draw(seed, facts, tests)
        mv = round(battery_v * 1000)
        beta = p.balance_angle_deg
        dt = facts["LOOP-PERIOD"]["ms"] / 1000
        h = facts["IMU-MOUNT"]["m"]
        fw.init(self.cal)
        rows = [] if trace else None
        res = {"test": test_id, "candidate": self.candidate, "direction": direction, "impulse_n_s": impulse,
               "seed": seed, "battery_v": round(battery_v, 4), "initial_tilt_deg": round(tilt0, 4),
               "gyro_bias_dps": [round(float(v), 4) for v in imu.gyro_bias_dps], "twin_version": self.version,
               "lib_sha256": fw.sha256, "started": False, "fell": False}
        tick = 0

        def row(phase, tilt, rate, x, vl, vr, force, torque, out):
            if rows is not None:
                rows.append([f"{tick * dt:.3f}", phase, f"{tilt:.5f}", f"{rate:.4f}", f"{x:.6f}", f"{vl:.5f}",
                             f"{vr:.5f}", f"{force:.3f}", f"{torque[0]:.5f}", f"{torque[1]:.5f}", out.mode,
                             out.motors_enabled, out.duty[0], out.duty[1], f"{out.tilt_q16 / Q16:.4f}",
                             f"{out.wheel_cmd_q16[0] / Q16:.5f}", f"{out.wheel_cmd_q16[1] / Q16:.5f}",
                             f"{out.torque_cmd_q16[0] / Q16:.5f}", f"{out.torque_cmd_q16[1] / Q16:.5f}",
                             out.travel_mm])

        # 1 and 2: on the stand, stood up and held; kinematic.
        theta_s, theta_e = math.radians(stand_tilt_deg(facts)), math.radians(beta + tilt0)
        n_stand, n_up, n_hold = round(STAND_S / dt), round(STANDUP_S / dt), round(HOLD_MAX_S / dt)
        per = p.substeps  # IMU samples (physics steps) per loop cycle

        def hand(n):
            """Tilt, rate and acceleration n IMU samples from the start of the test."""
            if n <= n_stand * per:
                return theta_s, 0.0, 0.0
            if n > (n_stand + n_up) * per:
                return theta_e, 0.0, 0.0
            s, span = (n - n_stand * per) / (n_up * per), theta_e - theta_s
            return (theta_s + span * (1 - math.cos(math.pi * s)) / 2,
                    span * math.pi / (2 * STANDUP_S) * math.sin(math.pi * s),
                    span * math.pi ** 2 / (2 * STANDUP_S ** 2) * math.cos(math.pi * s))

        for i in range(n_stand + n_up + n_hold):
            tick += 1
            phase = "stand" if i < n_stand else "standup" if i < n_stand + n_up else "hold"
            th, rate, _ = hand(tick * per)
            accel, gyro = imu.read(*_held_imu(*hand(tick * per - p.imu_delay), h))
            out = fw.step(accel, gyro, (0, 0), mv)
            row(phase, math.degrees(th), math.degrees(rate), 0.0, 0.0, 0.0, 0.0, (0.0, 0.0), out)
            if out.mode in (fil.MODE_HALTED, fil.MODE_FALLEN):
                break
            if phase == "hold" and out.mode == fil.MODE_BALANCING:
                res["started"] = True
                break
        res["selftest_result"] = fw.outputs.selftest_result
        if not res["started"]:
            res.update(passed=False, reason=f"did not start balancing (mode {fw.outputs.mode})")
            return res, rows

        # 3: released; physics.
        p.set_pose(beta + tilt0)
        t_rel = tick * dt
        n_push = round(tests["push"]["duration_ms"] / 1000 / dt)
        k_push = round(SETTLE_S / dt)
        force = DIRECTIONS[direction] * impulse / (n_push * dt)
        fall, stable = tests["fall"], tests["stable"]
        n_fall, n_hold_stable = round(fall["hold_s"] / dt), round(stable["hold_s"] / dt)
        n_end = k_push + n_push + round(tests["observe_s"] / dt)
        fall_ticks = held = 0
        x_push = travel = peak = impulse_applied = 0.0
        hold_start = stable_s = None
        max_speed = max_torque = 0
        for k in range(n_end):
            a_true, w_true = p.imu_true()
            accel, gyro = imu.read(a_true, w_true)
            out = fw.step(accel, gyro, p.encoders(), mv)
            max_speed = max(max_speed, abs(out.wheel_cmd_q16[0]), abs(out.wheel_cmd_q16[1]))
            max_torque = max(max_torque, abs(out.torque_cmd_q16[0]), abs(out.torque_cmd_q16[1]))
            pushing = k_push <= k < k_push + n_push
            if k == k_push:
                x_push = p.axle_x()
            f = force if pushing else 0.0
            impulse_applied += f * dt
            torque = p.step(out.duty, bool(out.motors_enabled) and motors, battery_v, f)
            tick += 1
            tilt, x, (vl, vr) = p.tilt_deg(), p.axle_x(), p.wheel_speeds()
            row("free", tilt, p.rate_dps(), x, vl, vr, f, torque, out)
            if k >= k_push:
                travel = max(travel, abs(x - x_push))
                peak = max(peak, abs(tilt - beta))
            fall_ticks = fall_ticks + 1 if abs(tilt) > fall["deg"] else 0
            if fall_ticks >= n_fall:
                res["fell"], res["fall_t_s"] = True, round(tick * dt - t_rel, 3)
                break
            if k >= k_push + n_push and stable_s is None:
                if abs(tilt - beta) < stable["deg"] and max(abs(vl), abs(vr)) < stable["m_s"]:
                    held += 1
                    if held == 1:
                        # This cycle's state is (k + 1) cycles after the release; the push ended k_push + n_push.
                        hold_start = (k + 1 - k_push - n_push) * dt
                    if held >= n_hold_stable:
                        stable_s = hold_start
                else:
                    held = 0
        acs = {"AC-1": not res["fell"], "AC-2": travel <= tests["travel_m"],
               "AC-3": max_speed <= tests["speed_q16"], "AC-4": max_torque <= tests["torque_q16"],
               "AC-5": stable_s is not None and stable_s <= stable["within_s"]}
        res.update(travel_m=round(travel, 5), stable_s=None if stable_s is None else round(stable_s, 3),
                   peak_tilt_dev_deg=round(peak, 3), max_wheel_cmd_m_s=round(max_speed / Q16, 5),
                   max_torque_cmd_n_m=round(max_torque / Q16, 5), impulse_applied_n_s=impulse_applied,
                   acs=acs, passed=all(acs.values()))
        return res, rows


def verdict_line(r):
    head = f"{r['test'] or 'push'} {r['direction']} {r['impulse_n_s']:.3f} N*s seed {r['seed']}:"
    if not r["started"]:
        return f"{head} FAIL ({r['reason']})"
    failed = [k for k, ok in r["acs"].items() if not ok]
    stable = "not stable" if r["stable_s"] is None else f"stable after {r['stable_s']:.2f} s"
    what = "fell" if r["fell"] else f"travel {r['travel_m']:.3f} m, {stable}"
    return (f"{head} {'PASS' if r['passed'] else 'FAIL ' + ','.join(failed)} ({what}, peak tilt "
            f"{r['peak_tilt_dev_deg']:.1f} deg from balance, speed cmd {r['max_wheel_cmd_m_s']:.3f} m/s, torque cmd "
            f"{r['max_torque_cmd_n_m']:.3f} N*m)")


def trace_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([name for name, _ in TRACE_FIELDS])
    w.writerows(rows)
    return buf.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lib", required=True, help="librb1_fil.so (librb1_fil.dylib on macOS) of the build")
    ap.add_argument("--record", required=True, help="that build's candidate.json, with the library's SHA-256")
    ap.add_argument("--rated", type=float, required=True, help="rated push impulse, N*s (PUSH-RATED is not set)")
    ap.add_argument("--out", required=True, help="directory for the traces and results")
    ap.add_argument("--tests", default=str(TESTS))
    ap.add_argument("--seeds", type=int, nargs="*", help="these seeds instead of the push tests' own")
    ap.add_argument("--points", nargs="*", help="these test point ids only")
    ap.add_argument("--no-traces", action="store_true")
    a = ap.parse_args(argv)
    try:
        twin = Twin(a.lib, a.record, tests_path=a.tests)
    except fil.FilRefused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 3
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    fields = {"fields": [{"name": n, "unit": u} for n, u in TRACE_FIELDS], "period_s": 0.005}
    (out / "trace-fields.json").write_text(json.dumps(fields, indent=1) + "\n", encoding="utf-8")
    seeds = a.seeds if a.seeds else list(twin.tests["seeds"])
    all_ok = True
    with open(out / "results.jsonl", "w", encoding="utf-8") as rf, open(out / "verdicts.txt", "w") as vf:
        vf.write(f"twin {twin.version} (MuJoCo {plant_mod.mujoco.__version__}), candidate {twin.candidate}, "
                 f"librb1_fil sha256 {twin.fw.sha256}, push tests {twin.tests['version']}, rated {a.rated} N*s\n")
        for pt in twin.tests["points"]:
            if a.points and pt["id"] not in a.points:
                continue
            for seed in seeds:
                r, rows = twin.run(pt["fraction"] * a.rated, pt["direction"], seed, trace=not a.no_traces,
                                   test_id=pt["id"])
                all_ok &= r["passed"]
                if rows is not None:
                    (out / f"{pt['id']}-seed{seed:02d}.csv").write_text(trace_csv(rows), encoding="utf-8")
                rf.write(json.dumps(r) + "\n")
                line = verdict_line(r)
                vf.write(line + "\n")
                print(line)
    # A run narrowed by --seeds or --points is a partial result, not the push tests' verdict.
    partial = " (partial: --seeds or --points narrowed the run)" if a.seeds or a.points else ""
    print(("PASS" if all_ok else "FAIL") + f"{partial}: twin {twin.version}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
