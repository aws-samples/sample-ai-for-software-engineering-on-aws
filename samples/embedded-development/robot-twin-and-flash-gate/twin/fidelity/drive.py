# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""A drive test of knowledge/tests/drive-tests.yaml in the twin, as twin/verification-plan.md [VP] §9 defines it.

The twin's push test (twin/harness/push.py) runs unchanged with no push: the robot is stood up, held and released as
there, and this file talks to the firmware over its serial link [RB1-NOTES p.5 §4.2] while it runs:

- `motion` on in the second cycle after the release, and a `stop` frame every KEEPALIVE_CYCLES (100 ms; LINK-TIMEOUT is
  500 ms) until the drive command;
- at DRIVE_AFTER_S after the release the `drive` command: a step (one frame with the target, repeated every 100 ms) or
  a ramp of DRIVE-PROFILE's rate (a frame every 5 ms cycle with the target that much further), held DRIVE-PROFILE's
  6 s;
- then the `stop` command, which sets the target to 0 at once, repeated every 100 ms, for the drive tests' observe_s.

Judged on the twin's physical state, never on the firmware's estimates:

- tilt_peak_deg: the largest |tilt - balance angle| from the release to the end (AC-8 with DRIVE-TILT);
- stop_travel_m: the largest distance of the axle from where it was at the stop command, until the end (AC-9 with
  STOP-TRAVEL);
- stable_after_stop_s: from the stop command to the start of the first STABLE-DEF hold after it (AC-9 with
  STOP-STABLE); None when none starts.
"""
import contextlib
import ctypes as C
import pathlib
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[1]
DRIVE_TESTS = SAMPLE / "knowledge" / "tests" / "drive-tests.yaml"

DRIVE_AFTER_S = 1.0     # design choice: the drive command 1.0 s after the release (the push test's settle time)
KEEPALIVE_CYCLES = 20   # design choice: a frame every 100 ms while the target does not change (LINK-TIMEOUT 500 ms)
DRIVE, MOTION, STOP = 0x10, 0x11, 0x12  # frame kinds [RB1-NOTES p.5 §4.2]
ACS = ["AC-8", "AC-9"]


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


def load_drive_tests(facts, path=DRIVE_TESTS):
    """The drive tests with the fact entries they cite resolved."""
    t = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8"))
    p, prof = t["pass"], facts[t["profile"]["fact"]]
    return {
        "version": t["version"], "points": t["points"], "observe_s": t["observe_s"],
        "seeds": range(t["seeds"]["first"], t["seeds"]["first"] + t["seeds"]["count"]),
        "ramp_m_s2": prof["ramp_m_s2"], "hold_s": prof["hold_s"],
        "fall": facts[t["fall"]["fact"]], "stable": facts[t["stable"]["fact"]],
        "tilt_deg": facts[p["max_tilt_deg"]["fact"]]["deg"],
        "stop_travel_m": facts[p["max_stop_travel_m"]["fact"]]["m"],
        "stable_within_s": facts[p["stable_after_stop"]["fact"]]["within_s"],
    }


def signed_speed(point):
    return point["speed_m_s"] * (1 if point["direction"] == "forward" else -1)


def _harness():
    sys.path.insert(0, str(SAMPLE / "twin" / "harness"))
    import fil
    import push as push_mod
    return fil, push_mod


@contextlib.contextmanager
def _driven(tw, dt, target, ramp, k_drive, k_stop):
    """tw's firmware with the drive test's frames sent before each of its cycles after the release."""
    fil, _ = _harness()
    fw = tw.fw
    step_fw = fw.step
    st = {"k": None, "cmd": 0.0}

    def send(b):
        fw.lib.rb1_fil_uart_send((C.c_uint8 * len(b)).from_buffer_copy(b), len(b))

    def step(accel, gyro, enc, mv):
        k = st["k"]
        if k is not None:  # cycles since the release
            if k == 1:
                send(frame(MOTION, [1]))
            elif k < k_drive:
                if k % KEEPALIVE_CYCLES == 0:
                    send(frame(STOP))
            elif k < k_stop:
                if ramp is None:
                    st["cmd"] = target
                else:
                    st["cmd"] += max(-ramp * dt, min(ramp * dt, target - st["cmd"]))
                if ramp is not None or k % KEEPALIVE_CYCLES == 0 or k == k_drive:
                    send(drive_frame(st["cmd"]))
            else:
                st["cmd"] = 0.0
                if k % KEEPALIVE_CYCLES == 0 or k == k_stop:
                    send(frame(STOP))
            st["k"] = k + 1
        out = step_fw(accel, gyro, enc, mv)
        if k is None and out.mode == fil.MODE_BALANCING:
            st["k"] = 0  # the next cycle is the first after the release
        return out

    fw.step = step
    try:
        yield
    finally:
        del fw.step


def run(tw, dtests, target_m_s, kind, seed):
    """One drive test in the twin tw (push.Twin) with this seed: target_m_s signed (+ forward, +x), kind "step" or
    "ramp". Returns the result dict (module docstring), with the verdicts on AC-8 and AC-9."""
    _, push_mod = _harness()
    dt = tw.facts["LOOP-PERIOD"]["ms"] / 1000
    if abs(push_mod.SETTLE_S - DRIVE_AFTER_S) > 1e-9:
        raise ValueError("the push test's settle time is not the drive command's time")
    k_drive = round(DRIVE_AFTER_S / dt)
    k_stop = k_drive + round(dtests["hold_s"] / dt)
    n_obs = round(dtests["observe_s"] / dt)
    ramp = dtests["ramp_m_s2"] if kind == "ramp" else None
    saved = tw.tests
    # The push test, of zero impulse, observed for the drive and the stop.
    tw.tests = dict(saved, observe_s=dtests["hold_s"] + dtests["observe_s"])
    try:
        with _driven(tw, dt, target_m_s, ramp, k_drive, k_stop):
            r, rows = tw.run(0.0, "front", seed, trace=True, test_id="drive")
    finally:
        tw.tests = saved
    names = [n for n, _ in push_mod.TRACE_FIELDS]
    ph, ti, xi, vli, vri = (names.index(n) for n in ("phase", "tilt_deg", "x_m", "v_l_m_s", "v_r_m_s"))
    free = [x for x in rows if x[ph] == "free"]
    beta = tw.plant.balance_angle_deg
    out = {"target_m_s": target_m_s, "kind": kind, "seed": seed, "started": r["started"], "fell": r["fell"],
           "initial_tilt_deg": r["initial_tilt_deg"], "battery_v": r["battery_v"]}
    if not r["started"] or not free:
        return out
    if r["fell"]:
        out["fall_t_s"] = r["fall_t_s"]
        out["acs"] = {"AC-8": False, "AC-9": False}
        return out
    # free[k] is the state at the end of free cycle k, (k + 1) cycles after the release, as in push.py.
    tilt = [abs(float(x[ti]) - beta) for x in free[:k_stop + n_obs]]
    x_stop = float(free[k_stop - 1][xi])  # where the axle was when the stop command was sent
    after = free[k_stop:k_stop + n_obs]
    stable = dtests["stable"]
    held, n_hold, start = 0, round(stable["hold_s"] / dt), None
    for i, x in enumerate(after):
        if abs(float(x[ti]) - beta) < stable["deg"] and max(abs(float(x[vli])), abs(float(x[vri]))) < stable["m_s"]:
            held += 1
            if held == n_hold:
                start = (i - n_hold + 2) * dt  # the hold's first row, after[i - n_hold + 1], from the stop command
                break
        else:
            held = 0
    out["tilt_peak_deg"] = round(max(tilt), 4)
    out["stop_travel_m"] = round(max(abs(float(x[xi]) - x_stop) for x in after), 5)
    out["stable_after_stop_s"] = None if start is None else round(start, 3)
    out["acs"] = {"AC-8": out["tilt_peak_deg"] <= dtests["tilt_deg"],
                  "AC-9": out["stop_travel_m"] <= dtests["stop_travel_m"] and start is not None
                  and start <= dtests["stable_within_s"]}
    return out
