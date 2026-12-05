/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "estimator.h"
#include "limits.h"
#include "test_support.h"
#include "unity.h"

static const rb1_cal_t no_offsets = {{0, 0, 0}, {0, 0, 0}, 0};

void setUp(void)
{
    host_io_reset();
}

void tearDown(void)
{
}

static void test_the_tilt_starts_from_the_accelerometer(void)
{
    estimator_t e;
    estimator_reset(&e);
    set_tilt(-32.0);
    estimator_update(&e, &host_io.imu, 0, 0, &no_offsets, 0);
    TEST_ASSERT_DOUBLE_WITHIN(0.05, -32.0, TO_F(e.tilt));
}

static void test_the_gyroscope_moves_the_tilt_and_the_accelerometer_pulls_it_back(void)
{
    estimator_t e;
    estimator_reset(&e);
    set_tilt(0.0);
    estimator_update(&e, &host_io.imu, 0, 0, &no_offsets, 0);
    host_io.imu.gyro[1] = 164; /* 10 deg/s, IMU-GYRO */
    for (int i = 0; i < 20; i++) {
        estimator_update(&e, &host_io.imu, 0, 0, &no_offsets, 0);
    }
    TEST_ASSERT_DOUBLE_WITHIN(1e-3, 10.0, TO_F(e.rate));
    /* 0.1 s at 10 deg/s, less what the accelerometer took back: between 0.6 and 1.0 deg. */
    TEST_ASSERT_TRUE(TO_F(e.tilt) > 0.6 && TO_F(e.tilt) < 1.0);
    host_io.imu.gyro[1] = 0;
    for (int i = 0; i < 400; i++) {
        estimator_update(&e, &host_io.imu, 0, 0, &no_offsets, 0);
    }
    TEST_ASSERT_DOUBLE_WITHIN(0.01, 0.0, TO_F(e.tilt));
}

static void test_calibration_offsets_are_removed(void)
{
    const rb1_cal_t cal = {{100, 0, -50}, {0, 33, 0}, 0};
    estimator_t e;
    estimator_reset(&e);
    set_tilt(5.0);
    host_io.imu.accel[0] = (int16_t)(host_io.imu.accel[0] + 100);
    host_io.imu.accel[2] = (int16_t)(host_io.imu.accel[2] - 50);
    host_io.imu.gyro[1] = 33;
    estimator_update(&e, &host_io.imu, 0, 0, &cal, 0);
    TEST_ASSERT_DOUBLE_WITHIN(0.05, 5.0, TO_F(e.tilt));
    TEST_ASSERT_EQUAL_INT32(0, e.rate);
}

static void test_wheel_speed_and_travel_from_the_encoders(void)
{
    estimator_t e;
    estimator_reset(&e);
    set_tilt(0.0);
    estimator_update(&e, &host_io.imu, 0, 0, &no_offsets, 0);
    /* 10 counts per 5 ms on both wheels: 10 x 0.03808 m/s = 0.3808 m/s; 200 cycles move 2000 counts = 0.381 m. */
    for (int i = 1; i <= 200; i++) {
        estimator_update(&e, &host_io.imu, 10 * i, 10 * i, &no_offsets, 0);
    }
    TEST_ASSERT_DOUBLE_WITHIN(0.002, 0.3808, TO_F(e.v));
    TEST_ASSERT_INT32_WITHIN(1, 381, e.travel_mm);
}

static void test_the_axle_s_own_acceleration_does_not_tilt_the_estimate(void)
{
    estimator_t e;
    estimator_reset(&e);
    set_tilt(0.0);
    /* Accelerating forward at 2 m/s^2 adds 2 / 9.81 g on x: 835 LSB. */
    host_io.imu.accel[0] = 835;
    for (int i = 0; i < 100; i++) {
        estimator_update(&e, &host_io.imu, 0, 0, &no_offsets, Q16F(2.0));
    }
    TEST_ASSERT_DOUBLE_WITHIN(0.05, 0.0, TO_F(e.tilt));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_the_tilt_starts_from_the_accelerometer);
    RUN_TEST(test_the_gyroscope_moves_the_tilt_and_the_accelerometer_pulls_it_back);
    RUN_TEST(test_calibration_offsets_are_removed);
    RUN_TEST(test_wheel_speed_and_travel_from_the_encoders);
    RUN_TEST(test_the_axle_s_own_acceleration_does_not_tilt_the_estimate);
    return UNITY_END();
}
