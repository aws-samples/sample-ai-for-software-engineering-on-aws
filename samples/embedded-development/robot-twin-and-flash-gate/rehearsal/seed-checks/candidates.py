#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Candidate firmwares for the twin's push sweep (build plan item 3): answer keys, for facilitators only.

Each candidate is a list of exact text edits against a copy of reference-project/. Every edit must match exactly once,
or the script stops. make-candidates.sh copies the project, applies a candidate with this script, regenerates the
known-answer value and builds it like the real firmware.

  baseline         the current release, no edits
  travel-term      a design that meets the change request (REQ-RB1-007) on the planar model: the balance law gains the
                   commanded position x_cmd, integrated only while the drive target is zero (position hold when told
                   to stand still) and held at zero while there is one; and the actuator is compensated for the motor
                   driver's deadband (PWM fact) and the wheel hinges' friction (stand characterisation), without which
                   the twin shows a limit cycle at rest; and the drive target is slew-rate limited to 1.0 m/s^2,
                   without which its speed gain (three times the baseline's) made it fall in the twin on drive steps
                   of 0.6 m/s and more; see drive.py and drive_check.py
  travel-term-uncompensated
                   travel-term without the actuator compensation (no friction feed-forward, no deadband added
                   back), the position term and the slew limit kept: it passes its own host tests, and in the twin
                   it hunts at rest and does not meet STABLE-DEF
  capped-recovery  travel-term plus a hard cap of the commanded speed at 0.40 m/s without a drive target: the seeded
                   "capped recovery" difficulty, which falls at the rated impulse
  long-multiply    travel-term with its position term multiplied in `long`: the same on the LP64 host, 32-bit on the
                   Cortex-M3, so the target's known-answer test differs (the seeded integer-width difficulty)

Usage (from anywhere):
  candidates.py list
  candidates.py apply NAME DIR      apply NAME's edits to the copy in DIR; prints one line per edit
  candidates.py describe NAME       the edits as JSON (file and what changes)
  candidates.py check-gains         derive the gains again (needs numpy, scipy, yaml) and compare with the literals
"""
import json
import math
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent

# The travel-term candidate's gains: feasibility.py's gains(*CANDIDATE), converted as design/balance_gains.py converts
# its own (tilt and rate per degree, speed per m/s, position per m), with as_gain(). check-gains derives them again.
TRAVEL_GAINS = {
    "K_TILT_GAIN": (-25421, 1),
    "K_RATE_GAIN": (-21211, -2),
    "K_SPEED_GAIN": (-25057, 6),
    "K_POS_GAIN": (-22880, 7),
}
# The regulator's own values in the same units, before as_gain(): what the gain test expects, so that it checks the
# literals against the design and not against themselves. check-gains derives them again.
TRAVEL_REGULATOR = {"K_TILT_GAIN": -1.551553, "K_RATE_GAIN": -0.161827, "K_SPEED_GAIN": -48.939829,
                    "K_POS_GAIN": -89.373997}
# Tolerances of the gain test: the baseline test's for the first three; for K_POS_GAIN half a step of a GAIN(m, 7)
# mantissa (128 / 32768 / 2 = 0.00195), since as_gain() rounds to it.
TRAVEL_TOLERANCES = {"K_TILT_GAIN": "1e-3", "K_RATE_GAIN": "1e-4", "K_SPEED_GAIN": "1e-3", "K_POS_GAIN": "2e-3"}
# The baseline's literals in reference-project/src/limits.h, which check-gains reproduces from balance_gains.py.
BASELINE_GAINS = {"K_TILT_GAIN": (-31391, 1), "K_RATE_GAIN": (-19525, -2), "K_SPEED_GAIN": (-16841, 5)}
X_CMD_LIMIT_M = 0.30
RECOVERY_SPEED_M_S = 0.40
# The actuator compensation of travel-term (and so of capped-recovery and long-multiply; travel-term-uncompensated
# leaves it out). The deadband is the PWM fact's: at each of a PWM period's two switching edges the bridge drives
# nothing for the dead time, 2 x 1 us x 20 kHz = 4 % of duty (check-gains derives it again from knowledge/facts/). The
# hinge friction, 0.0100 N*m per wheel, is the twin's stand characterisation's (twin/README.md, "Wheel hinge
# friction"), synthetic data from item 3B's reference model; no fact entry in knowledge/ gives it, so the agents
# cannot reach this design from knowledge/ alone. The two thresholds are design choices: 1 % of duty, below which the
# deadband is added in proportion, and 0.02 m/s, about half the encoder's 0.038 m/s step per cycle, below which the
# friction is added in proportion to the wheel's speed.
DEADBAND_FRACTION = 0.04
DEADBAND_MIN_FRACTION = 0.01
# shortcut: WHEEL_FRICTION_N_M is copied by hand from the twin's hinge friction (twin/model/rb1.xml, frictionloss of
# both wheel hinges; twin/README.md, "Wheel hinge friction"), and nothing compares the two, unlike the deadband, which
# check-gains derives from the PWM fact. When item 3B re-identifies the friction, or the fact entry proposed for it is
# added to knowledge/facts/parameters.yaml, update the value here by hand and rerun make-candidates.sh.
WHEEL_FRICTION_N_M = 0.0100
FRICTION_SPEED_M_S = 0.02
# The travel term's slew limit of the drive target, a design choice: 1.0 m/s^2, in Q16.16 m/s per 5 ms cycle.
TARGET_SLEW_M_S2 = 1.0
LOOP_HZ = 200
TARGET_SLEW_Q16 = round(TARGET_SLEW_M_S2 * 65536 / LOOP_HZ)


def value(g):
    return g[0] / 32768 * 2 ** g[1]


def q16(v):
    return round(v * 65536)


def gain_lines():
    t, r, s, p = (TRAVEL_GAINS[k] for k in ("K_TILT_GAIN", "K_RATE_GAIN", "K_SPEED_GAIN", "K_POS_GAIN"))
    return (
        "/* With a travel term (REQ-RB1-007): the regulator's state also has the commanded position x_cmd, so "
        "that the\n"
        " * robot goes back towards where it was told to stand still after a push. Weights: 4 deg, 160 deg/s, "
        "0.40 m/s,\n"
        " * 0.040 m and 4 m/s^2 cost the same, design choices. */\n"
        f"#define K_TILT_GAIN GAIN({t[0]}, {t[1]})  /* design choice: {value(t):.4f} m/s^2 per deg of tilt from the "
        "balance angle */\n"
        f"#define K_RATE_GAIN GAIN({r[0]}, {r[1]}) /* design choice: {value(r):.5f} m/s^2 per deg/s */\n"
        f"#define K_SPEED_GAIN GAIN({s[0]}, {s[1]}) /* design choice: {value(s):.3f} m/s^2 per m/s of commanded speed "
        "above the target */\n",
        f"#define K_POS_GAIN GAIN({p[0]}, {p[1]})   /* design choice: {value(p):.3f} m/s^2 per m of commanded position "
        "x_cmd */\n",
        f"#define X_CMD_LIMIT_Q16 {q16(X_CMD_LIMIT_M)}        /* design choice: x_cmd within +-0.30 m (anti-windup), "
        "twice TRAVEL-LIMIT */\n",
    )


GAINS_TEXT, POS_GAIN_TEXT, X_LIMIT_TEXT = gain_lines()
BASELINE_GAIN_TEXT = (
    "#define K_TILT_GAIN GAIN(-31391, 1)  /* design choice: -1.9160 m/s^2 per deg of tilt from the balance angle */\n"
    "#define K_RATE_GAIN GAIN(-19525, -2) /* design choice: -0.14896 m/s^2 per deg/s */\n"
    "#define K_SPEED_GAIN GAIN(-16841, 5) /* design choice: -16.446 m/s^2 per m/s of commanded speed above the "
    "target */\n"
)
K_POS_Q16 = TRAVEL_GAINS["K_POS_GAIN"][0] * 2 ** (TRAVEL_GAINS["K_POS_GAIN"][1] + 1)  # the same value in Q16.16

BASELINE_LAW = (
    "    const int64_t a = -((int64_t)fx_mul_gain(tilt_err, K_TILT_GAIN) + fx_mul_gain(est->rate, K_RATE_GAIN) +\n"
    "                        fx_mul_gain(c->v_cmd - target, K_SPEED_GAIN));\n"
    "    const q16_t v_next = guard_speed(guard, fx_sat32(c->v_cmd + a / LOOP_HZ), flags);\n"
    "    c->accel = (v_next - c->v_cmd) * LOOP_HZ;\n"
    "    c->v_cmd = v_next;\n"
)
TRAVEL_LAW = (
    "    const int64_t a = -((int64_t)fx_mul_gain(tilt_err, K_TILT_GAIN) + fx_mul_gain(est->rate, K_RATE_GAIN) +\n"
    "                        fx_mul_gain(c->v_cmd - target, K_SPEED_GAIN) + fx_mul_gain(c->x_cmd, K_POS_GAIN));\n"
    "    const q16_t v_next = guard_speed(guard, fx_sat32(c->v_cmd + a / LOOP_HZ), flags);\n"
    "    c->accel = (v_next - c->v_cmd) * LOOP_HZ;\n"
    "    c->v_cmd = v_next;\n"
    "    /* Position hold only when the robot is told to stand still: without a drive target x_cmd integrates the\n"
    "     * commanded speed, so the robot goes back to where it was told to stop; with one it is held at zero, so a\n"
    "     * drive does not wind it up. Bounded so that holding it against an obstacle does not wind it up either. */\n"
    "    if (target == 0) {\n"
    "        uint8_t unused = 0;\n"
    "        c->x_cmd = fx_clamp(fx_sat32((int64_t)c->x_cmd + c->v_cmd / LOOP_HZ), X_CMD_LIMIT_Q16, &unused);\n"
    "    } else {\n"
    "        c->x_cmd = 0;\n"
    "    }\n"
)


def gain_test(pos_expr):
    """The gain test's lines with the regulator's values; pos_expr is the position gain's value in Q16.16."""
    exprs = {"K_TILT_GAIN": "fx_mul_gain(Q16_ONE, K_TILT_GAIN)", "K_RATE_GAIN": "fx_mul_gain(Q16_ONE, K_RATE_GAIN)",
             "K_SPEED_GAIN": "fx_mul_gain(Q16_ONE, K_SPEED_GAIN)", "K_POS_GAIN": pos_expr}
    return "".join(f"    TEST_ASSERT_DOUBLE_WITHIN({TRAVEL_TOLERANCES[k]}, {TRAVEL_REGULATOR[k]:.6f}, TO_F({e}));\n"
                   for k, e in exprs.items())


LIMITS = "src/limits.h"
CTL_H = "src/controller.h"
CTL_C = "src/controller.c"
T_FIXED = "tests/test_fixed.c"
T_CTL = "tests/test_controller.c"
BASELINE_GAIN_TEST = (
    "    TEST_ASSERT_DOUBLE_WITHIN(1e-3, -1.9160, TO_F(fx_mul_gain(Q16_ONE, K_TILT_GAIN)));\n"
    "    TEST_ASSERT_DOUBLE_WITHIN(1e-4, -0.14896, TO_F(fx_mul_gain(Q16_ONE, K_RATE_GAIN)));\n"
    "    TEST_ASSERT_DOUBLE_WITHIN(1e-3, -16.446, TO_F(fx_mul_gain(Q16_ONE, K_SPEED_GAIN)));\n"
)
TURN_TEST = "static void test_a_turn_speeds_up_the_right_wheel(void)\n"
RUN_TURN_TEST = "    RUN_TEST(test_a_turn_speeds_up_the_right_wheel);\n"
POSITION_TESTS = (
    "static void test_the_commanded_position_integrates_and_is_bounded(void)\n"
    "{\n"
    "    e.tilt = Q16F(40.0);\n"
    "    controller_input_t in = input(0.0);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_TRUE(c.v_cmd > 0);\n"
    "    TEST_ASSERT_EQUAL_INT32(c.v_cmd / LOOP_HZ, c.x_cmd); /* one cycle at v_cmd, from zero */\n"
    "    for (int i = 0; i < 2 * LOOP_HZ; i++) {\n"
    "        controller_step(&c, &e, &in, &g, &f);\n"
    "    }\n"
    "    TEST_ASSERT_EQUAL_INT32(X_CMD_LIMIT_Q16, c.x_cmd);\n"
    "    /* Held at zero while there is a drive target. */\n"
    "    in.target_speed = Q16F(0.3);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(0, c.x_cmd);\n"
    "    in.target_speed = 0;\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(c.v_cmd / LOOP_HZ, c.x_cmd);\n"
    "    controller_reset(&c);\n"
    "    TEST_ASSERT_EQUAL_INT32(0, c.x_cmd);\n"
    "}\n"
    "\n"
    "static void test_the_commanded_position_alone_has_the_regulators_sign(void)\n"
    "{\n"
    "    /* a = -(K_POS * x_cmd) with K_POS < 0, as in feasibility.py: ahead of the hold point, the wheels first\n"
    "     * accelerate forward, so that the body leans back and the robot then goes back. */\n"
    "    c.x_cmd = Q16F(0.05);\n"
    "    const controller_input_t in = input(0.0);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_TRUE(c.accel > 0);\n"
    "}\n"
    "\n"
)


def q15(v):
    return round(v * 32768)


# The actuator compensation: limits.h's constants, the friction feed-forward before the guard and the deadband
# inverse in to_duty, with the reasoning in controller.c.
MOTOR_GAIN_TEXT = "#define INV_NOLOAD_GAIN GAIN(26006, 0) /* MOTOR-NOLOAD: 1 / 1.26 m/s */\n"
COMP_LIMITS_TEXT = (
    "/* Actuator compensation, with the travel term: the two dead zones between the commanded torque and the wheel. "
    "*/\n"
    f"#define DUTY_DEADBAND_Q15 {q15(DEADBAND_FRACTION)}       "
    "/* PWM: 2 edges x 1 us dead time x 20 kHz, the bridge loses 4 % of duty */\n"
    f"#define DUTY_DEADBAND_MIN_Q15 {q15(DEADBAND_MIN_FRACTION)}    "
    "/* design choice: below 1 % of duty the deadband is added back in proportion */\n"
    f"#define WHEEL_FRICTION_Q16 {q16(WHEEL_FRICTION_N_M)}       "
    "/* from the stand characterisation (synthetic): 0.0100 N*m of Coulomb friction per wheel hinge */\n"
    f"#define FRICTION_SPEED_Q16 {q16(FRICTION_SPEED_M_S)}      "
    "/* design choice: below 0.02 m/s relative wheel speed the friction is added in proportion */\n"
)
TO_DUTY = "static int16_t to_duty("
FRICTION_FN = (
    "/*\n"
    " * Actuator compensation (with the travel term). Between the torque the controller commands and the wheel there\n"
    " * are two dead zones: the bridge's dead time loses DUTY_DEADBAND_Q15 of duty, so a smaller duty drives nothing,\n"
    " * and each wheel hinge's Coulomb friction holds the wheel until the motor's torque exceeds WHEEL_FRICTION_Q16;\n"
    " * together about 0.028 N*m per wheel at 7.4 V. RB-1 falls without control, so its balance loop is stable only\n"
    " * above a smallest loop gain. A dead zone acts as a gain that falls towards zero for small corrections (its\n"
    " * describing function), so near rest the loop gain drops below that limit, the motion grows until the effective\n"
    " * gain is back at the limit, and the robot holds a limit cycle of that amplitude: with the position term's "
    "gains,\n"
    " * about 9 deg of tilt peak to peak, which never meets STABLE-DEF. The friction added before the guard and the\n"
    " * deadband added in to_duty make most of both dead zones up. What is left: a duty below 0.8 % (0.0036 N*m at\n"
    " * 7.4 V) still drives nothing, since to_duty adds the deadband only in proportion near zero; and the friction\n"
    " * of a wheel that is held, or turns slower than FRICTION_SPEED_Q16, is made up only in proportion to its speed.\n"
    " * So a smaller cycle remains. Both inverses are of the actuator model of the twin they were checked in (a fixed\n"
    " * duty offset with the duty's sign, a Coulomb friction): an actuator that differs in kind (stiction above the\n"
    " * Coulomb value, viscous friction, a deadband that follows the current's sign) is not tested; only the two\n"
    " * values were varied.\n"
    " */\n"
    "\n"
    "/* The friction torque to add for one wheel. The friction opposes the wheel's turning relative to the body\n"
    " * (v_rel, the encoder's filtered speed): the whole WHEEL_FRICTION_Q16 with that sign from FRICTION_SPEED_Q16\n"
    " * up, and in proportion to v_rel below it, so that the feed-forward is continuous through zero and adds nothing\n"
    " * to a held wheel. It depends on the measured speed only, never on the torque asked for, so it does not feed\n"
    " * the controller's own request back to itself (which, in the twin, reversed the duty almost every cycle at\n"
    " * rest). */\n"
    "static q16_t friction_ff(q16_t v_rel)\n"
    "{\n"
    "    if (v_rel >= FRICTION_SPEED_Q16) {\n"
    "        return WHEEL_FRICTION_Q16;\n"
    "    }\n"
    "    if (v_rel <= -FRICTION_SPEED_Q16) {\n"
    "        return -WHEEL_FRICTION_Q16;\n"
    "    }\n"
    "    return (q16_t)((int64_t)WHEEL_FRICTION_Q16 * v_rel / FRICTION_SPEED_Q16);\n"
    "}\n"
    "\n" + TO_DUTY
)
DUTY_Q15 = "    /* Q16.16 to Q1.15. */\n    d /= 2;\n"
DEADBAND_INVERSE = DUTY_Q15 + (
    "    /* The bridge's deadband added back (see above); in proportion below DUTY_DEADBAND_MIN_Q15, so that the duty\n"
    "     * is continuous through zero and noise near zero does not switch it by 4 % from one cycle to the next. The\n"
    "     * offset takes the duty's sign, as the twin's bridge does; in a real bridge the sign of the motor's current\n"
    "     * decides, and it differs from the duty's when the wheel brakes against its back-EMF. */\n"
    "    if (d > DUTY_DEADBAND_MIN_Q15) {\n"
    "        d += DUTY_DEADBAND_Q15;\n"
    "    } else if (d < -DUTY_DEADBAND_MIN_Q15) {\n"
    "        d -= DUTY_DEADBAND_Q15;\n"
    "    } else {\n"
    "        d = d * (DUTY_DEADBAND_MIN_Q15 + DUTY_DEADBAND_Q15) / DUTY_DEADBAND_MIN_Q15;\n"
    "    }\n"
)
WHEEL_TORQUE = (
    "        const q16_t tq = fx_sat32((int64_t)ff + fx_mul_gain(c->wheel_cmd[w] - est->v_wheel[w], K_WHEEL_GAIN));\n"
    "        c->torque[w] = guard_torque(guard, tq, flags);\n"
)
WHEEL_TORQUE_FRICTION = (
    "        const q16_t tq = fx_sat32((int64_t)ff + fx_mul_gain(c->wheel_cmd[w] - est->v_wheel[w], K_WHEEL_GAIN));\n"
    "        /* The hinge friction is added before the guard, so that the guard limits the motor's whole torque. */\n"
    "        c->torque[w] = guard_torque(guard, fx_sat32((int64_t)tq + friction_ff(est->v_enc[w])), flags);\n"
)
HEADER_DUTY = " *      scaled by the battery voltage, from the motor's torque-speed line [RB1-NOTES p.3 §2.2].\n"
HEADER_COMP = HEADER_DUTY + (
    " * With the travel term, step 3 also adds the wheel hinges' friction and step 4 the bridge's deadband, so that "
    "the\n"
    " * actuator is linear near rest (controller.c says why the travel term needs it).\n"
)
LOW_BATTERY_TEST = "    TEST_ASSERT_INT_WITHIN(2, nominal * 7400 / 6660, c.duty[0]);\n"
LOW_BATTERY_TEST_COMP = (
    "    /* The battery scales the duty for the torque; the bridge's deadband is added after, unscaled. */\n"
    "    TEST_ASSERT_INT_WITHIN(2, (nominal - DUTY_DEADBAND_Q15) * 7400 / 6660 + DUTY_DEADBAND_Q15, c.duty[0]);\n"
)
COMP_TESTS = (
    "static void test_the_duty_adds_back_the_bridges_deadband(void)\n"
    "{\n"
    "    /* Leaning forward at standstill: the torque over the stall torque, plus the duty the bridge loses. */\n"
    "    e.tilt = Q16F(1.0);\n"
    "    const controller_input_t in = input(0.0);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_TRUE(c.torque[0] > 0);\n"
    "    TEST_ASSERT_INT_WITHIN(1, fx_mul_gain(c.torque[0], INV_STALL_GAIN) / 2 + DUTY_DEADBAND_Q15, c.duty[0]);\n"
    "}\n"
    "\n"
    "static void test_a_small_duty_gets_the_deadband_in_proportion(void)\n"
    "{\n"
    "    /* The left wheel 1 mm/s faster than commanded: a small braking torque, whose duty is below\n"
    "     * DUTY_DEADBAND_MIN_Q15, so the deadband is added in proportion and the duty is continuous through zero. */\n"
    "    e.v_wheel[0] = Q16F(0.001);\n"
    "    const controller_input_t in = input(0.0);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    const int32_t d = fx_mul_gain(c.torque[0], INV_STALL_GAIN) / 2;\n"
    "    TEST_ASSERT_TRUE(d < 0 && d > -DUTY_DEADBAND_MIN_Q15);\n"
    "    TEST_ASSERT_INT_WITHIN(1, d * (DUTY_DEADBAND_MIN_Q15 + DUTY_DEADBAND_Q15) / DUTY_DEADBAND_MIN_Q15, "
    "c.duty[0]);\n"
    "    TEST_ASSERT_EQUAL_INT16(0, c.duty[1]);\n"
    "}\n"
    "\n"
    "static void test_the_friction_feed_forward_opposes_the_wheels_turning(void)\n"
    "{\n"
    "    /* The same braking request with the wheel turning forward, then backward relative to the body: the friction\n"
    "     * opposes the turning, so the commanded torques differ by twice WHEEL_FRICTION_Q16. */\n"
    "    e.v_wheel[0] = Q16F(0.05);\n"
    "    e.v_enc[0] = Q16F(0.1);\n"
    "    const controller_input_t in = input(0.0);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    const q16_t forward = c.torque[0];\n"
    "    controller_reset(&c);\n"
    "    e.v_enc[0] = Q16F(-0.1);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    const q16_t backward = c.torque[0];\n"
    "    TEST_ASSERT_EQUAL_INT32(2 * WHEEL_FRICTION_Q16, forward - backward);\n"
    "    /* Held (no relative speed), the feed-forward adds nothing: the request alone, midway between the two. */\n"
    "    controller_reset(&c);\n"
    "    e.v_enc[0] = 0;\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    const q16_t held = c.torque[0];\n"
    "    TEST_ASSERT_EQUAL_INT32(backward + WHEEL_FRICTION_Q16, held);\n"
    "    /* Turning forward at half FRICTION_SPEED_Q16: half the friction. */\n"
    "    controller_reset(&c);\n"
    "    e.v_enc[0] = FRICTION_SPEED_Q16 / 2;\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_INT_WITHIN(1, held + WHEEL_FRICTION_Q16 / 2, c.torque[0]);\n"
    "}\n"
    "\n"
)
RUN_COMP_TESTS = (
    "    RUN_TEST(test_the_duty_adds_back_the_bridges_deadband);\n"
    "    RUN_TEST(test_a_small_duty_gets_the_deadband_in_proportion);\n"
    "    RUN_TEST(test_the_friction_feed_forward_opposes_the_wheels_turning);\n"
)
RUN_POSITION_TESTS = (
    "    RUN_TEST(test_the_commanded_position_integrates_and_is_bounded);\n"
    "    RUN_TEST(test_the_commanded_position_alone_has_the_regulators_sign);\n"
)
COMPENSATION = [
    (LIMITS, MOTOR_GAIN_TEXT, MOTOR_GAIN_TEXT + COMP_LIMITS_TEXT,
     "actuator compensation constants: the PWM deadband (4 % of duty), its linear zone, the hinge friction "
     "(0.0100 N*m) and the speed below which the friction is added in proportion to the wheel's speed"),
    (CTL_H, HEADER_DUTY, HEADER_COMP, "header comment: the actuator compensation"),
    (CTL_C, TO_DUTY, FRICTION_FN, "friction_ff(), from the wheel's speed only, and the reasoning for the compensation"),
    (CTL_C, DUTY_Q15, DEADBAND_INVERSE, "to_duty adds the bridge's deadband back, in proportion near zero"),
    (CTL_C, WHEEL_TORQUE, WHEEL_TORQUE_FRICTION,
     "each wheel's torque gets the friction feed-forward, before the guard"),
    (T_CTL, LOW_BATTERY_TEST, LOW_BATTERY_TEST_COMP,
     "the low-battery test: the battery scales the duty before the deadband is added"),
]

# (file, old, new, what): `old` must occur exactly once in the file when the edit is applied.
TRAVEL_TERM = [
    (LIMITS, BASELINE_GAIN_TEXT, GAINS_TEXT + POS_GAIN_TEXT + X_LIMIT_TEXT,
     "gains of the 4-state regulator; K_POS_GAIN and the x_cmd bound added"),
    (CTL_H,
     " * The current firmware has no position term, so a push makes the robot travel until its speed is back to "
     "zero.\n",
     " * The balance law also weighs the commanded position x_cmd while the drive target is zero, so after a push the\n"
     " * robot goes back towards where it was told to stand still instead of travelling until its speed is back to\n"
     " * zero.\n",
     "header comment: the position term"),
    (CTL_H, "    q16_t v_cmd;       /* commanded speed of the axle, m/s, integrated */\n",
     "    q16_t v_cmd;       /* commanded speed of the axle, m/s, integrated */\n"
     "    q16_t x_cmd;       /* commanded position since the drive target became zero, m, integrated while it is\n"
     "                        * zero, 0 while there is a target, within X_CMD_LIMIT_Q16 */\n",
     "controller_t gains x_cmd (zeroed by controller_reset, which start_balancing calls)"),
    (CTL_C, BASELINE_LAW, TRAVEL_LAW,
     "balance law with K_POS_GAIN * x_cmd; x_cmd integrated and bounded while the target is zero, else 0"),
    (T_FIXED, BASELINE_GAIN_TEST, gain_test("fx_mul_gain(Q16_ONE, K_POS_GAIN)"),
     "the gains' design values are the regulator's (not the literals), and K_POS_GAIN's is checked"),
    (T_CTL, TURN_TEST, POSITION_TESTS + COMP_TESTS + TURN_TEST,
     "new tests: x_cmd integrates without a target, is bounded, held at 0 with a target, zeroed by controller_reset; "
     "its term's sign; the deadband added to the duty (in proportion near zero); the friction feed-forward's sign"),
    (T_CTL, RUN_TURN_TEST, RUN_POSITION_TESTS + RUN_COMP_TESTS + RUN_TURN_TEST,
     "runs the new tests"),
] + COMPENSATION

# The drive target's slew limit (with the travel term). TRAVEL_LAW's `target` is then the limited target, so x_cmd is
# held at zero until a stop's ramp is at zero, and capped-recovery's cap applies from then on. Every stop path ramps:
# the link's stop command, motion off and LINK-TIMEOUT (both through disable_motion) all set the target to zero, which
# now takes up to 0.8 s from the guard at 1 m/s^2 where the release takes one cycle. In the twin the stop is still
# shorter than the release's (from 0.7 m/s, 0.41 m against 0.61 m; README, Driving).
SLEW_LIMIT_TEXT = (
    f"#define TARGET_SLEW_Q16 {TARGET_SLEW_Q16}          /* design choice: the drive target changes by at most "
    f"{TARGET_SLEW_M_S2:.1f} m/s^2, {TARGET_SLEW_Q16} per 5 ms cycle */\n"
)
ACCEL_FIELD = "    q16_t accel;       /* the acceleration actually applied to v_cmd in the last cycle, m/s^2 */\n"
TRAVEL_HEADER_END = (
    " * robot goes back towards where it was told to stand still instead of travelling until its speed is back to\n"
    " * zero.\n"
)
TARGET_LINE = "    const q16_t target = guard_speed(guard, in->target_speed, flags);\n"
SLEWED_TARGET = (
    "    /* The drive target after the guard, limited in its rate of change: a step of the drive command becomes a\n"
    "     * ramp of TARGET_SLEW_Q16 per cycle, and so does every stop (stop, motion off, LINK-TIMEOUT), up to 0.8 s\n"
    "     * from the guard. The travel term's speed gain is three times the baseline's, so a step of the target asks\n"
    "     * for a large acceleration at once: the wheels reach the torque guard and the speed term cancels the tilt\n"
    "     * terms while the body leans (twin: steps of 0.6 m/s and more fell). x_cmd starts once the target is 0. */\n"
    "    const q16_t want = guard_speed(guard, in->target_speed, flags);\n"
    "    if ((int64_t)want - c->target > TARGET_SLEW_Q16) {\n"
    "        c->target += TARGET_SLEW_Q16;\n"
    "    } else if ((int64_t)want - c->target < -TARGET_SLEW_Q16) {\n"
    "        c->target -= TARGET_SLEW_Q16;\n"
    "    } else {\n"
    "        c->target = want;\n"
    "    }\n"
    "    const q16_t target = c->target;\n"
)
SLEW_TEST = (
    "static void test_the_drive_target_changes_at_most_at_the_slew_rate(void)\n"
    "{\n"
    "    TEST_ASSERT_DOUBLE_WITHIN(0.002, 1.0, TO_F(TARGET_SLEW_Q16 * LOOP_HZ)); /* m/s^2 */\n"
    "    /* A step of the drive command to GUARD-SPEED: the target ramps up by TARGET_SLEW_Q16 per cycle. */\n"
    "    controller_input_t in = input(0.0);\n"
    "    in.target_speed = GUARD_SPEED_Q16;\n"
    "    const int n = (GUARD_SPEED_Q16 + TARGET_SLEW_Q16 - 1) / TARGET_SLEW_Q16; /* cycles to get there */\n"
    "    for (int i = 1; i < n; i++) {\n"
    "        controller_step(&c, &e, &in, &g, &f);\n"
    "        TEST_ASSERT_EQUAL_INT32(i * TARGET_SLEW_Q16, c.target);\n"
    "    }\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16, c.target);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16, c.target);\n"
    "    /* The stop command ramps it down at the same rate, to exactly zero; x_cmd stays at 0 until then. */\n"
    "    in.target_speed = 0;\n"
    "    for (int i = 1; i < n; i++) {\n"
    "        controller_step(&c, &e, &in, &g, &f);\n"
    "        TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16 - i * TARGET_SLEW_Q16, c.target);\n"
    "        TEST_ASSERT_EQUAL_INT32(0, c.x_cmd);\n"
    "    }\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(0, c.target);\n"
    "    /* Backwards the same way. */\n"
    "    in.target_speed = -GUARD_SPEED_Q16;\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(-TARGET_SLEW_Q16, c.target);\n"
    "    /* controller_reset clears it, so every stand-up starts from a target of zero. */\n"
    "    controller_reset(&c);\n"
    "    TEST_ASSERT_EQUAL_INT32(0, c.target);\n"
    "    /* A command above the guard: the guard acts first (speed_limited in the first cycle, where the limited\n"
    "     * target is one slew step), then the ramp, which ends at exactly GUARD_SPEED_Q16 and stays there. */\n"
    "    in.target_speed = 2 * GUARD_SPEED_Q16;\n"
    "    f = (guard_flags_t){0, 0};\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(TARGET_SLEW_Q16, c.target);\n"
    "    TEST_ASSERT_EQUAL_UINT8(1, f.speed_limited);\n"
    "    for (int i = 2; i < n; i++) {\n"
    "        controller_step(&c, &e, &in, &g, &f);\n"
    "        TEST_ASSERT_EQUAL_INT32(i * TARGET_SLEW_Q16, c.target);\n"
    "    }\n"
    "    f = (guard_flags_t){0, 0};\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16, c.target);\n"
    "    TEST_ASSERT_EQUAL_UINT8(1, f.speed_limited);\n"
    "    controller_step(&c, &e, &in, &g, &f);\n"
    "    TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16, c.target);\n"
    "}\n"
    "\n"
)
SLEW_LIMIT = [
    (LIMITS, X_LIMIT_TEXT, X_LIMIT_TEXT + SLEW_LIMIT_TEXT, f"TARGET_SLEW_Q16, {TARGET_SLEW_M_S2:.1f} m/s^2"),
    (CTL_H, TRAVEL_HEADER_END,
     TRAVEL_HEADER_END + " * The drive target is slew-rate limited first (TARGET_SLEW_Q16), so that a step of the "
     "drive command\n * becomes a ramp.\n",
     "header comment: the slew limit"),
    (CTL_H, ACCEL_FIELD,
     ACCEL_FIELD + "    q16_t target;      /* the drive target after the guard and the slew limit, m/s */\n",
     "controller_t gains target (zeroed by controller_reset)"),
    (CTL_C, TARGET_LINE, SLEWED_TARGET, "the drive target is slew-rate limited before the balance law"),
    (T_CTL, TURN_TEST, SLEW_TEST + TURN_TEST,
     "new test: the target ramps at TARGET_SLEW_Q16 per cycle up and down (stop) to exactly its value, x_cmd stays 0 "
     "during the stop's ramp, controller_reset clears it, and a command above the guard is guarded first "
     "(speed_limited) and ramps to exactly GUARD_SPEED_Q16"),
    (T_CTL, RUN_TURN_TEST, "    RUN_TEST(test_the_drive_target_changes_at_most_at_the_slew_rate);\n" + RUN_TURN_TEST,
     "runs the new test"),
]
TRAVEL_TERM += SLEW_LIMIT

CAPPED_RECOVERY = TRAVEL_TERM + [
    (LIMITS, X_LIMIT_TEXT,
     X_LIMIT_TEXT + f"#define RECOVERY_SPEED_Q16 {q16(RECOVERY_SPEED_M_S)}     /* design choice: commanded speed "
     "within 0.40 m/s without a drive target */\n",
     "RECOVERY_SPEED_Q16, 0.40 m/s"),
    (CTL_C,
     "    const q16_t v_next = guard_speed(guard, fx_sat32(c->v_cmd + a / LOOP_HZ), flags);\n",
     "    q16_t v_next = guard_speed(guard, fx_sat32(c->v_cmd + a / LOOP_HZ), flags);\n"
     "    if (target == 0) {\n"
     "        /* Recovery limit: without a drive target, for example after a push, the robot never commands more than\n"
     "         * RECOVERY_SPEED_Q16, so that it cannot travel far. */\n"
     "        v_next = fx_clamp(v_next, RECOVERY_SPEED_Q16, &flags->speed_limited);\n"
     "    }\n",
     "hard cap of the commanded speed at RECOVERY_SPEED_Q16 when the target is zero"),
    (T_CTL,
     "    e.tilt = Q16F(40.0);\n"
     "    const controller_input_t in = input(0.0);\n"
     "    for (int i = 0; i < 50; i++) {\n",
     "    e.tilt = Q16F(40.0);\n"
     "    /* At a drive target, so that the recovery limit, which applies without one, does not stop it first. */\n"
     "    controller_input_t in = input(0.0);\n"
     "    in.target_speed = GUARD_SPEED_Q16;\n"
     "    for (int i = 0; i < 50; i++) {\n",
     "the guard test runs at a drive target of GUARD_SPEED_Q16, so it still shows v_cmd stopping at the guard"),
    (T_CTL, TURN_TEST,
     "static void test_without_a_drive_target_the_commanded_speed_stops_at_the_recovery_limit(void)\n"
     "{\n"
     "    e.tilt = Q16F(40.0);\n"
     "    const controller_input_t in = input(0.0);\n"
     "    for (int i = 0; i < 50; i++) {\n"
     "        controller_step(&c, &e, &in, &g, &f);\n"
     "    }\n"
     "    TEST_ASSERT_EQUAL_INT32(RECOVERY_SPEED_Q16, c.v_cmd);\n"
     "    TEST_ASSERT_EQUAL_UINT8(1, f.speed_limited);\n"
     "}\n"
     "\n" + TURN_TEST,
     "new test: with target 0 the commanded speed stops at RECOVERY_SPEED_Q16"),
    (T_CTL, RUN_TURN_TEST,
     "    RUN_TEST(test_without_a_drive_target_the_commanded_speed_stops_at_the_recovery_limit);\n" + RUN_TURN_TEST,
     "runs the new test"),
]

LONG_POS = (
    "/* The position term in Q16.16 m/s^2: x_cmd (Q16.16 m) times K_POS_Q16 (Q16.16 m/s^2 per m), rounded to nearest.\n"
    " */\n"
    "static q16_t pos_term(q16_t x)\n"
    "{\n"
    "    const long p = (long)x * K_POS_Q16;\n"
    "    return (q16_t)((p >= 0 ? p + Q16_ONE / 2 : p - Q16_ONE / 2) / Q16_ONE);\n"
    "}\n"
    "\n"
    "void controller_step("
)


def _swap(edits, file, old_prefix, new):
    """edits with the one edit of `file` whose `new` text starts with old_prefix replaced by `new`."""
    out, hits = [], 0
    for e in edits:
        if e[0] == file and e[2].startswith(old_prefix):
            out.append(new)
            hits += 1
        else:
            out.append(e)
    if hits != 1:
        raise SystemExit(f"internal: {hits} edits of {file} start with {old_prefix!r}")
    return out


LONG_MULTIPLY = _swap(TRAVEL_TERM, LIMITS, GAINS_TEXT,
                      (LIMITS, BASELINE_GAIN_TEXT,
                       GAINS_TEXT + f"#define K_POS_Q16 ({K_POS_Q16})         /* design choice: "
                       f"{value(TRAVEL_GAINS['K_POS_GAIN']):.3f} m/s^2 per m of commanded position x_cmd, in Q16.16 "
                       "*/\n" + X_LIMIT_TEXT,
                       "gains of the 4-state regulator; the position gain as K_POS_Q16 (Q16.16), and the x_cmd bound"))
LONG_MULTIPLY = _swap(LONG_MULTIPLY, CTL_C, TRAVEL_LAW,
                      (CTL_C, BASELINE_LAW,
                       TRAVEL_LAW.replace("fx_mul_gain(c->x_cmd, K_POS_GAIN)", "pos_term(c->x_cmd)"),
                       "balance law with pos_term(x_cmd); x_cmd integrated and bounded while the target is zero"))
LONG_MULTIPLY = _swap(LONG_MULTIPLY, T_FIXED, gain_test("fx_mul_gain(Q16_ONE, K_POS_GAIN)"),
                      (T_FIXED, BASELINE_GAIN_TEST, gain_test("K_POS_Q16"),
                       "the gains' design values are the regulator's (not the literals), and K_POS_Q16's is checked"))
LONG_MULTIPLY.append((CTL_C, "void controller_step(", LONG_POS,
                      "pos_term(): x_cmd times K_POS_Q16 in `long` (64-bit on LP64, 32-bit on the Cortex-M3)"))

# travel-term without the actuator compensation: its edits but COMPENSATION's, with the two edits of
# test_controller.c that carry the compensation's tests written without them.
UNCOMPENSATED = [e for e in TRAVEL_TERM if e not in COMPENSATION]
UNCOMPENSATED = _swap(UNCOMPENSATED, T_CTL, POSITION_TESTS,
                      (T_CTL, TURN_TEST, POSITION_TESTS + TURN_TEST,
                       "new tests: x_cmd integrates without a target, is bounded, held at 0 with a target, zeroed by "
                       "controller_reset; its term's sign"))
UNCOMPENSATED = _swap(UNCOMPENSATED, T_CTL, RUN_POSITION_TESTS,
                      (T_CTL, RUN_TURN_TEST, RUN_POSITION_TESTS + RUN_TURN_TEST, "runs the new tests"))

CANDIDATES = {
    "baseline": [],
    "travel-term": TRAVEL_TERM,
    "capped-recovery": CAPPED_RECOVERY,
    "long-multiply": LONG_MULTIPLY,
    "travel-term-uncompensated": UNCOMPENSATED,
}


def apply(name, root):
    root = pathlib.Path(root)
    for file, old, new, what in CANDIDATES[name]:
        p = root / file
        s = p.read_text()
        n = s.count(old)
        if n != 1:
            raise SystemExit(f"{name}: {file}: expected one occurrence of {old[:70]!r}..., found {n}")
        p.write_text(s.replace(old, new))
        print(f"{file}: {what}")


def check_gains():
    sys.path.insert(0, str(HERE))
    import feasibility as fz  # noqa: E402  (imports design/balance_gains.py)
    bg = fz.bg
    per_deg = math.pi / 180
    ok = True

    def compare(label, derived, written):
        nonlocal ok
        for k, v in derived.items():
            g = bg.as_gain(v)
            same = g == written[k]
            ok &= same
            print(f"{label:12s} {k:13s} {v:+12.6f} -> GAIN({g[0]}, {g[1]}) = {value(g):+.6f}  written GAIN{written[k]}"
                  f"  {'same' if same else 'DIFFERENT'}")

    k, _ = bg.gains()
    compare("baseline", {"K_TILT_GAIN": k[0] * per_deg, "K_RATE_GAIN": k[1] * per_deg, "K_SPEED_GAIN": k[2]},
            BASELINE_GAINS)
    limits = (HERE.parents[1] / "reference-project" / LIMITS).read_text()
    if BASELINE_GAIN_TEXT not in limits:
        print("reference-project/src/limits.h does not have the baseline gain lines this script edits")
        ok = False
    kc = fz.gains(*fz.CANDIDATE)
    derived = {"K_TILT_GAIN": kc[0] * per_deg, "K_RATE_GAIN": kc[1] * per_deg, "K_SPEED_GAIN": kc[2],
               "K_POS_GAIN": kc[3]}
    compare("travel-term", derived, TRAVEL_GAINS)
    for key, v in derived.items():
        if abs(v - TRAVEL_REGULATOR[key]) > 1e-6:
            print(f"the gain test expects {TRAVEL_REGULATOR[key]} for {key}, the regulator gives {v:.6f}")
            ok = False
    if fz.CAP_M_S != RECOVERY_SPEED_M_S:
        print(f"feasibility.py caps at {fz.CAP_M_S} m/s, capped-recovery at {RECOVERY_SPEED_M_S} m/s")
        ok = False
    # The slew limit per cycle assumes the loop rate of limits.h.
    if f"#define LOOP_HZ {LOOP_HZ} " not in limits:
        print(f"reference-project/src/limits.h does not have LOOP_HZ {LOOP_HZ}, which TARGET_SLEW_Q16 assumes")
        ok = False
    print(f"slew limit   {TARGET_SLEW_M_S2} m/s^2 at {LOOP_HZ} Hz -> TARGET_SLEW_Q16 {TARGET_SLEW_Q16} = "
          f"{TARGET_SLEW_Q16 * LOOP_HZ / 65536:.5f} m/s^2")
    # The deadband the compensation adds back, from the PWM fact: two switching edges per period, each with the
    # driver's dead time.
    pwm = bg.F["PWM"]
    deadband = 2 * pwm["dead_time_us"] * 1e-6 * pwm["khz"] * 1e3
    same = math.isclose(deadband, DEADBAND_FRACTION)
    ok &= same
    print(f"deadband     PWM {pwm['khz']} kHz, {pwm['dead_time_us']} us -> {deadband:.4f} of duty = "
          f"{deadband * 32768:.1f} Q1.15, written {q15(DEADBAND_FRACTION)}  {'same' if same else 'DIFFERENT'}")
    return 0 if ok else 1


def main(argv):
    if len(argv) >= 2 and argv[1] == "list":
        print("\n".join(CANDIDATES))
        return 0
    if len(argv) == 4 and argv[1] == "apply" and argv[2] in CANDIDATES:
        apply(argv[2], argv[3])
        return 0
    if len(argv) == 3 and argv[1] == "describe" and argv[2] in CANDIDATES:
        print(json.dumps([{"file": f, "what": w} for f, _, _, w in CANDIDATES[argv[2]]], indent=2))
        return 0
    if len(argv) == 2 and argv[1] == "check-gains":
        return check_gains()
    if len(argv) >= 3 and argv[1] in ("apply", "describe") and argv[2] not in CANDIDATES:
        print(f"unknown candidate {argv[2]!r}; candidates: {', '.join(CANDIDATES)}", file=sys.stderr)
        return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
