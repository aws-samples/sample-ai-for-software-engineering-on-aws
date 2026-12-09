#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Candidate firmwares for the twin's push sweep (build plan item 3): answer keys, for facilitators only.

Each candidate is a list of exact text edits against a copy of reference-project/. Every edit must match exactly once,
or the script stops. make-candidates.sh copies the project, applies a candidate with this script, regenerates the
known-answer value and builds it like the real firmware.

  baseline         the current release, no edits
  travel-term      a correct design: the balance law gains the commanded position x_cmd (REQ-RB1-007)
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
        "/* With a travel term (REQ-RB1-007): the regulator's state also has the commanded position x_cmd, so that the\n"
        " * robot goes back towards where it was after a push. Weights: 4 deg, 160 deg/s, 0.40 m/s, 0.040 m and 4 m/s^2\n"
        " * cost the same, design choices. */\n"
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
    "#define K_SPEED_GAIN GAIN(-16841, 5) /* design choice: -16.446 m/s^2 per m/s of commanded speed above the target */\n"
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
    "    /* The commanded position relative to the target's own: what the robot has been commanded to travel beyond its\n"
    "     * drive target, bounded so that holding it against an obstacle does not wind it up. */\n"
    "    uint8_t unused = 0;\n"
    "    c->x_cmd = fx_clamp(fx_sat32((int64_t)c->x_cmd + ((int64_t)c->v_cmd - target) / LOOP_HZ), X_CMD_LIMIT_Q16,\n"
    "                        &unused);\n"
)

LIMITS = "src/limits.h"
CTL_H = "src/controller.h"
CTL_C = "src/controller.c"
T_FIXED = "tests/test_fixed.c"
T_CTL = "tests/test_controller.c"

# (file, old, new, what): `old` must occur exactly once in the file when the edit is applied.
TRAVEL_TERM = [
    (LIMITS, BASELINE_GAIN_TEXT, GAINS_TEXT + POS_GAIN_TEXT + X_LIMIT_TEXT,
     "gains of the 4-state regulator; K_POS_GAIN and the x_cmd bound added"),
    (CTL_H, " * The current firmware has no position term, so a push makes the robot travel until its speed is back to zero.\n",
     " * The balance law also weighs the commanded position x_cmd, so after a push the robot goes back towards where it\n"
     " * was instead of travelling until its speed is back to zero.\n",
     "header comment: the position term"),
    (CTL_H, "    q16_t v_cmd;       /* commanded speed of the axle, m/s, integrated */\n",
     "    q16_t v_cmd;       /* commanded speed of the axle, m/s, integrated */\n"
     "    q16_t x_cmd;       /* commanded position beyond the drive target's, m, integrated, within X_CMD_LIMIT_Q16 */\n",
     "controller_t gains x_cmd (zeroed by controller_reset, which start_balancing calls)"),
    (CTL_C, BASELINE_LAW, TRAVEL_LAW, "balance law with K_POS_GAIN * x_cmd; x_cmd integrated and bounded"),
    (T_FIXED,
     "    TEST_ASSERT_DOUBLE_WITHIN(1e-3, -1.9160, TO_F(fx_mul_gain(Q16_ONE, K_TILT_GAIN)));\n"
     "    TEST_ASSERT_DOUBLE_WITHIN(1e-4, -0.14896, TO_F(fx_mul_gain(Q16_ONE, K_RATE_GAIN)));\n"
     "    TEST_ASSERT_DOUBLE_WITHIN(1e-3, -16.446, TO_F(fx_mul_gain(Q16_ONE, K_SPEED_GAIN)));\n",
     f"    TEST_ASSERT_DOUBLE_WITHIN(1e-3, {value(TRAVEL_GAINS['K_TILT_GAIN']):.4f}, "
     "TO_F(fx_mul_gain(Q16_ONE, K_TILT_GAIN)));\n"
     f"    TEST_ASSERT_DOUBLE_WITHIN(1e-4, {value(TRAVEL_GAINS['K_RATE_GAIN']):.5f}, "
     "TO_F(fx_mul_gain(Q16_ONE, K_RATE_GAIN)));\n"
     f"    TEST_ASSERT_DOUBLE_WITHIN(1e-3, {value(TRAVEL_GAINS['K_SPEED_GAIN']):.3f}, "
     "TO_F(fx_mul_gain(Q16_ONE, K_SPEED_GAIN)));\n"
     f"    TEST_ASSERT_DOUBLE_WITHIN(1e-3, {value(TRAVEL_GAINS['K_POS_GAIN']):.3f}, "
     "TO_F(fx_mul_gain(Q16_ONE, K_POS_GAIN)));\n",
     "the gains' design values are the new design's, and K_POS_GAIN's is checked"),
    (T_CTL, "static void test_a_turn_speeds_up_the_right_wheel(void)\n",
     "static void test_the_commanded_position_integrates_and_is_bounded(void)\n"
     "{\n"
     "    e.tilt = Q16F(40.0);\n"
     "    const controller_input_t in = input(0.0);\n"
     "    controller_step(&c, &e, &in, &g, &f);\n"
     "    TEST_ASSERT_TRUE(c.v_cmd > 0);\n"
     "    TEST_ASSERT_EQUAL_INT32(c.v_cmd / LOOP_HZ, c.x_cmd); /* one cycle at v_cmd, from zero */\n"
     "    for (int i = 0; i < 2 * LOOP_HZ; i++) {\n"
     "        controller_step(&c, &e, &in, &g, &f);\n"
     "    }\n"
     "    TEST_ASSERT_EQUAL_INT32(X_CMD_LIMIT_Q16, c.x_cmd);\n"
     "    controller_reset(&c);\n"
     "    TEST_ASSERT_EQUAL_INT32(0, c.x_cmd);\n"
     "}\n"
     "\n"
     "static void test_a_turn_speeds_up_the_right_wheel(void)\n",
     "new test: x_cmd integrates the commanded speed, stops at its bound, is zeroed by controller_reset"),
    (T_CTL, "    RUN_TEST(test_a_turn_speeds_up_the_right_wheel);\n",
     "    RUN_TEST(test_the_commanded_position_integrates_and_is_bounded);\n"
     "    RUN_TEST(test_a_turn_speeds_up_the_right_wheel);\n",
     "runs the new test"),
]

CAPPED_RECOVERY = TRAVEL_TERM + [
    (LIMITS, X_LIMIT_TEXT,
     X_LIMIT_TEXT + f"#define RECOVERY_SPEED_Q16 {q16(RECOVERY_SPEED_M_S)}     /* design choice: commanded speed within "
     "0.40 m/s without a drive target */\n",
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
    (T_CTL, "    TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16, c.v_cmd);\n",
     "    /* Without a drive target the recovery limit is the lower one. */\n"
     "    TEST_ASSERT_EQUAL_INT32(RECOVERY_SPEED_Q16, c.v_cmd);\n",
     "the guard test expects the recovery limit, the lower one, with no drive target"),
]

LONG_POS = (
    "/* The position term in Q16.16 m/s^2: x_cmd (Q16.16 m) times K_POS_Q16 (Q16.16 m/s^2 per m), rounded to nearest. */\n"
    "static q16_t pos_term(q16_t x)\n"
    "{\n"
    "    const long p = (long)x * K_POS_Q16;\n"
    "    return (q16_t)((p >= 0 ? p + Q16_ONE / 2 : p - Q16_ONE / 2) / Q16_ONE);\n"
    "}\n"
    "\n"
    "void controller_step("
)


def _swap(edits, file, old_prefix, new):
    """edits with the one edit of `file` whose `new` text starts with old_prefix replaced by `new` (file, old, new, what)."""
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
                       f"{value(TRAVEL_GAINS['K_POS_GAIN']):.3f} m/s^2 per m of commanded position x_cmd, in Q16.16 */\n"
                       + X_LIMIT_TEXT,
                       "gains of the 4-state regulator; the position gain as K_POS_Q16 (Q16.16), and the x_cmd bound"))
LONG_MULTIPLY = _swap(LONG_MULTIPLY, CTL_C, TRAVEL_LAW,
                      (CTL_C, BASELINE_LAW, TRAVEL_LAW.replace("fx_mul_gain(c->x_cmd, K_POS_GAIN)", "pos_term(c->x_cmd)"),
                       "balance law with pos_term(x_cmd); x_cmd integrated and bounded"))
LONG_MULTIPLY = _swap(LONG_MULTIPLY, T_FIXED, "    TEST_ASSERT_DOUBLE_WITHIN(1e-3, " + f"{value(TRAVEL_GAINS['K_TILT_GAIN']):.4f}",
                      (T_FIXED, TRAVEL_TERM[4][1],
                       TRAVEL_TERM[4][2].replace("TO_F(fx_mul_gain(Q16_ONE, K_POS_GAIN))", "TO_F(K_POS_Q16)"),
                       "the gains' design values are the new design's, and K_POS_Q16's is checked"))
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
    compare("travel-term", {"K_TILT_GAIN": kc[0] * per_deg, "K_RATE_GAIN": kc[1] * per_deg, "K_SPEED_GAIN": kc[2],
                            "K_POS_GAIN": kc[3]}, TRAVEL_GAINS)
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
