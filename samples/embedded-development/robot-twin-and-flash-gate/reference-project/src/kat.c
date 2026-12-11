/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "kat.h"

#include <string.h>

#include "calibration.h"
#include "controller.h"
#include "estimator.h"
#include "guard.h"
#include "limits.h"
#include "link.h"

/* A fixed pseudo-random sequence (Numerical Recipes' 32-bit LCG), so the inputs are the same on every build. */
#define LCG_A 1664525u
#define LCG_C 1013904223u
#define KAT_SEED 0x52423101u

/* Input ranges, in the HAL's units. */
#define ACCEL_XY_SPAN 3850   /* LSB: up to 0.94 g sideways or along x, tilts beyond +-70 deg */
#define ACCEL_Y_SPAN 400
#define ACCEL_Z_MID 1400
#define ACCEL_Z_SPAN 2700
#define GYRO_SPAN 8200       /* LSB: 500 deg/s */
#define ENC_STEP_SPAN 60     /* counts per cycle: 2.3 m/s */
#define ENC_DRIFT 30         /* counts per cycle on average, so the travel reaches 1.4 m and its products are large */
#define BATTERY_EMPTY_MV 6600
#define BATTERY_HALF_SPAN_MV 900
#define CAL_BALANCE_Q16 112640 /* 1.71875 deg */

static uint32_t next(uint32_t *s)
{
    *s = *s * LCG_A + LCG_C;
    return *s;
}

/* A value in [-span, span]: the generator's 32 bits scaled to the width, so every span is covered evenly. */
static int32_t spread(uint32_t *s, int32_t span)
{
    const uint64_t width = (uint64_t)span * 2u + 1u;
    return (int32_t)(((uint64_t)next(s) * width) >> 32) - span;
}

static uint32_t feed(uint32_t crc, int32_t v)
{
    uint8_t b[4];
    link_put_u32(b, (uint32_t)v);
    return rb1_crc32_update(crc, b, sizeof b);
}

static const rb1_cal_t kat_cal = {{17, -5, -23}, {3, -11, 7}, CAL_BALANCE_Q16};

void kat_start(kat_t *k)
{
    memset(k, 0, sizeof *k);
    estimator_reset(&k->est);
    controller_reset(&k->ctl);
    k->seed = KAT_SEED;
    k->crc = UINT32_MAX;
}

/* The ranges cover the robot's whole operating envelope and beyond it, so saturation and the guard are reached: tilt
 * beyond +-70 deg from the accelerometer, rates up to +-500 deg/s, wheel steps up to +-60 counts per cycle, the battery
 * from empty to full, and drive targets beyond the guard. In the last KAT_ZERO_TARGET_CYCLES cycles the drive target
 * is zero while the other inputs keep moving, so the controller works without a drive target, as after a push or a
 * stop. Every value is drawn in a fixed order, one statement each, and the drive target is drawn in those cycles too,
 * so the sequence of the other inputs does not change. */
bool kat_step(kat_t *k, uint32_t cycles)
{
    const guard_config_t guard = guard_default_config();
    for (uint32_t n = 0; n < cycles && k->done < KAT_CYCLES; n++, k->done++) {
        hal_imu_raw_t imu;
        memset(&imu, 0, sizeof imu);
        imu.accel[0] = (int16_t)spread(&k->seed, ACCEL_XY_SPAN);
        imu.accel[1] = (int16_t)spread(&k->seed, ACCEL_Y_SPAN);
        imu.accel[2] = (int16_t)(ACCEL_Z_MID + spread(&k->seed, ACCEL_Z_SPAN));
        imu.gyro[0] = (int16_t)spread(&k->seed, GYRO_SPAN);
        imu.gyro[1] = (int16_t)spread(&k->seed, GYRO_SPAN);
        imu.gyro[2] = (int16_t)spread(&k->seed, GYRO_SPAN);
        k->enc[0] += ENC_DRIFT + spread(&k->seed, ENC_STEP_SPAN);
        k->enc[1] += ENC_DRIFT + spread(&k->seed, ENC_STEP_SPAN);
        const int32_t target_speed = spread(&k->seed, 2 * GUARD_SPEED_Q16);
        const int32_t target_turn = spread(&k->seed, 2 * GUARD_TURN_Q16);
        const int32_t battery_mv = BATTERY_EMPTY_MV + BATTERY_HALF_SPAN_MV + spread(&k->seed, BATTERY_HALF_SPAN_MV);
        const controller_input_t in = {
            .target_speed = k->done >= KAT_CYCLES - KAT_ZERO_TARGET_CYCLES ? 0 : target_speed,
            .target_turn = target_turn,
            .balance_angle = kat_cal.balance_angle,
            .battery_mv = (uint16_t)battery_mv,
        };
        guard_flags_t flags = {0, 0};
        estimator_update(&k->est, &imu, k->enc[0], k->enc[1], &kat_cal, k->ctl.accel);
        controller_step(&k->ctl, &k->est, &in, &guard, &flags);

        k->crc = feed(k->crc, k->est.tilt);
        k->crc = feed(k->crc, k->est.rate);
        k->crc = feed(k->crc, k->est.v);
        k->crc = feed(k->crc, k->est.travel_mm);
        k->crc = feed(k->crc, k->ctl.v_cmd);
        k->crc = feed(k->crc, k->ctl.accel);
        for (int w = 0; w < 2; w++) {
            k->crc = feed(k->crc, k->ctl.wheel_cmd[w]);
            k->crc = feed(k->crc, k->ctl.torque[w]);
            k->crc = feed(k->crc, k->ctl.duty[w]);
        }
        k->crc = feed(k->crc, flags.speed_limited | (flags.torque_limited << 1));
    }
    return k->done >= KAT_CYCLES;
}

uint32_t kat_result(const kat_t *k)
{
    return ~k->crc;
}

uint32_t kat_run(void)
{
    kat_t k;
    kat_start(&k);
    (void)kat_step(&k, KAT_CYCLES);
    return kat_result(&k);
}
