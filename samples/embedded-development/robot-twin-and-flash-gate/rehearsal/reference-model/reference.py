# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""RB-1's reference model: the stand-in for the real robot that the recorded pushes come from (facilitators only).

Written separately from the twin (twin/): its own MJCF model (rb1_ref.xml), its own firmware binding, procedure and
judging, and three effects the first twin left out, the first two design choices of this file or the model:

- static friction: a dry friction of 0.010 N*m at each wheel hinge (rb1_ref.xml, frictionloss);
- the motor driver's deadband: the bridge loses twice the PWM dead time per period, 2 x 1 us x 20 kHz = 4 % of duty
  (PWM), and a duty below that gives no torque;
- IMU latency: the firmware reads the IMU sample taken 2 ms earlier (IMU_LATENCY_S), on the IMU's 1 ms grid. A design
  choice of the same value until RB1-NOTES rev 1.1 gave it (IMU-LATENCY); now checked against that fact at start-up.

The release firmware runs in the loop: the host build librb1_fil.so of #73's baseline, refused unless it has the SHA-256
its build record (candidate.json) gives. The parameters come from the same fact entries as the twin's, read at run time.
"""
import ctypes as C
import hashlib
import importlib.util
import json
import math
import pathlib

import mujoco
import numpy as np
import yaml

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[1]
FACTS_DIR = SAMPLE / "knowledge" / "facts"
MODEL = HERE / "rb1_ref.xml"
MAKE_CAL = SAMPLE / "reference-project" / "tools" / "make-calibration.py"
G = 9.81
Q16 = 65536

IMU_LATENCY_S = 0.002   # IMU-LATENCY, 2 ms, the IMU's digital low-pass filter (checked against the fact at start-up)
IMU_PERIOD_S = 0.001    # IMU-RATE, 1000 Hz (checked against the fact at start-up)
STAND_S = 0.8           # design choice: on the stand for 0.8 s (the firmware needs 0.5 s at rest)
STANDUP_S = 0.6         # design choice: a person stands the robot up in 0.6 s
HOLD_MAX_S = 3.0        # design choice: the robot is held until the firmware balances, at most 3 s
# Bench measurement of the physical state (a motion-capture bench), design choice: white noise per frame.
BENCH_NOISE = {"tilt_deg": 0.05, "rate_dps": 0.3, "x_m": 0.0002, "wheel_m_s": 0.003}

MODE_BALANCING, MODE_FALLEN, MODE_HALTED = 2, 3, 4


class Refused(Exception):
    """The firmware is not the build its record names, or does not speak interface version 1."""


def load_facts():
    out = {}
    for path in sorted(FACTS_DIR.glob("*.yaml")):
        for f in yaml.safe_load(path.read_text(encoding="utf-8"))["facts"]:
            out[f["id"]] = f.get("values") or {}
    return out


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def version():
    """rb1-ref- and 12 hex digits of a SHA-256 over this model's files."""
    h = hashlib.sha256()
    for name in ("rb1_ref.xml", "reference.py", "generate.py", "generate_drives.py"):
        h.update(name.encode() + b"\0" + (HERE / name).read_bytes() + b"\0")
    return "rb1-ref-" + h.hexdigest()[:12]


# ------------------------------------------------------------------ the firmware (reference-project/src/hal/host/rb1_fil.h)

class FilInputs(C.Structure):
    _fields_ = [("accel", C.c_int16 * 3), ("gyro", C.c_int16 * 3), ("imu_ok", C.c_uint8), ("pad0", C.c_uint8 * 3),
                ("encoder", C.c_int32 * 2), ("battery_mv", C.c_uint16), ("pad1", C.c_uint16)]


class FilOutputs(C.Structure):
    _fields_ = [("mode", C.c_uint32), ("duty", C.c_int16 * 2), ("motors_enabled", C.c_uint8),
                ("reset_requested", C.c_uint8), ("flags", C.c_uint16), ("tilt_q16", C.c_int32),
                ("wheel_cmd_q16", C.c_int32 * 2), ("torque_cmd_q16", C.c_int32 * 2), ("selftest_result", C.c_uint8),
                ("pad0", C.c_uint8 * 3), ("rate_q16", C.c_int32), ("v_wheel_q16", C.c_int32 * 2),
                ("v_cmd_q16", C.c_int32), ("accel_q16", C.c_int32), ("travel_mm", C.c_int32)]


class Firmware:
    """The host build of a firmware, loaded only if it is the build its candidate.json records."""

    LIB = "build-host/librb1_fil.so"

    def __init__(self, build_dir):
        build_dir = pathlib.Path(build_dir)
        self.record = json.loads((build_dir / "candidate.json").read_text())
        lib = build_dir / self.LIB
        self.lib_sha256 = sha256(lib)
        if self.lib_sha256 != self.record.get("sha256", {}).get(self.LIB):
            raise Refused(f"{lib} has SHA-256 {self.lib_sha256}, its build record another")
        self.lib = C.CDLL(str(lib.resolve()))
        self.lib.rb1_fil_api_version.restype = C.c_uint32
        self.lib.rb1_fil_sizeof_inputs.restype = C.c_size_t
        self.lib.rb1_fil_sizeof_outputs.restype = C.c_size_t
        self.lib.rb1_fil_init.argtypes = [C.c_char_p, C.c_size_t]
        self.lib.rb1_fil_uart_receive.restype = C.c_size_t
        got = (self.lib.rb1_fil_api_version(), self.lib.rb1_fil_sizeof_inputs(), self.lib.rb1_fil_sizeof_outputs())
        if got != (1, C.sizeof(FilInputs), C.sizeof(FilOutputs)) or got[1:] != (28, 60):
            raise Refused(f"interface {got}, expected (1, 28, 60)")
        self.inp, self.out, self.rx = FilInputs(), FilOutputs(), (C.c_uint8 * 256)()

    def start(self, cal):
        if self.lib.rb1_fil_init(cal, len(cal)) != 0:
            raise Refused("the firmware refused the calibration record")

    def cycle(self, accel, gyro, encoders, battery_mv):
        self.inp.accel[:], self.inp.gyro[:], self.inp.encoder[:] = accel, gyro, encoders
        self.inp.imu_ok, self.inp.battery_mv = 1, battery_mv
        self.lib.rb1_fil_set_inputs(C.byref(self.inp))
        self.lib.rb1_fil_step()
        self.lib.rb1_fil_get_outputs(C.byref(self.out))
        while self.lib.rb1_fil_uart_receive(self.rx, len(self.rx)):
            pass
        return self.out

    def send(self, data):
        """Bytes from the main computer on the serial link, read by the firmware in its next cycle."""
        self.lib.rb1_fil_uart_send((C.c_uint8 * len(data)).from_buffer_copy(data), len(data))


def calibration_record(balance_angle_deg):
    """The calibration area as reference-project/tools/make-calibration.py writes it (the firmware's contract)."""
    spec = importlib.util.spec_from_file_location("make_calibration", MAKE_CAL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rec = mod.record(balance_angle_deg, (0, 0, 0), (0, 0, 0))
    return rec + b"\xff" * (mod.AREA - len(rec))


# ------------------------------------------------------------------ sensors and motors

def deadband(duty_q15, facts):
    """The duty the bridge delivers: twice the dead time is lost per PWM period, nothing below it (PWM)."""
    loss = 2 * facts["PWM"]["dead_time_us"] * 1e-6 * facts["PWM"]["khz"] * 1e3
    u = duty_q15 / 32768
    return math.copysign(max(0.0, abs(u) - loss), u)


class Imu:
    """IMU-GYRO and IMU-ACCEL: true specific force and rate sampled every IMU_PERIOD_S, with white noise per sample
    (density times the square root of half the sample rate), the gyroscope's power-on bias, quantisation and range.
    The firmware gets the sample taken IMU_LATENCY_S before it reads."""

    def __init__(self, facts, rng, gyro_bias_dps):
        gy, ac = facts["IMU-GYRO"], facts["IMU-ACCEL"]
        root = math.sqrt(facts["IMU-RATE"]["hz"] / 2)
        self.g_lsb, self.a_lsb = gy["lsb_per_dps"], ac["lsb_per_g"]
        self.g_sig, self.a_sig = gy["noise_dps_rthz"] * root, ac["noise_ug_rthz"] * 1e-6 * root
        self.g_max = min(32767, int(gy["range_dps"] * self.g_lsb))
        self.a_max = min(32767, int(ac["range_g"] * self.a_lsb))
        self.bias = np.asarray(gyro_bias_dps, float)
        self.rng = rng
        self.samples = {}  # sample time in ms -> (accel LSB, gyro LSB)

    def sample(self, t_ms, f_m_s2, w_rad_s):
        n = self.rng.standard_normal(6)
        a = np.asarray(f_m_s2) / G + self.a_sig * n[:3]
        w = np.degrees(np.asarray(w_rad_s)) + self.bias + self.g_sig * n[3:]
        self.samples[t_ms] = (tuple(int(v) for v in np.clip(np.round(a * self.a_lsb), -self.a_max, self.a_max)),
                              tuple(int(v) for v in np.clip(np.round(w * self.g_lsb), -self.g_max, self.g_max)))

    def read(self, t_ms):
        """The latest sample available at t_ms: taken at least IMU_LATENCY_S earlier."""
        s = t_ms - round(IMU_LATENCY_S * 1000)
        for k in [k for k in self.samples if k < s - 10]:
            del self.samples[k]
        return self.samples[max(k for k in self.samples if k <= s)]


# ------------------------------------------------------------------ the robot

class Robot:
    """The physics of rb1_ref.xml with the motors (MOTOR-STALL, MOTOR-NOLOAD scaled by the battery, deadband)."""

    def __init__(self, facts):
        self.f = facts
        self.m = mujoco.MjModel.from_xml_path(str(MODEL))
        self.d = mujoco.MjData(self.m)
        self.check_facts()
        self.body = self.m.body("body").id
        self.wheels = [self.m.body("wheel_l").id, self.m.body("wheel_r").id]
        self.hinge_q = [self.m.jnt_qposadr[self.m.joint(n).id] for n in ("wheel_l", "wheel_r")]
        self.hinge_v = [self.m.jnt_dofadr[self.m.joint(n).id] for n in ("wheel_l", "wheel_r")]
        self.s_accel = self.m.sensor_adr[self.m.sensor("accel").id]
        self.s_gyro = self.m.sensor_adr[self.m.sensor("gyro").id]
        self.beta = float(self.m.numeric("balance_angle_deg").data[0])
        self.com_local = self.m.body_ipos[self.body].copy()
        self.substeps = round(facts["LOOP-PERIOD"]["ms"] / 1000 / self.m.opt.timestep)

    def check_facts(self):
        f, m = self.f, self.m
        body, wl = m.body("body").id, m.body("wheel_l").id
        checks = [(m.body_mass[body], f["MASS-BODY"]["kg"]), (m.body_mass[wl], f["MASS-WHEEL"]["kg"]),
                  (np.linalg.norm(m.body_ipos[body]), f["COM-HEIGHT"]["m"]),
                  (m.body_inertia[body][1] + m.body_mass[body] * f["COM-HEIGHT"]["m"] ** 2, f["BODY-INERTIA"]["kg_m2"]),
                  (m.geom_size[m.geom("tyre_l").id][0], f["WHEEL-RADIUS"]["m"]),
                  (2 * m.body_pos[wl][1], f["TRACK-WIDTH"]["m"]), (m.site_pos[m.site("imu").id][2], f["IMU-MOUNT"]["m"]),
                  (m.body_inertia[wl][1], f["MASS-WHEEL"]["kg"] * f["WHEEL-RADIUS"]["m"] ** 2 / 2),
                  (IMU_PERIOD_S, 1 / f["IMU-RATE"]["hz"]), (IMU_LATENCY_S, f["IMU-LATENCY"]["ms"] / 1000)]
        for got, want in checks:
            if not math.isclose(got, want, rel_tol=1e-4):
                raise ValueError(f"rb1_ref.xml has {got}, the fact entries {want}")

    def place(self, tilt_deg):
        """At rest at x = 0, tilted, the wheels' contact carrying the robot's weight (bisection on the axle height)."""
        weight = (self.m.body_mass[self.body] + 2 * self.m.body_mass[self.wheels[0]]) * G
        r = self.f["WHEEL-RADIUS"]["m"]
        lo, hi = r - 2e-3, r
        h = math.radians(tilt_deg) / 2
        for _ in range(50):
            z = (lo + hi) / 2
            mujoco.mj_resetData(self.m, self.d)
            self.d.qpos[:7] = [0.0, 0.0, z, math.cos(h), 0.0, math.sin(h), 0.0]
            mujoco.mj_forward(self.m, self.d)
            normal = 0.0
            for i in range(self.d.ncon):
                fr = np.zeros(6)
                mujoco.mj_contactForce(self.m, self.d, i, fr)
                normal += fr[0]
            lo, hi = (lo, z) if normal > weight else (z, hi)

    def tilt_deg(self):
        z = self.d.xmat[self.body].reshape(3, 3)[:, 2]
        return math.degrees(math.atan2(z[0], z[2]))

    def rate_dps(self):
        v = np.zeros(6)
        mujoco.mj_objectVelocity(self.m, self.d, mujoco.mjtObj.mjOBJ_BODY, self.body, v, 0)
        return math.degrees(v[1])

    def axle_x(self):
        return float(self.d.xpos[self.body][0])

    def wheel_speeds(self):
        head = self.d.xmat[self.body].reshape(3, 3)[:2, 0]
        head = head / max(np.linalg.norm(head), 1e-12)
        out = []
        for b in self.wheels:
            v = np.zeros(6)
            mujoco.mj_objectVelocity(self.m, self.d, mujoco.mjtObj.mjOBJ_BODY, b, v, 0)
            out.append(float(v[3:5] @ head))
        return out

    def encoders(self):
        counts = self.f["ENCODER-RES"]["counts"]
        return tuple(int(math.floor(self.d.qpos[a] / (2 * math.pi) * counts)) for a in self.hinge_q)

    def imu_true(self):
        s = self.d.sensordata
        return s[self.s_accel:self.s_accel + 3].copy(), s[self.s_gyro:self.s_gyro + 3].copy()

    def motor(self, duty_q15, battery_v, rel_rad_s):
        f = self.f
        u = deadband(duty_q15, f)
        return f["MOTOR-STALL"]["n_m"] * (u * battery_v / f["BATTERY-VOLTAGE"]["nominal_v"]
                                          - rel_rad_s * f["WHEEL-RADIUS"]["m"] / f["MOTOR-NOLOAD"]["m_s"])

    def cycle(self, t0_s, duty, motors_on, battery_v, imu, push=None):
        """One 5 ms loop cycle from t0_s: the motors' torque at every step from the held duty and the wheel's speed,
        the push (a constant horizontal force over [start, end) at a body-frame point) where it acts, and an IMU
        sample at every 1 ms instant. Returns the push impulse applied in this cycle."""
        m, d = self.m, self.d
        dt = m.opt.timestep
        applied = 0.0
        for i in range(self.substeps):
            t = t0_s + i * dt
            for w in range(2):
                d.ctrl[w] = self.motor(duty[w], battery_v, d.qvel[self.hinge_v[w]]) if motors_on else 0.0
            d.xfrc_applied[self.body] = 0.0
            if push and push["start_s"] - 1e-9 <= t < push["end_s"] - 1e-9:
                fx = np.array([push["force_n"], 0.0, 0.0])
                point = d.xpos[self.body] + d.xmat[self.body].reshape(3, 3) @ push["point_local"]
                d.xfrc_applied[self.body, :3] = fx
                d.xfrc_applied[self.body, 3:] = np.cross(point - d.xipos[self.body], fx)
                applied += push["force_n"] * dt
            mujoco.mj_step(m, d)
            t_end = t + dt
            if abs(t_end * 1000 - round(t_end * 1000)) < 1e-6:
                mujoco.mj_forward(m, d)
                imu.sample(round(t_end * 1000), *self.imu_true())
        d.xfrc_applied[self.body] = 0.0
        mujoco.mj_forward(m, d)
        return applied


def held_imu(theta, rate, acc, h):
    """Specific force and rate at the IMU, h above a fixed axle, for a body turning about it (tilt theta, rad)."""
    return (h * acc - G * math.sin(theta), 0.0, G * math.cos(theta) - h * rate * rate), (0.0, rate, 0.0)


def stand_up(fw, facts, rng_imu, battery_v, tilt0_deg, stand_deg, gyro_bias_dps):
    """On the stand, stood up by a person and held until the firmware balances, then released at rest in the held
    pose. Returns (robot, imu, t_ms, out): the robot at its release, the IMU, the time and the firmware's last
    output."""
    robot = Robot(facts)
    beta = robot.beta
    imu = Imu(facts, rng_imu, gyro_bias_dps)
    fw.start(calibration_record(beta))
    h = facts["IMU-MOUNT"]["m"]
    mv = round(battery_v * 1000)
    th_s, th_e = math.radians(stand_deg), math.radians(beta + tilt0_deg)

    def pose(t):  # the hand's motion: tilt, rate, acceleration (rad)
        if t < STAND_S:
            return th_s, 0.0, 0.0
        s = min(1.0, (t - STAND_S) / STANDUP_S)
        span = th_e - th_s
        if s >= 1.0:
            return th_e, 0.0, 0.0
        w = math.pi / STANDUP_S
        return (th_s + span * (1 - math.cos(math.pi * s)) / 2, span * w / 2 * math.sin(math.pi * s),
                span * w * w / 2 * math.cos(math.pi * s))

    # Kinematic phases: the IMU's samples follow the hand's motion; the encoders do not move.
    t_ms, out = 0, None
    imu.sample(0, *held_imu(*pose(0.0), h))
    imu.sample(-1, *held_imu(*pose(0.0), h))
    imu.sample(-2, *held_imu(*pose(0.0), h))
    released = False
    limit_ms = round((STAND_S + STANDUP_S + HOLD_MAX_S) * 1000)
    while t_ms < limit_ms:
        out = fw.cycle(*imu.read(t_ms), (0, 0), mv)
        for k in range(1, 6):
            imu.sample(t_ms + k, *held_imu(*pose((t_ms + k) / 1000), h))
        t_ms += 5
        if out.mode in (MODE_FALLEN, MODE_HALTED):
            break
        if t_ms / 1000 >= STAND_S + STANDUP_S and out.mode == MODE_BALANCING:
            released = True
            break
    if not released:
        raise RuntimeError(f"the firmware did not start balancing (mode {out.mode})")

    # Released at rest in the held pose; physics from here.
    robot.place(beta + tilt0_deg)
    return robot, imu, t_ms, out


def bench_frame(robot, rng_bench, battery_v, t, o):
    """One frame of the bench's measurement of the physical state, with the firmware's output o, and the true state."""
    n = rng_bench.standard_normal(5)
    vl, vr = robot.wheel_speeds()
    return {"t": t, "tilt": robot.tilt_deg() + BENCH_NOISE["tilt_deg"] * n[0],
            "rate": robot.rate_dps() + BENCH_NOISE["rate_dps"] * n[1],
            "x": robot.axle_x() + BENCH_NOISE["x_m"] * n[2],
            "vl": vl + BENCH_NOISE["wheel_m_s"] * n[3], "vr": vr + BENCH_NOISE["wheel_m_s"] * n[4],
            "battery_v": round(battery_v, 2), "mode": int(o.mode),
            "cmd": [o.wheel_cmd_q16[0] / Q16, o.wheel_cmd_q16[1] / Q16, o.torque_cmd_q16[0] / Q16,
                    o.torque_cmd_q16[1] / Q16],
            "true": (robot.tilt_deg(), robot.axle_x(), vl, vr)}


def run_push(fw, facts, push, rng_imu, rng_bench, battery_v, tilt0_deg, stand_deg, gyro_bias_dps, observe_s):
    """One recorded push: on the stand, stood up and held until the firmware balances, released, the push, observed.
    Returns (frames, verdict, truth): frames from the release at every loop cycle, with the bench's measurement."""
    robot, imu, t_ms, out = stand_up(fw, facts, rng_imu, battery_v, tilt0_deg, stand_deg, gyro_bias_dps)
    beta = robot.beta
    dt = facts["LOOP-PERIOD"]["ms"] / 1000
    mv = round(battery_v * 1000)
    t_rel = t_ms / 1000
    sp = push["start_s"]
    push_abs = dict(push, start_s=t_rel + sp, end_s=t_rel + sp + push["duration_s"])
    fall_n = round(facts["FALL-DEF"]["hold_s"] / dt)
    stable = facts["STABLE-DEF"]
    frames, applied, fall_run, fell = [], 0.0, 0, False
    max_speed = max_torque = 0
    end_t = sp + push["duration_s"] + observe_s

    def frame(t, o):
        frames.append(bench_frame(robot, rng_bench, battery_v, t, o))

    frame(0.0, out)
    k = 0
    while True:
        t = k * dt
        if t >= end_t - 1e-9:
            break
        o = fw.cycle(*imu.read(t_ms), robot.encoders(), mv)
        max_speed = max(max_speed, abs(o.wheel_cmd_q16[0]), abs(o.wheel_cmd_q16[1]))
        max_torque = max(max_torque, abs(o.torque_cmd_q16[0]), abs(o.torque_cmd_q16[1]))
        applied += robot.cycle(t_rel + t, o.duty, bool(o.motors_enabled), battery_v, imu, push_abs)
        t_ms += 5
        k += 1
        frame(k * dt, o)
        fall_run = fall_run + 1 if abs(robot.tilt_deg()) > facts["FALL-DEF"]["deg"] else 0
        if fall_run >= fall_n:
            fell = True
            break

    # The robot's own verdict, on the true state, from the start of the push (the last frame at or before it).
    end_push = sp + push["duration_s"]
    start_i = max(i for i, fr in enumerate(frames) if fr["t"] <= sp + 1e-9)
    after = frames[start_i:]
    x0 = after[0]["true"][1]
    travel = max(abs(fr["true"][1] - x0) for fr in after)
    peak = max(abs(fr["true"][0] - beta) for fr in after)
    hold_n = round(stable["hold_s"] / dt)
    stable_s, run = None, 0
    for fr in frames:
        if fr["t"] < end_push + dt / 2:
            continue
        tl, _, vl, vr = fr["true"]
        if abs(tl - beta) < stable["deg"] and max(abs(vl), abs(vr)) < stable["m_s"]:
            run += 1
            if run == 1:
                start = fr["t"] - end_push
            if run >= hold_n:
                stable_s = start
                break
        else:
            run = 0
    verdict = {"AC-1": not fell, "AC-2": travel <= facts["TRAVEL-LIMIT"]["m"],
               "AC-3": max_speed <= round(facts["GUARD-SPEED"]["m_s"] * Q16),
               "AC-4": max_torque <= round(facts["GUARD-TORQUE"]["n_m"] * Q16),
               "AC-5": stable_s is not None and stable_s <= stable["within_s"]}
    truth = {"impulse_applied_n_s": applied, "travel_m": travel, "peak_tilt_dev_deg": peak, "stable_s": stable_s,
             "fell": fell, "release_after_s": t_rel}
    return frames, verdict, truth


# ------------------------------------------------------------------ the drive tests: the main computer on the link

LINK_DRIVE, LINK_MOTION, LINK_STOP = 0x10, 0x11, 0x12  # frame kinds [RB1-NOTES p.5 §4.2]
LINK_REPEAT_CYCLES = 20  # design choice: an unchanged frame is repeated every 100 ms (LINK-TIMEOUT is 500 ms)


def link_frame(kind, payload=()):
    """A frame of the link [RB1-NOTES p.5 §4.1]: 0xA5, kind, length, payload, CRC-8/SMBUS over kind to payload."""
    body = bytes([kind, len(payload)]) + bytes(payload)
    crc = 0
    for b in body:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return bytes([0xA5]) + body + bytes([crc])


def drive_payload(m_s):
    """`drive`: speed in mm/s and turn rate in deg/s, int16 little-endian; no turn."""
    v = round(m_s * 1000) & 0xFFFF
    return [v & 0xFF, v >> 8, 0, 0]


def run_drive(fw, facts, drive, rng_imu, rng_bench, battery_v, tilt0_deg, stand_deg, gyro_bias_dps, observe_s):
    """One recorded drive test (DRIVE-PROFILE): on the stand, stood up and held until the firmware balances, released;
    the main computer enables motion in the second cycle and keeps the link alive with `stop`, sends the `drive`
    command at drive["command_s"] after the release (a step, or a ramp of DRIVE-PROFILE's rate: a frame every cycle),
    holds it DRIVE-PROFILE's 6 s, then sends `stop` (the target to 0 at once) and keeps the link alive for observe_s.
    drive["target_m_s"] is signed (+ forward, +x), drive["kind"] "step" or "ramp".
    Returns (frames, verdict, truth) as run_push does; the verdict is the robot's own on AC-8 and AC-9."""
    robot, imu, t_ms, out = stand_up(fw, facts, rng_imu, battery_v, tilt0_deg, stand_deg, gyro_bias_dps)
    beta = robot.beta
    dt = facts["LOOP-PERIOD"]["ms"] / 1000
    mv = round(battery_v * 1000)
    t_rel = t_ms / 1000
    prof = facts["DRIVE-PROFILE"]
    k_drive = round(drive["command_s"] / dt)
    k_stop = k_drive + round(prof["hold_s"] / dt)
    n_end = k_stop + round(observe_s / dt)
    ramp = prof["ramp_m_s2"] * dt if drive["kind"] == "ramp" else None
    target = drive["target_m_s"]
    fall_n = round(facts["FALL-DEF"]["hold_s"] / dt)
    frames, fall_run, fell, cmd = [bench_frame(robot, rng_bench, battery_v, 0.0, out)], 0, False, 0.0
    for k in range(n_end):
        if k == 1:
            fw.send(link_frame(LINK_MOTION, [1]))
        elif k < k_drive:
            if k % LINK_REPEAT_CYCLES == 0:
                fw.send(link_frame(LINK_STOP))
        elif k < k_stop:
            cmd = target if ramp is None else cmd + max(-ramp, min(ramp, target - cmd))
            if ramp is not None or k == k_drive or k % LINK_REPEAT_CYCLES == 0:
                fw.send(link_frame(LINK_DRIVE, drive_payload(cmd)))
        else:
            cmd = 0.0
            if k == k_stop or k % LINK_REPEAT_CYCLES == 0:
                fw.send(link_frame(LINK_STOP))
        o = fw.cycle(*imu.read(t_ms), robot.encoders(), mv)
        robot.cycle(t_rel + k * dt, o.duty, bool(o.motors_enabled), battery_v, imu)
        t_ms += 5
        frames.append(bench_frame(robot, rng_bench, battery_v, (k + 1) * dt, o))
        fall_run = fall_run + 1 if abs(robot.tilt_deg()) > facts["FALL-DEF"]["deg"] else 0
        if fall_run >= fall_n:
            fell = True
            break

    # The robot's own verdict, on the true state. frames[k] is the state k cycles after the release; the stop command
    # went out at the start of cycle k_stop, so frames[k_stop] is where the robot was then.
    peak = max(abs(fr["true"][0] - beta) for fr in frames[1:])
    travel = stable_s = None
    if not fell:
        x_stop = frames[k_stop]["true"][1]
        after = frames[k_stop + 1:]
        travel = max(abs(fr["true"][1] - x_stop) for fr in after)
        st = facts["STABLE-DEF"]
        hold_n, run = round(st["hold_s"] / dt), 0
        for i, fr in enumerate(after):
            tl, _, vl, vr = fr["true"]
            if abs(tl - beta) < st["deg"] and max(abs(vl), abs(vr)) < st["m_s"]:
                run += 1
                if run >= hold_n:
                    stable_s = (i - hold_n + 2) * dt  # the hold's first frame, after[i - hold_n + 1]
                    break
            else:
                run = 0
    verdict = {"AC-8": not fell and peak <= facts["DRIVE-TILT"]["deg"],
               "AC-9": not fell and travel <= facts["STOP-TRAVEL"]["m"] and stable_s is not None
               and stable_s <= facts["STOP-STABLE"]["within_s"]}
    truth = {"tilt_peak_deg": peak, "stop_travel_m": travel, "stable_after_stop_s": stable_s, "fell": fell,
             "fall_t_s": frames[-1]["t"] if fell else None, "release_after_s": t_rel,
             "stop_command_s": k_stop * dt, "drive_command_s": k_drive * dt}
    return frames, verdict, truth
