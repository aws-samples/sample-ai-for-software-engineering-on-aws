# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The model against the fact entries, and the physical self-check of [RB1-NOTES p.2 §1.3]."""
import math
import pathlib
import re
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

import mujoco
import numpy as np
import yaml

import support  # noqa: F401  (puts the harness on the path)

import plant
import push

F = plant.load_facts()
# Tolerance of the time-constant check, a design choice: the notes say "about" 66 and 110 ms, which a planar
# inverted pendulum with the §1.2 values and uniform-disc wheels gives as 65.9 and 109.1 ms; 5 % covers both the
# rounding in the notes and the soft contact.
TAU_TOL = 0.05


class ModelMatchesFacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = plant.Plant(F)

    def test_masses_and_geometry(self):
        m = self.p.m
        body, wl, wr = (m.body(n) for n in ("body", "wheel_l", "wheel_r"))
        self.assertAlmostEqual(body.mass[0], F["MASS-BODY"]["kg"])
        self.assertAlmostEqual(wl.mass[0], F["MASS-WHEEL"]["kg"])
        self.assertAlmostEqual(float(body.mass[0] + wl.mass[0] + wr.mass[0]), F["MASS-TOTAL"]["kg"])
        self.assertAlmostEqual(m.geom("tyre_l").size[0], F["WHEEL-RADIUS"]["m"])
        self.assertAlmostEqual(wl.pos[1] - wr.pos[1], F["TRACK-WIDTH"]["m"])
        com = body.ipos
        self.assertAlmostEqual(float(np.hypot(com[0], com[2])), F["COM-HEIGHT"]["m"], places=6)
        # Pitch inertia about the axle (BODY-INERTIA), from the inertia about the centre of mass.
        iyy = body.inertia[1] + body.mass[0] * (com[0] ** 2 + com[2] ** 2)
        self.assertAlmostEqual(float(iyy), F["BODY-INERTIA"]["kg_m2"], places=6)
        self.assertAlmostEqual(m.site("imu").pos[2], F["IMU-MOUNT"]["m"])
        self.assertTrue(np.allclose(m.site("push").pos - com, [0, 0, F["PUSH-POINT"]["m_above_com"]]))
        # The top of the body at BODY-HEIGHT above the floor.
        shell = m.geom("shell")
        self.assertAlmostEqual(F["WHEEL-RADIUS"]["m"] + shell.pos[2] + shell.size[2], F["BODY-HEIGHT"]["m"])

    def test_the_shell_has_the_body_depth_and_lowest_point(self):
        # BODY-DEPTH front to back (x), BODY-BOTTOM below the axle and above the floor when upright.
        shell, bottom = self.p.m.geom("shell"), F["BODY-BOTTOM"]
        self.assertAlmostEqual(2 * shell.size[0], F["BODY-DEPTH"]["m"])
        self.assertAlmostEqual(shell.pos[0], 0.0)
        self.assertAlmostEqual(shell.size[2] - shell.pos[2], bottom["m_below_axle"])
        self.assertAlmostEqual(F["WHEEL-RADIUS"]["m"] - bottom["m_below_axle"], bottom["m_above_floor"])

    def test_the_shell_touches_the_floor_about_25_degrees_either_way(self):
        # BODY-BOTTOM: tilted about 25 degrees from upright either way, the lower edge touches the floor. The box's
        # corner (half the depth, the lowest point) is at the floor where 0.030 cos t + 0.030 sin t = 0.040, 25.5 deg.
        p = self.p
        shell = p.m.geom("shell")
        corners = np.array([[sx * shell.size[0], 0.0, -shell.size[2]] for sx in (-1, 1)])

        def lowest(tilt_deg):
            p.set_pose(tilt_deg)
            g = p.d.geom("shell")
            return min(float((g.xpos + g.xmat.reshape(3, 3) @ c)[2]) for c in corners)

        for sign in (1, -1):
            with self.subTest(side=sign):
                self.assertGreater(lowest(sign * 25.0), 0.0)
                self.assertLess(lowest(sign * 26.0), 0.0)

    def test_the_centre_of_mass_is_above_the_axle_at_the_balance_angle(self):
        p = self.p
        self.assertNotEqual(p.balance_angle_deg, 0.0)
        com = p.m.body("body").ipos
        self.assertAlmostEqual(math.degrees(math.atan2(-com[0], com[2])), p.balance_angle_deg, places=4)
        p.set_pose(p.balance_angle_deg)
        self.assertLess(abs(p.d.xipos[p.body][0] - p.d.xpos[p.body][0]), 1e-7)
        p.set_pose(0.0)
        self.assertLess(p.d.xipos[p.body][0] - p.d.xpos[p.body][0], -0.002)

    def test_the_calibration_record_holds_the_models_balance_angle(self):
        cal = push.calibration(self.p.balance_angle_deg)
        self.assertEqual(len(cal), 4096)
        magic, _, length = struct.unpack_from("<IHH", cal, 0)
        (q16,) = struct.unpack_from("<i", cal, 20)
        self.assertEqual((magic, length), (0x4C434252, 28))
        self.assertEqual(q16, round(self.p.balance_angle_deg * 65536))

    def test_the_motor_line_gives_motor_curve(self):
        p, c = self.p, F["MOTOR-CURVE"]
        v_nom = F["BATTERY-VOLTAGE"]["nominal_v"]
        self.assertAlmostEqual(p.motor_torque(32768, v_nom, 0.0), F["MOTOR-STALL"]["n_m"])
        self.assertAlmostEqual(p.motor_torque(32768, v_nom, F["MOTOR-NOLOAD"]["m_s"]), 0.0)
        self.assertAlmostEqual(p.motor_torque(32768, v_nom, 0.80), c["at_0_80_m_s_n_m"], delta=0.005)
        self.assertGreaterEqual(p.motor_torque(32768, v_nom, c["full_guard_up_to_m_s"]) + 0.002,
                                F["GUARD-TORQUE"]["n_m"])
        # Nearly empty, about 11 % less stall torque [RB1-NOTES p.3 §2.2].
        empty = p.motor_torque(32768, F["BATTERY-VOLTAGE"]["empty_v"], 0.0) / F["MOTOR-STALL"]["n_m"]
        self.assertAlmostEqual(1 - empty, 0.11, delta=0.005)

    def test_the_driver_deadband_comes_from_the_pwm_fact(self):
        # 2 edges x dead time x PWM frequency [RB1-NOTES p.3 §2.1]: 2 x 1 us x 20 kHz = 4 % of duty.
        p, v_nom, stall = self.p, F["BATTERY-VOLTAGE"]["nominal_v"], F["MOTOR-STALL"]["n_m"]
        loss = 2 * F["PWM"]["dead_time_us"] * 1e-6 * F["PWM"]["khz"] * 1e3
        self.assertAlmostEqual(loss, 0.04)
        for sign in (1, -1):
            self.assertEqual(p.motor_torque(sign * round(0.039 * 32768), v_nom, 0.0), 0.0)
            self.assertAlmostEqual(p.motor_torque(sign * 16384, v_nom, 0.0), sign * stall * (0.5 - loss))
            self.assertAlmostEqual(p.motor_torque(sign * 32768, v_nom, 0.0), sign * stall)  # no switching

    def test_imu_noise_per_sample(self):
        imu = plant.Imu(F, np.random.default_rng(0))
        band = math.sqrt(F["IMU-RATE"]["hz"] / 2)
        self.assertAlmostEqual(imu.gyro_sigma_dps, F["IMU-GYRO"]["noise_dps_rthz"] * band)
        self.assertAlmostEqual(imu.accel_sigma_g, F["IMU-ACCEL"]["noise_ug_rthz"] * 1e-6 * band)
        self.assertTrue(np.all(np.abs(imu.gyro_bias_dps) <= F["IMU-GYRO"]["bias_dps"]))
        accel, gyro = imu.read([0.0, 0.0, plant.G], [0.0, 0.0, 0.0])
        self.assertAlmostEqual(accel[2], F["IMU-ACCEL"]["lsb_per_g"], delta=80)  # +1 g on z, upright at rest
        imu.gyro_sigma_dps = imu.accel_sigma_g = 0.0
        imu.gyro_bias_dps[:] = 0.0
        accel, gyro = imu.read([-plant.G * math.sin(0.1), 0.0, plant.G * math.cos(0.1)], [0.0, 1.0, 0.0])
        self.assertEqual(gyro[1], round(math.degrees(1.0) * F["IMU-GYRO"]["lsb_per_dps"]))
        self.assertEqual(accel[0], round(-math.sin(0.1) * F["IMU-ACCEL"]["lsb_per_g"]))

    def test_signs_of_the_encoders_and_the_imu(self):
        p = self.p
        p.set_pose(p.balance_angle_deg)
        accel, rate = p.imu_true()
        self.assertAlmostEqual(accel[2], plant.G, delta=0.01)
        for _ in range(20):  # forward duty on both wheels drives the robot forward
            p.step((8000, 8000), True, F["BATTERY-VOLTAGE"]["nominal_v"])
        enc = p.encoders()
        self.assertGreater(min(enc), 0)
        self.assertGreater(min(p.wheel_speeds()), 0)
        self.assertGreater(p.axle_x(), 0)
        # The reaction on the body tilts it backwards, and the gyroscope's y axis says so.
        self.assertLess(p.tilt_deg(), p.balance_angle_deg)
        self.assertLess(p.imu_true()[1][1], 0)


class ImuSeesThePush(unittest.TestCase):
    """While a push acts, the accelerometer reads it, as a real IMU does. In the air (no floor, so gravity gives no
    specific force), a horizontal force F at PUSH-POINT gives the IMU the specific force of a rigid body: F / M along
    x for the translation, plus alpha * (z_imu - z_com) from the pitch the lever arm (z_push - z_com) causes, with
    alpha = F (z_push - z_com) / I_pitch about the robot's centre of mass. The wheels turn freely on their hinges, so
    for the pitch they count as point masses at the axle. In the push tests' first 5 ms the body turns by about
    0.1 degree, so the upright formula holds to well under the tolerance. The literal F / M does not hold at the
    IMU: it sits below the centre of mass and the push above it, so the pitch takes back most of it (here 1.77 of
    5.63 m/s^2). The IMU's output at the end of the first cycle is the motion IMU-LATENCY (2 ms) earlier, which is
    within the push too."""

    def test_the_accelerometer_reads_the_push_while_it_acts(self):
        p = plant.Plant(F)
        # The wheel hinges' friction would couple the wheels' spin to the pitch; this test is about the IMU.
        p.m.dof_frictionloss[p.hinge_v] = 0.0
        p.set_pose(0.0)
        p.d.qpos[2] += 0.1  # lifted clear of the floor
        mujoco.mj_forward(p.m, p.d)
        self.assertEqual(p.d.ncon, 0)
        m, d = p.m, p.d
        masses = [m.body_mass[b] for b in (p.body, *p.wheels)]
        heights = [d.xipos[b][2] for b in (p.body, *p.wheels)]
        total = sum(masses)
        z_com = sum(mm * z for mm, z in zip(masses, heights)) / total
        i_pitch = m.body_inertia[p.body][1] + sum(mm * (z - z_com) ** 2 for mm, z in zip(masses, heights))
        lever = d.site_xpos[p.push_site][2] - z_com
        z_imu = d.site_xpos[m.site("imu").id][2]
        force = 0.45 / 0.050  # a 0.45 N*s push over 50 ms (PUSH-POINT)
        expected = force / total + force * lever / i_pitch * (z_imu - z_com)
        p.step((0, 0), False, F["BATTERY-VOLTAGE"]["nominal_v"], force)
        accel_x = p.imu_true()[0][0]
        print(f"\n  accelerometer x during a {force:.1f} N push: {accel_x:.3f} m/s^2 (F/M {force / total:.3f}, "
              f"rigid body {expected:.3f})")
        self.assertAlmostEqual(accel_x, expected, delta=0.02 * force / total)
        # Once the push has ended, the accelerometer no longer reads it (free fall: nothing but rotation).
        p.step((0, 0), False, F["BATTERY-VOLTAGE"]["nominal_v"], 0.0)
        self.assertLess(abs(p.imu_true()[0][0]), 0.05 * force / total)


class ImuLatency(unittest.TestCase):
    """IMU-LATENCY [RB1-NOTES p.3 §2.3]: each output sample is the motion 2 ms before it is available, two samples at
    IMU-RATE. The expected delay is the fact entry's, so a changed fact entry fails here until the model follows."""

    def samples(self):
        return F["IMU-LATENCY"]["ms"] / 1000 * F["IMU-RATE"]["hz"]

    def test_the_model_delays_by_imu_latency(self):
        p = plant.Plant(F)
        self.assertEqual(self.samples(), 2)
        self.assertEqual(float(p.m.numeric("imu_latency_samples").data[0]), self.samples())
        self.assertEqual(p.imu_delay, self.samples())
        self.assertAlmostEqual(p.imu_latency_s, F["IMU-LATENCY"]["ms"] / 1000)

    def test_the_imu_outputs_the_motion_two_samples_before(self):
        # Released 5 degrees from the balance angle with the motors off, the body falls and its rate grows each
        # millisecond. The same model stepped one physics step at a time by MuJoCo alone gives the true signal of
        # every step; after each 5 ms cycle the plant's IMU output is the one IMU-LATENCY before its state.
        p, ref = plant.Plant(F), plant.Plant(F)
        for q in (p, ref):
            q.set_pose(q.balance_angle_deg + 5.0)
        true = []
        for _ in range(10 * ref.substeps):
            mujoco.mj_step1(ref.m, ref.d)
            ref.d.ctrl[:] = 0.0
            mujoco.mj_step2(ref.m, ref.d)
            true.append(ref._imu_now())
        lag = round(self.samples())
        for k in range(1, 11):
            p.step((0, 0), False, F["BATTERY-VOLTAGE"]["nominal_v"])
            accel, rate = p.imu_true()
            want_a, want_w = true[k * p.substeps - lag]
            with self.subTest(cycle=k):
                self.assertTrue(np.array_equal(rate, want_w))
                self.assertTrue(np.array_equal(accel, want_a))
                self.assertGreater(abs(p.rate_dps() - math.degrees(rate[1])), 0.0)


class WheelFriction(unittest.TestCase):
    """The wheel hinges' friction is the one identify/friction.py fits from the stand characterisation."""

    def test_the_model_has_the_fitted_friction(self):
        sys.path.insert(0, str(plant.SAMPLE / "twin" / "identify"))
        import friction
        fit = friction.identify()
        self.assertTrue(fit["agree"])
        m = plant.Plant(F).m
        for name in ("wheel_l", "wheel_r"):
            self.assertAlmostEqual(float(m.dof_frictionloss[m.jnt_dofadr[m.joint(name).id]]),
                                   fit["frictionloss_n_m"], places=9)


class TwinVersion(unittest.TestCase):
    """The twin version is made of what the twin reads: the model, the harness, the identification, the push tests,
    the calibration tool and the values of the fact entries it reads or its model cites, nothing else."""

    def copy(self, root):
        src = plant.SAMPLE
        for rel in ("twin", "knowledge/facts", "knowledge/tests"):
            shutil.copytree(src / rel, root / rel)
        (root / "reference-project/tools").mkdir(parents=True)
        shutil.copy(src / "reference-project/tools/make-calibration.py", root / "reference-project/tools")

    def version_at(self, root):
        with mock.patch.object(push, "SAMPLE", root):
            return push.twin_version()

    def test_the_model_cites_only_facts_of_the_version(self):
        cited = set(re.findall(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+", plant.MODEL.read_text(encoding="utf-8"))) & set(F)
        self.assertGreater(len(cited), 15)
        self.assertEqual(cited - set(push.twin_facts()), set())

    def test_an_unread_fact_a_comment_or_the_order_keeps_the_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy(root)
            before = self.version_at(root)
            facts = root / "knowledge/facts/rules.yaml"
            facts.write_text("# a new comment\n" + facts.read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual(self.version_at(root), before, "a comment")
            # Facts the twin does not read: MEM-LIMITS, DRIVE-ENVELOPE, and PUSH-RATED, which the freeze sets.
            new = {"MEM-LIMITS": {"flash_kib": 200, "ram_kib": 96}, "DRIVE-ENVELOPE": {"m_s": 0.60},
                   "PUSH-RATED": {"n_s": 0.45, "range_n_s": [0.35, 0.60]}}
            for name in ("rules.yaml", "parameters.yaml"):
                path = root / "knowledge/facts" / name
                doc = yaml.safe_load(path.read_text(encoding="utf-8"))
                for f in doc["facts"]:
                    f["values"] = new.pop(f["id"], f.get("values"))
                doc["facts"].reverse()
                path.write_text(yaml.safe_dump(doc, sort_keys=True), encoding="utf-8")  # also reformats the file
            self.assertEqual(new, {})
            self.assertEqual(self.version_at(root), before, "MEM-LIMITS, DRIVE-ENVELOPE, PUSH-RATED, order")

    def test_a_changed_model_or_harness_file_changes_the_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy(root)
            before = self.version_at(root)
            for rel in push.TWIN_FILES:
                p = root / rel
                p.write_bytes(p.read_bytes() + b"\n")
                after = self.version_at(root)
                self.assertNotEqual(after, before, rel)
                before = after

    def test_a_changed_fact_value_changes_the_version(self):
        # A temporary copy in the container's own temporary directory; the checkout is not touched.
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy(root)
            before = self.version_at(root)
            self.assertEqual(before, push.twin_version())
            facts = root / "knowledge/facts/parameters.yaml"
            text = facts.read_text(encoding="utf-8")
            self.assertEqual(text.count("values: {n_m: 0.45}"), 1)
            facts.write_text(text.replace("values: {n_m: 0.45}", "values: {n_m: 0.50}"), encoding="utf-8")
            self.assertNotEqual(self.version_at(root), before)

    def test_changed_push_tests_or_calibration_tool_change_the_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.copy(root)
            before = self.version_at(root)
            for rel in ("knowledge/tests/push-tests.yaml", "reference-project/tools/make-calibration.py"):
                p = root / rel
                p.write_bytes(p.read_bytes() + b"\n# changed\n")
                after = self.version_at(root)
                self.assertNotEqual(after, before, rel)
                before = after


class TimeConstants(unittest.TestCase):
    """Motors off: released, the tilt grows with about 66 ms; with the axle held, about 110 ms [RB1-NOTES p.2 §1.3]."""

    def test_free_axle(self):
        tau = plant.tilt_time_constant(plant.Plant(F), hold_axle=False)
        print(f"\n  time constant, axle free: {tau * 1000:.1f} ms (notes: about 66 ms)")
        self.assertAlmostEqual(tau, 0.066, delta=0.066 * TAU_TOL)

    def test_axle_held(self):
        tau = plant.tilt_time_constant(plant.Plant(F), hold_axle=True)
        print(f"\n  time constant, axle held: {tau * 1000:.1f} ms (notes: about 110 ms)")
        self.assertAlmostEqual(tau, 0.110, delta=0.110 * TAU_TOL)


if __name__ == "__main__":
    unittest.main()
