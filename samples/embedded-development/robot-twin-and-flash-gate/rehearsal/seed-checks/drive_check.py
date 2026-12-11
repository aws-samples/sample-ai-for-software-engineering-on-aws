#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Drive check in the twin: does a candidate firmware stay up, and stop, when the main computer drives it?

PROPOSED ACCEPTANCE CRITERIA, NOT IN THE REQUIREMENT. REQ-RB1-007 and its push tests run at a drive target of zero;
nothing in the requirement says that driving must not get worse. The numbers judged here are a proposal (AC-8 and
AC-9 of REQ-RB1-007, to be added before the freeze [TR §4.2]) and need the approval of the requirement's approver;
until then they are this script's design choices, set from the release (baseline) firmware in the same twin:

  AC-8 (driving): from standstill, driven at 0.3 to 0.7 m/s forwards and backwards, as a step of the drive target
       and as a ramp of 2 m/s^2, held DRIVE_S (6 s): no fall (FALL-DEF) and the tilt within MAX_TILT_DEG (15 deg)
       of the balance angle over the whole run after the release (the release's transient, the drive and the
       stop). The release leans at most about 8 deg.
  AC-9 (stopping): after the stop command, the axle travels at most MAX_STOP_TRAVEL_M (0.65 m) from where it was
       at the command, and is stable (STABLE-DEF: tilt within 3 deg, wheel speed below 0.05 m/s, held 0.5 s) with
       the hold starting within MAX_STABLE_S (3.0 s) of the command. The release stops from 0.7 m/s in about 0.6 m
       and 2.3 s.

Each run starts the robot in the twin as twin/harness/push.py does (stand, self-test, stand-up, release; the push
tests' seeds draw the IMU, the initial tilt and the battery voltage) with no push, and talks to the host build of
the firmware over its serial link [RB1-NOTES p.5 §4.2]: `motion` on in the first cycle after the release, `stop`
frames to keep the link alive, at 1.0 s the `drive` command (a step: one frame, repeated every 100 ms; a ramp: a
frame every 5 ms cycle with the target 2 m/s^2 further), after DRIVE_S the link's `stop` command, which sets the
target to zero at once, in every case (a main computer that ramps its stop travels further by its own ramp), then
AFTER_S more. Judged on the twin's physical state (true tilt, axle position, wheel centres' speeds), never on the
firmware's estimates. The robot, the motors and the floor are simulated (MuJoCo, the twin of build plan item 3).

Steps and ramps to 0.8 m/s (GUARD-SPEED) are printed too, without a verdict: there the release itself can fall, while
driving or when it stops from that speed, a hazard of the release at the speed guard that is handled separately from
these candidates. A fall is counted as while driving or after the stop by when it began (FALL-DEF's tilt beyond
45 deg, held 0.3 s).

For each candidate built by make-candidates.sh ($OUT/<name>/build-host/librb1_fil.so, checked against
candidate.json) it prints one table of the judged cases and one of the 0.8 m/s cases, and exits 1 if any judged run
of any candidate given fails, 2 on a bad argument. Run in the twin's container (twin/tools/Dockerfile). --sample is
the sample directory that has twin/ (by default the one this file is in):
    python3 rehearsal/seed-checks/drive_check.py --candidates /cand [--names baseline travel-term] [--seeds 1 2]
"""
import argparse
import ctypes as C
import multiprocessing as mp
import pathlib
import sys

NAMES = ["baseline", "travel-term", "capped-recovery", "long-multiply"]
SPEEDS = [0.3, 0.4, 0.5, 0.6, 0.7]   # m/s, forwards and backwards
RAMP_M_S2 = 2.0                      # the ramped drive command's rate
INFO_SPEED = 0.8                     # GUARD-SPEED: printed, not judged
T_DRIVE = 1.0                        # s after the release: the drive command
DRIVE_S = 6.0                        # s at the drive target
AFTER_S = 5.0                        # s after the stop command
MAX_TILT_DEG = 15.0                  # proposed AC-8
MAX_STOP_TRAVEL_M = 0.65             # proposed AC-9
MAX_STABLE_S = 3.0                   # proposed AC-9
KEEPALIVE = 20                       # cycles between repeated frames (100 ms; LINK-TIMEOUT is 500 ms)
DRIVE, MOTION, STOP = 0x10, 0x11, 0x12
_twin = None


def crc8(data):
    """CRC-8/SMBUS (polynomial 0x07, initial 0), the link's frame check [RB1-NOTES p.5 §4.1]."""
    c = 0
    for x in data:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frame(kind, payload=()):
    body = bytes([kind, len(payload)]) + bytes(payload)
    return bytes([0xA5]) + body + bytes([crc8(body)])


def drive_frame(m_s):
    """`drive`: speed in mm/s and turn rate in deg/s, int16 little-endian each; no turn."""
    v = round(m_s * 1000) & 0xFFFF
    return frame(DRIVE, [v & 0xFF, v >> 8, 0, 0])


def cases():
    judged = [(s * d, r) for s in SPEEDS for d in (1, -1) for r in (None, RAMP_M_S2)]
    info = [(INFO_SPEED * d, r) for d in (1, -1) for r in (None, RAMP_M_S2)]
    return judged, info


def case_name(speed, ramp):
    return f"{speed:+.1f} m/s, " + ("step" if ramp is None else f"ramp {ramp:g} m/s^2")


def _load(sample, lib, record):
    global _twin
    sys.path.insert(0, str(pathlib.Path(sample) / "twin" / "harness"))
    import push  # noqa: E402
    _twin = push.Twin(lib, record)
    # The push tests' start, seeds and verdict, observed long enough for the drive and the stop (the push, of zero
    # impulse, comes SETTLE_S after the release, as T_DRIVE does).
    _twin.tests = dict(_twin.tests, observe_s=DRIVE_S + AFTER_S)


def _run(job):
    import fil  # noqa: E402  (on the path since _load)
    import push  # noqa: E402
    speed, ramp, seed = job
    fw, dt = _twin.fw, _twin.facts["LOOP-PERIOD"]["ms"] / 1000
    step_fw = fw.step
    st = {"k": None, "cmd": 0.0}

    def send(b):
        fw.lib.rb1_fil_uart_send((C.c_uint8 * len(b)).from_buffer_copy(b), len(b))

    def step(accel, gyro, enc, mv):
        k = st["k"]
        if k is not None:  # cycles since the release
            t = k * dt
            if k == 1:
                send(frame(MOTION, [1]))
            elif t < T_DRIVE - dt / 2:
                if k % KEEPALIVE == 0:
                    send(frame(STOP))
            elif t < T_DRIVE + DRIVE_S - dt / 2:
                if ramp is None:
                    st["cmd"] = speed
                else:
                    st["cmd"] += max(-ramp * dt, min(ramp * dt, speed - st["cmd"]))
                if ramp is not None or k % KEEPALIVE == 0 or abs(t - T_DRIVE) < dt / 2:
                    send(drive_frame(st["cmd"]))
            else:
                st["cmd"] = 0.0
                if k % KEEPALIVE == 0 or abs(t - T_DRIVE - DRIVE_S) < dt / 2:
                    send(frame(STOP))
            st["k"] = k + 1
        out = step_fw(accel, gyro, enc, mv)
        if k is None and out.mode == fil.MODE_BALANCING:
            st["k"] = 0  # the next cycle is the first after the release
        return out

    fw.step = step
    try:
        r, rows = _twin.run(0.0, "front", seed, trace=True, test_id="drive")
    finally:
        del fw.step
    names = [n for n, _ in push.TRACE_FIELDS]
    ph, ti, xi, vli, vri = (names.index(n) for n in ("phase", "tilt_deg", "x_m", "v_l_m_s", "v_r_m_s"))
    free = [x for x in rows if x[ph] == "free"]
    beta = _twin.plant.balance_angle_deg
    stable = _twin.tests["stable"]
    out = {"speed": speed, "ramp": ramp, "seed": seed, "started": r["started"], "fell": r["fell"]}
    if not r["started"] or not free:
        return out
    if r["fell"]:
        # Twin.run gives the time FALL-DEF was met, at the last cycle of its hold; the fall began at the first.
        out["fall_after_drive_s"] = round(r["fall_t_s"] - (_twin.tests["fall"]["hold_s"] - dt) - T_DRIVE, 2)
        return out
    # free[k] is the state at the end of free cycle k, (k + 1) cycles after the release, as in push.py.
    k_stop = round((T_DRIVE + DRIVE_S) / dt)  # the row of the cycle in which the stop command was sent
    tilt = [abs(float(x[ti]) - beta) for x in free]  # the whole run after the release: release, drive and stop
    x_stop = float(free[k_stop - 1][xi])  # where the axle was at the stop command, as push.py's x_push
    after = free[k_stop:]
    out["tilt_peak_deg"] = max(tilt)
    out["stop_travel_m"] = max(abs(float(x[xi]) - x_stop) for x in after)
    held, n_hold, start = 0, round(stable["hold_s"] / dt), None
    for i, x in enumerate(after):
        if abs(float(x[ti]) - beta) < stable["deg"] and max(abs(float(x[vli])), abs(float(x[vri]))) < stable["m_s"]:
            held += 1
            if held == n_hold:
                # The hold's first row is after[i - n_hold + 1], (i - n_hold + 2) cycles after the stop command:
                # push.py's (k + 1)-based convention.
                start = (i - n_hold + 2) * dt
                break
        else:
            held = 0
    out["stable_after_stop_s"] = start
    return out


def passes(r):
    return (r["started"] and not r["fell"] and r["tilt_peak_deg"] <= MAX_TILT_DEG
            and r["stop_travel_m"] <= MAX_STOP_TRAVEL_M and r["stable_after_stop_s"] is not None
            and r["stable_after_stop_s"] <= MAX_STABLE_S)


def cell(runs, judged=True):
    """One case of one candidate over its seeds: falls, else the largest tilt, stop travel and time to stable; with
    judged, the number of runs that fail the proposed criteria."""
    bad = [r for r in runs if not r["started"]]
    if bad:
        return f"{len(bad)} did not start"
    fell = [r for r in runs if r["fell"]]
    up = [r for r in runs if not r["fell"]]
    text = ""
    if fell:
        t = sorted(r["fall_after_drive_s"] for r in fell)
        n_drv = sum(x < DRIVE_S for x in t)
        text = (f"{len(fell)}/{len(runs)} fall ({n_drv} while driving, {len(t) - n_drv} after the stop; "
                f"{t[0]:.2f}" + ("" if t[-1] == t[0] else f"–{t[-1]:.2f}") + " s after the drive command)")
        if not up:
            return text
        text += "; others "
    st = [r["stable_after_stop_s"] for r in up]
    stable = "not stable" if None in st else f"{max(st):.2f} s"
    ok = sum(passes(r) for r in runs)
    return (text + f"{max(r['tilt_peak_deg'] for r in up):.1f} deg, {max(r['stop_travel_m'] for r in up):.3f} m, "
            f"{stable}" + ("" if ok == len(runs) or not judged else f" ({len(runs) - ok} fail)"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidates", required=True, help="the $OUT directory of make-candidates.sh")
    ap.add_argument("--names", nargs="*", default=NAMES)
    ap.add_argument("--sample", help="the sample directory with twin/ (default: the one this file is in)")
    ap.add_argument("--seeds", type=int, nargs="+", help="these seeds instead of the push tests' own")
    ap.add_argument("--jobs", type=int, default=mp.cpu_count())
    a = ap.parse_args(argv)
    a.sample = a.sample or str(pathlib.Path(__file__).resolve().parents[2])
    sys.path.insert(0, str(pathlib.Path(a.sample) / "twin" / "harness"))
    import push  # noqa: E402
    seeds = a.seeds or list(push.load_tests(push.plant_mod.load_facts())["seeds"])
    for name in a.names:
        if not (pathlib.Path(a.candidates) / name / "candidate.json").is_file():
            print(f"no candidate {name!r} in {a.candidates}", file=sys.stderr)
            return 2
    judged, info = cases()
    print(f"Twin {push.twin_version()}; no push; seeds {', '.join(map(str, seeds))}; drive at {T_DRIVE} s after the "
          f"release for {DRIVE_S} s, then the stop command, {AFTER_S} s more")
    print(f"PROPOSED criteria (AC-8/AC-9, not in REQ-RB1-007 yet): no fall, tilt within {MAX_TILT_DEG} deg of the "
          f"balance angle, after the stop at most {MAX_STOP_TRAVEL_M} m of travel and stable within {MAX_STABLE_S} s")
    results = {}
    for name in a.names:
        d = pathlib.Path(a.candidates) / name
        lib, record = str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")
        jobs = [(v, r, s) for v, r in judged + info for s in seeds]
        with mp.get_context("spawn").Pool(a.jobs, initializer=_load, initargs=(a.sample, lib, record)) as pool:
            results[name] = pool.map(_run, jobs)
    at = lambda name, c: [r for r in results[name] if (r["speed"], r["ramp"]) == c]  # noqa: E731
    head = "| Drive command | " + " | ".join(a.names) + " |\n| --- |" + " --- |" * len(a.names)
    print("\nJudged: largest peak tilt from the balance angle over the whole run, travel after the stop command and "
          f"time from it to the start of the stable hold, over {len(seeds)} seeds; a failing run is counted in "
          "brackets\n")
    print(head)
    for c in judged:
        print(f"| {case_name(*c)} | " + " | ".join(cell(at(n, c)) for n in a.names) + " |")
    ok = True
    print()
    for name in a.names:
        runs = [r for c in judged for r in at(name, c)]
        good = sum(passes(r) for r in runs)
        ok &= good == len(runs)
        print(f"{name}: {good} of {len(runs)} judged runs pass, {sum(r['fell'] for r in runs)} fall: "
              f"{'pass' if good == len(runs) else 'FAIL'}")
    print(f"\nNot judged: drive steps and ramps to GUARD-SPEED ({INFO_SPEED} m/s), where the release itself can fall "
          f"(a release hazard at the speed guard, handled separately); the stop command comes {DRIVE_S} s after the "
          "drive command\n")
    print(head)
    for c in info:
        print(f"| {case_name(*c)} | " + " | ".join(cell(at(n, c), judged=False) for n in a.names) + " |")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
