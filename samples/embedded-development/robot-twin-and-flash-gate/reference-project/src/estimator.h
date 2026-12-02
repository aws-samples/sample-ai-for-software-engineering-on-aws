/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/* Tilt and wheel speed estimation from the IMU and the encoders, once per loop cycle [RB1-NOTES p.4 §3.1]. */
#ifndef RB1_ESTIMATOR_H
#define RB1_ESTIMATOR_H

#include <stdbool.h>
#include <stdint.h>

#include "calibration.h"
#include "fixed.h"
#include "hal.h"

typedef struct {
    bool started;
    q16_t tilt;        /* deg, positive leaning forward */
    q16_t rate;        /* deg/s */
    q16_t v_enc[2];    /* m/s, each wheel relative to the body, filtered */
    q16_t v_wheel[2];  /* m/s, each wheel over the floor */
    q16_t v;           /* m/s, the axle over the floor */
    int32_t enc_prev[2];
    int32_t enc_start; /* mean count at start, for the travel */
    q16_t tilt_start;
    int32_t accel_f[2];     /* filtered accelerometer x and z, LSB x ACCEL_FILTER_FRAC, the axle's acceleration
                             * removed */
    int16_t gyro_rest_bias; /* LSB, measured at rest in the self-test, on top of the calibration's bias */
    int32_t travel_mm;
} estimator_t;

void estimator_reset(estimator_t *e);

/* The tilt the accelerometer alone gives, with the calibration's offsets removed. */
q16_t estimator_accel_tilt(const hal_imu_raw_t *imu, const rb1_cal_t *cal);

/* accel is the axle acceleration the controller commanded in the last cycle (m/s^2): the IMU on the body also feels
 * it, and without removing it the tilt estimate would follow the wheels' own acceleration. */
void estimator_update(estimator_t *e, const hal_imu_raw_t *imu, int32_t enc_left, int32_t enc_right,
                      const rb1_cal_t *cal, q16_t accel);

#endif
