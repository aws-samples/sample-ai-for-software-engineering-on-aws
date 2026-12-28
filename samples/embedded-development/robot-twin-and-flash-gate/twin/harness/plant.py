# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""RB-1's physics for the twin: the MuJoCo model of ../model/rb1.xml, the motors, the encoders and the IMU.

Every parameter here comes from a fact entry (../../knowledge/facts/, read at run time, never copied) or the model,
or is marked as a design choice. The twin judges by these physical quantities, not by the firmware's estimates.
"""
import collections
import math
import pathlib

import mujoco
import numpy as np
import yaml

SAMPLE = pathlib.Path(__file__).resolve().parents[2]
FACTS_DIR = SAMPLE / "knowledge" / "facts"
MODEL = SAMPLE / "twin" / "model" / "rb1.xml"
G = 9.81  # m/s^2, the model's gravity and the unit of the accelerometer's g


def load_facts(facts_dir=FACTS_DIR):
    """Fact id -> its values, from every file of the fact entries."""
    out = {}
    for path in sorted(pathlib.Path(facts_dir).glob("*.yaml")):
        for f in yaml.safe_load(path.read_text(encoding="utf-8"))["facts"]:
            out[f["id"]] = f.get("values") or {}
    return out


class Imu:
    """The six-axis IMU of [RB1-NOTES p.3 §2.3]: true signals plus noise and bias, quantised to the LSB of IMU-GYRO
    and IMU-ACCEL and limited to their ranges.

    Noise: the firmware reads the latest sample of an IMU running at IMU-RATE (1000 Hz). A white noise of density n
    seen through the sample rate's Nyquist band has a standard deviation per sample of n * sqrt(rate / 2) (design
    choice: no extra filter in the IMU). That is 0.007 * sqrt(500) = 0.157 deg/s (2.6 LSB) for the gyroscope and
    150e-6 * sqrt(500) = 3.35e-3 g (13.7 LSB) for the accelerometer. Bias: each seed draws the gyroscope's power-on
    bias per axis uniformly within +-bias_dps of IMU-GYRO; IMU-ACCEL gives no bias, so the accelerometer has none.
    Samples are independent from one 5 ms read to the next. The IMU's latency (IMU-LATENCY) is in the true signals
    it is given: Plant.imu_true() returns the motion of two samples before."""

    def __init__(self, facts, rng):
        gy, ac = facts["IMU-GYRO"], facts["IMU-ACCEL"]
        half_band = math.sqrt(facts["IMU-RATE"]["hz"] / 2)
        self.gyro_lsb, self.accel_lsb = gy["lsb_per_dps"], ac["lsb_per_g"]
        self.gyro_lim = min(gy["range_dps"] * self.gyro_lsb, 32767)
        self.accel_lim = min(ac["range_g"] * self.accel_lsb, 32767)
        self.gyro_sigma_dps = gy["noise_dps_rthz"] * half_band
        self.accel_sigma_g = ac["noise_ug_rthz"] * 1e-6 * half_band
        self.gyro_bias_dps = rng.uniform(-gy["bias_dps"], gy["bias_dps"], 3)
        self.rng = rng

    def read(self, specific_force_m_s2, rate_rad_s):
        """Raw (accel, gyro) LSB triples for the true specific force (m/s^2) and rate (rad/s) in the IMU's axes."""
        noise = self.rng.standard_normal(6)
        g = np.asarray(specific_force_m_s2) / G + noise[:3] * self.accel_sigma_g
        w = np.degrees(rate_rad_s) + self.gyro_bias_dps + noise[3:] * self.gyro_sigma_dps
        accel = np.clip(np.rint(g * self.accel_lsb), -self.accel_lim, self.accel_lim).astype(int)
        gyro = np.clip(np.rint(w * self.gyro_lsb), -self.gyro_lim, self.gyro_lim).astype(int)
        return tuple(int(v) for v in accel), tuple(int(v) for v in gyro)


class Plant:
    """RB-1 in MuJoCo, stepped one 5 ms loop cycle at a time."""

    def __init__(self, facts, model_path=MODEL):
        self.facts = facts
        self.m = mujoco.MjModel.from_xml_path(str(model_path))
        self.d = mujoco.MjData(self.m)
        self.substeps = round(facts["LOOP-PERIOD"]["ms"] / 1000 / self.m.opt.timestep)
        if not math.isclose(self.substeps * self.m.opt.timestep, facts["LOOP-PERIOD"]["ms"] / 1000):
            raise ValueError("the physics step must divide LOOP-PERIOD")
        self.r = facts["WHEEL-RADIUS"]["m"]
        self.stall = facts["MOTOR-STALL"]["n_m"]
        self.noload = facts["MOTOR-NOLOAD"]["m_s"]
        self.v_nominal = facts["BATTERY-VOLTAGE"]["nominal_v"]
        self.counts = facts["ENCODER-RES"]["counts"]
        pwm = facts["PWM"]
        self.deadband = 2 * pwm["dead_time_us"] * 1e-6 * pwm["khz"] * 1e3  # fraction of duty lost, bridge_duty
        self.balance_angle_deg = float(self.m.numeric("balance_angle_deg").data[0])
        self.body = self.m.body("body").id
        self.wheels = [self.m.body("wheel_l").id, self.m.body("wheel_r").id]
        self.hinge_q = [self.m.jnt_qposadr[self.m.joint(n).id] for n in ("wheel_l", "wheel_r")]
        self.hinge_v = [self.m.jnt_dofadr[self.m.joint(n).id] for n in ("wheel_l", "wheel_r")]
        self.push_site = self.m.site("push").id
        self.accel_adr = self.m.sensor_adr[self.m.sensor("accel").id]
        self.gyro_adr = self.m.sensor_adr[self.m.sensor("gyro").id]
        # IMU-LATENCY, in samples at IMU-RATE, from the model (model/rb1.xml). The physics step is the IMU's sample
        # period, so the IMU's true signal of each step is kept and imu_true() returns the one imu_delay steps back.
        if not math.isclose(self.m.opt.timestep * facts["IMU-RATE"]["hz"], 1.0):
            raise ValueError("the physics step must be the IMU's sample period (IMU-RATE)")
        self.imu_delay = int(self.m.numeric("imu_latency_samples").data[0])
        self.imu_latency_s = self.imu_delay * self.m.opt.timestep
        self._imu_past = collections.deque(maxlen=max(self.imu_delay, 1))
        self.hold_eq = self.m.equality("hold_axle").id
        self.torque = [0.0, 0.0]

    def set_pose(self, tilt_deg, x=0.0, hold_axle=False):
        """At rest, axle at x, body tilted by tilt_deg, wheel angles 0, the wheels resting on the floor: the axle's
        height is where the soft contact carries the robot's weight (about 0.09 mm below WHEEL-RADIUS), found by
        bisection, so the robot neither drops nor bounces at the start."""
        mujoco.mj_resetData(self.m, self.d)
        h = math.radians(tilt_deg) / 2
        self.d.eq_active[self.hold_eq] = 0
        lo, hi = self.r - 1e-3, self.r
        for _ in range(40):
            z = (lo + hi) / 2
            self.d.qpos[:7] = [x, 0.0, z, math.cos(h), 0.0, math.sin(h), 0.0]
            mujoco.mj_forward(self.m, self.d)
            lo, hi = (z, hi) if self.d.qacc[2] > 0 else (lo, z)
        if hold_axle:
            # A connect constraint holds body1's anchor at the point it has in body2's (the world's) frame; put that
            # point where the axle is now.
            self.d.eq_active[self.hold_eq] = 1
            self.m.eq_data[self.hold_eq, 3:6] = self.d.xpos[self.body]
        mujoco.mj_forward(self.m, self.d)
        # Held still in this pose until now, so the IMU's last samples are of this pose at rest.
        self._imu_past.clear()
        self._imu_past.extend([self._imu_now()] * self.imu_delay)

    # --- Physical quantities, from the state after the last call to step() or set_pose() ---
    def tilt_deg(self):
        bz = self.d.xmat[self.body].reshape(3, 3)[:, 2]
        return math.degrees(math.atan2(bz[0], bz[2]))

    def rate_dps(self):
        return math.degrees(self.d.sensordata[self.gyro_adr + 1])

    def axle_x(self):
        return float(self.d.xpos[self.body][0])

    def wheel_speeds(self):
        """Speed of each wheel centre over the floor along the body's heading, m/s (left, right)."""
        heading = self.d.xmat[self.body].reshape(3, 3)[:, 0]
        heading = heading[:2] / max(np.linalg.norm(heading[:2]), 1e-9)
        v6 = np.zeros(6)
        out = []
        for b in self.wheels:
            mujoco.mj_objectVelocity(self.m, self.d, mujoco.mjtObj.mjOBJ_BODY, b, v6, 0)
            out.append(float(v6[3:5] @ heading))
        return out

    def _imu_now(self):
        s = self.d.sensordata
        return s[self.accel_adr:self.accel_adr + 3].copy(), s[self.gyro_adr:self.gyro_adr + 3].copy()

    def imu_true(self):
        """Specific force (m/s^2) and rate (rad/s) at the IMU, in its axes, as the IMU outputs them now: the motion
        imu_delay physics steps (IMU-LATENCY) before the current state."""
        if not self.imu_delay:
            return self._imu_now()
        a, w = self._imu_past[-self.imu_delay]
        return a.copy(), w.copy()

    def encoders(self):
        """Cumulative counts, left and right: the wheel's angle relative to the body, ENCODER-RES per turn."""
        return tuple(math.floor(self.d.qpos[a] / (2 * math.pi) * self.counts) for a in self.hinge_q)

    def bridge_duty(self, duty_q15):
        """The duty the H-bridge delivers for the commanded one (Q1.15, 32768 is full duty), as a fraction. The PWM
        fact [RB1-NOTES p.3 §2.1] gives the driver's dead time, 1 us, and the PWM frequency, 20 kHz. Each PWM period
        has two switching edges, and at each the bridge drives nothing for the dead time, so a switching bridge
        loses 2 x 1 us x 20 kHz = 4 % of duty, and a duty below that drives nothing (self.deadband). At full duty
        the bridge does not switch and loses nothing, so MOTOR-STALL and MOTOR-CURVE still hold there. Derived from
        the fact entry alone, not fitted to any recording.
        shortcut: the loss is a fixed duty offset with the duty's sign; in a real bridge the sign of the motor's
        current decides it, which matters only when the current reverses within a cycle."""
        u = duty_q15 / 32768
        if abs(u) >= 1.0:
            return u
        return math.copysign(max(0.0, abs(u) - self.deadband), u)

    def motor_torque(self, duty_q15, battery_v, rel_speed_m_s):
        """Torque at the wheel, N*m, from the duty in Q1.15 (32768 is full duty, rb1_fil_outputs_t.duty). The
        torque-speed line of [RB1-NOTES p.3 §2.2]: MOTOR-STALL at standstill and none at MOTOR-NOLOAD for full duty
        at the nominal voltage, both scaled by the battery voltage, so tau = stall (u V / V_nominal - v / v_noload)
        with u the duty the bridge delivers (bridge_duty) and v the wheel's speed relative to the body at the tyre.
        Without the deadband this is the line the firmware inverts (reference-project/src/controller.c, to_duty)."""
        u = self.bridge_duty(duty_q15)
        return self.stall * (u * battery_v / self.v_nominal - rel_speed_m_s / self.noload)

    def step(self, duty, motors_on, battery_v, force_x=0.0):
        """One 5 ms loop cycle: the duty held for the whole cycle, the torque updated every physics step with the
        wheel's speed (its back-EMF), and a horizontal force force_x (N, +x forward) at the push point. Returns
        the mean motor torque per wheel over the cycle. Afterwards the state is the one at the end of the cycle,
        evaluated with this cycle's force still acting. The IMU's sample of each physics step is the state at that
        step's start with that step's force and torque (MuJoCo's sensors of mj_step2, before it integrates), so
        imu_true() at the end of a cycle of the push, the motion IMU-LATENCY earlier, reads the push, as a real IMU
        does (tests/test_model.py, ImuSeesThePush, ImuLatency)."""
        d, m = self.d, self.m
        sums = [0.0, 0.0]
        for _ in range(self.substeps):
            mujoco.mj_step1(m, d)
            for w in range(2):
                tq = self.motor_torque(duty[w], battery_v, d.qvel[self.hinge_v[w]] * self.r) if motors_on else 0.0
                d.ctrl[w] = tq
                sums[w] += tq
            d.xfrc_applied[self.body] = 0.0
            if force_x:
                f = np.array([force_x, 0.0, 0.0])
                d.xfrc_applied[self.body, :3] = f
                d.xfrc_applied[self.body, 3:] = np.cross(d.site_xpos[self.push_site] - d.xipos[self.body], f)
            mujoco.mj_step2(m, d)
            self._imu_past.append(self._imu_now())
        mujoco.mj_forward(m, d)
        d.xfrc_applied[self.body] = 0.0
        self.torque = [s / self.substeps for s in sums]
        return self.torque


def tilt_time_constant(plant, hold_axle, start_deg=0.2, until_deg=2.0):
    """The physical self-check of [RB1-NOTES p.2 §1.3]: released at rest start_deg from the balance angle with the
    motors off (no torque), the tilt from the balance angle grows as start cosh(t / tau) while it is small. Returns
    tau in s from the first loop cycle at which it passes until_deg: tau = t / acosh(tilt / start). The notes'
    figures are for the values of §1.2 alone, so the check runs with the wheel hinges' friction (identified from the
    stand characterisation, model/rb1.xml) set to zero on this plant."""
    plant.m.dof_frictionloss[plant.hinge_v] = 0.0
    b = plant.balance_angle_deg
    plant.set_pose(b + start_deg, hold_axle=hold_axle)
    t, dt = 0.0, plant.substeps * plant.m.opt.timestep
    while plant.tilt_deg() - b < until_deg:
        plant.step((0, 0), False, plant.v_nominal)
        t += dt
        if t > 2.0:
            raise RuntimeError("the tilt did not grow")
    return t / math.acosh((plant.tilt_deg() - b) / start_deg)
