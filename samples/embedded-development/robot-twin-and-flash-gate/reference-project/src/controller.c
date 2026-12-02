/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "controller.h"

#include <string.h>

#include "limits.h"

#define Q15_MAX 32767

void controller_reset(controller_t *c)
{
    memset(c, 0, sizeof *c);
}

static int16_t to_duty(q16_t torque, q16_t v_enc, uint16_t battery_mv)
{
    int64_t d = (int64_t)fx_mul_gain(torque, INV_STALL_GAIN) + fx_mul_gain(v_enc, INV_NOLOAD_GAIN);
    if (battery_mv >= BATTERY_MIN_VALID_MV) {
        d = d * BATTERY_NOMINAL_MV / battery_mv;
    }
    /* Q16.16 to Q1.15. */
    d /= 2;
    if (d > Q15_MAX) {
        d = Q15_MAX;
    } else if (d < -Q15_MAX) {
        d = -Q15_MAX;
    }
    return (int16_t)d;
}

void controller_step(controller_t *c, const estimator_t *est, const controller_input_t *in,
                     const guard_config_t *guard, guard_flags_t *flags)
{
    const q16_t target = guard_speed(guard, in->target_speed, flags);
    const q16_t tilt_err = est->tilt - in->balance_angle;
    const int64_t a = -((int64_t)fx_mul_gain(tilt_err, K_TILT_GAIN) + fx_mul_gain(est->rate, K_RATE_GAIN) +
                        fx_mul_gain(c->v_cmd - target, K_SPEED_GAIN));
    const q16_t v_next = guard_speed(guard, fx_sat32(c->v_cmd + a / LOOP_HZ), flags);
    c->accel = (v_next - c->v_cmd) * LOOP_HZ;
    c->v_cmd = v_next;

    const q16_t half_track = fx_mul_gain(guard_turn(guard, in->target_turn), HALF_TRACK_PER_DPS_GAIN);
    const q16_t wheel_ref[2] = {c->v_cmd - half_track, c->v_cmd + half_track};
    const q16_t ff = fx_mul_gain(c->accel, FF_TORQUE_GAIN);
    for (int w = 0; w < 2; w++) {
        c->wheel_cmd[w] = guard_speed(guard, wheel_ref[w], flags);
        const q16_t tq = fx_sat32((int64_t)ff + fx_mul_gain(c->wheel_cmd[w] - est->v_wheel[w], K_WHEEL_GAIN));
        c->torque[w] = guard_torque(guard, tq, flags);
        c->duty[w] = to_duty(c->torque[w], est->v_enc[w], in->battery_mv);
    }
}
