/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "estimator.h"

#include <string.h>

#include "limits.h"

/* Complementary filter: the gyroscope over one loop cycle, corrected towards the accelerometer's tilt with a time
 * constant of 50 cycles (0.25 s). Design choice; the IMU is 0.050 m above the axle (IMU-MOUNT), so the accelerometer
 * also sees the body's own acceleration and is trusted only slowly. */
#define ACCEL_BLEND_CYCLES 50

void estimator_reset(estimator_t *e)
{
    memset(e, 0, sizeof *e);
}

q16_t estimator_accel_tilt(const hal_imu_raw_t *imu, const rb1_cal_t *cal)
{
    const int32_t ax = (int32_t)imu->accel[0] - cal->accel_offset[0];
    const int32_t az = (int32_t)imu->accel[2] - cal->accel_offset[2];
    /* Leaning forward by t, the accelerometer reads x = -g sin t and z = g cos t. */
    return fx_atan2_deg(-ax, az);
}

static int32_t travel_mm(const estimator_t *e, int32_t mean_count)
{
    /* The axle moves by the wheels' rotation relative to the body plus the body's own rotation. */
    const int64_t um = (int64_t)(mean_count - e->enc_start) * TRAVEL_UM_PER_COUNT_X10 / 10 +
                       (int64_t)(e->tilt - e->tilt_start) * TRAVEL_UM_PER_DEG / Q16_ONE;
    return (int32_t)(um / 1000);
}

void estimator_update(estimator_t *e, const hal_imu_raw_t *imu, int32_t enc_left, int32_t enc_right,
                      const rb1_cal_t *cal, q16_t accel)
{
    /* Leaning forward by t and accelerating forward by a, the accelerometer reads x = -g sin t + a cos t; remove a
     * (cos t is close to 1 while balancing), then filter against what is left of the wheels' vibration. */
    const int32_t a_lsb = fx_mul_gain(accel, ACCEL_LSB_PER_MS2_GAIN) / Q16_ONE;
    const int32_t ax = (int32_t)imu->accel[0] - cal->accel_offset[0] - a_lsb;
    const int32_t az = (int32_t)imu->accel[2] - cal->accel_offset[2];
    if (!e->started) {
        e->accel_f[0] = ax * ACCEL_FILTER_FRAC;
        e->accel_f[1] = az * ACCEL_FILTER_FRAC;
    } else {
        e->accel_f[0] += (ax * ACCEL_FILTER_FRAC - e->accel_f[0]) / ACCEL_FILTER_CYCLES;
        e->accel_f[1] += (az * ACCEL_FILTER_FRAC - e->accel_f[1]) / ACCEL_FILTER_CYCLES;
    }
    const q16_t accel_tilt = fx_atan2_deg(-e->accel_f[0], e->accel_f[1]);
    e->rate = fx_mul_gain((int32_t)imu->gyro[1] - cal->gyro_bias[1] - e->gyro_rest_bias, GYRO_SCALE_GAIN);
    const int32_t enc[2] = {enc_left, enc_right};

    if (!e->started) {
        e->started = true;
        e->tilt = accel_tilt;
        e->tilt_start = accel_tilt;
        e->enc_prev[0] = enc_left;
        e->enc_prev[1] = enc_right;
        e->enc_start = (int32_t)(((int64_t)enc_left + enc_right) / 2);
    } else {
        e->tilt += e->rate / LOOP_HZ;
        e->tilt += (accel_tilt - e->tilt) / ACCEL_BLEND_CYCLES;
    }

    const q16_t v_body = fx_mul_gain(e->rate, R_PER_DEG_GAIN);
    for (int w = 0; w < 2; w++) {
        /* The difference of two cumulative counts, correct across their wrap. */
        const int32_t counts = (int32_t)((uint32_t)enc[w] - (uint32_t)e->enc_prev[w]);
        const q16_t raw = counts * SPEED_PER_COUNT_Q16;
        e->enc_prev[w] = enc[w];
        /* One-pole filters against the encoder's 0.038 m/s steps, on the speed over the floor (relative rotation
         * plus the body's rotation, filtered together so neither leads the other) and on the relative speed for the
         * back-EMF. Design choice. */
        e->v_enc[w] += (raw - e->v_enc[w]) / SPEED_FILTER_CYCLES;
        e->v_wheel[w] += (raw + v_body - e->v_wheel[w]) / SPEED_FILTER_CYCLES;
    }
    e->v = (e->v_wheel[0] + e->v_wheel[1]) / 2;
    e->travel_mm = travel_mm(e, (int32_t)(((int64_t)enc_left + enc_right) / 2));
}
