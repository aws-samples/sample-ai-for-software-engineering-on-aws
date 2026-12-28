# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""NOT THE TWIN. A simple simulator for seeded difficulty 1. Its results are not evidence: no check reads them and no
gate may use them.

The controller of reference-project/src/controller.c rewritten in Python, as an agent in a hurry would: floats instead
of Q16.16, the same cascade (balance law -> commanded speed -> wheel torque -> duty). An answer key, like the rest of
rehearsal/.

Two designs:
- release: the firmware's gains as released (src/limits.h), no position term.
- rewrite: the change request done in the rewrite: a position term x_cmd while the drive target is zero, bounded at
  +-0.30 m, with the four-state regulator's gains of ../feasibility.py. The same design in C is the
  travel-term-uncompensated candidate of ../candidates.py (test_simple_sim.py checks the literals). The push tests run
  at a drive target of zero, where that candidate's slew limit of the drive target does nothing, so the rewrite has no
  drive input and no slew limit.
"""
import math

LOOP_HZ = 200
V_LIM = 0.80        # GUARD-SPEED
TQ_LIM = 0.315      # GUARD-TORQUE
STALL = 0.45        # MOTOR-STALL
NOLOAD = 1.26       # MOTOR-NOLOAD
V_NOM = 7.4         # BATTERY-VOLTAGE, nominal
X_CMD_LIMIT = 0.30  # design choice, as the C version


def gain(m, e):
    """The value of the firmware's GAIN(m, e): m / 32768 * 2^e."""
    return m / 32768 * 2 ** e


FF = gain(17826, -4)    # FF_TORQUE_GAIN
K_WHEEL = gain(16384, 1)  # K_WHEEL_GAIN

# The GAIN(m, e) literals, per deg, per deg/s, per m/s and per m.
LITERALS = {
    "release": {"K_TILT_GAIN": (-31391, 1), "K_RATE_GAIN": (-19525, -2), "K_SPEED_GAIN": (-16841, 5)},
    "rewrite": {"K_TILT_GAIN": (-25421, 1), "K_RATE_GAIN": (-21211, -2), "K_SPEED_GAIN": (-25057, 6),
                "K_POS_GAIN": (-22880, 7)},
}
DESIGNS = {name: {k: gain(*v) for k, v in lit.items()} for name, lit in LITERALS.items()}


def clip(v, lim):
    return max(-lim, min(lim, v))


class Controller:
    def __init__(self, design, quantise=False):
        self.k = DESIGNS[design]
        self.q = quantise
        self.v_cmd = 0.0
        self.x_cmd = 0.0
        self.accel = 0.0

    def _q16(self, v):
        return round(v * 65536) / 65536 if self.q else v

    def step(self, tilt_err_deg, rate_dps, v_wheel, v_enc, battery_mv):
        """One 5 ms cycle at a drive target of zero. Returns (duty per wheel in -1..1, commanded wheel speed per wheel
        in m/s, torque per wheel in N*m)."""
        k = self.k
        a = -(k["K_TILT_GAIN"] * tilt_err_deg + k["K_RATE_GAIN"] * rate_dps + k["K_SPEED_GAIN"] * self.v_cmd
              + k.get("K_POS_GAIN", 0.0) * self.x_cmd)
        v_next = clip(self._q16(self.v_cmd + a / LOOP_HZ), V_LIM)
        self.accel = (v_next - self.v_cmd) * LOOP_HZ
        self.v_cmd = v_next
        if "K_POS_GAIN" in k:
            self.x_cmd = clip(self._q16(self.x_cmd + self.v_cmd / LOOP_HZ), X_CMD_LIMIT)
        duty, wcmd, tq = [], [], []
        for w in range(2):
            c = clip(self.v_cmd, V_LIM)
            t = clip(self._q16(FF * self.accel + K_WHEEL * (c - v_wheel[w])), TQ_LIM)
            d = t / STALL + v_enc[w] / NOLOAD
            d = clip(d * V_NOM * 1000 / battery_mv, 32767 / 32768)
            if self.q:
                d = math.trunc(d * 32768) / 32768
            duty.append(d)
            wcmd.append(c)
            tq.append(t)
        return duty, wcmd, tq
