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
                   to stand still) and held at zero while there is one. Drive limit on the planar model: it falls on a
                   step of the drive target to 0.78 m/s or more (GUARD-SPEED is 0.80 m/s); see drive.py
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
    (T_CTL, TURN_TEST, POSITION_TESTS + TURN_TEST,
     "new tests: x_cmd integrates without a target, is bounded, held at 0 with a target, zeroed by controller_reset; "
     "its term's sign"),
    (T_CTL, RUN_TURN_TEST,
     "    RUN_TEST(test_the_commanded_position_integrates_and_is_bounded);\n"
     "    RUN_TEST(test_the_commanded_position_alone_has_the_regulators_sign);\n" + RUN_TURN_TEST,
     "runs the new tests"),
]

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

CANDIDATES = {
    "baseline": [],
    "travel-term": TRAVEL_TERM,
    "capped-recovery": CAPPED_RECOVERY,
    "long-multiply": LONG_MULTIPLY,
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
