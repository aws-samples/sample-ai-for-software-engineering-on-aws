/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include <math.h>

#include "fixed.h"
#include "limits.h"
#include "test_support.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_gain_multiplies_with_rounding(void)
{
    TEST_ASSERT_EQUAL_INT32(Q16F(1.0), fx_mul_gain(Q16F(0.5), GAIN(16384, 2)));      /* x 2 */
    TEST_ASSERT_EQUAL_INT32(Q16F(-0.25), fx_mul_gain(Q16F(0.5), GAIN(-16384, 0)));   /* x -0.5 */
    TEST_ASSERT_EQUAL_INT32(3, fx_mul_gain(5, GAIN(16384, 0)));                      /* 2.5 rounds away from 0 */
    TEST_ASSERT_EQUAL_INT32(-3, fx_mul_gain(-5, GAIN(16384, 0)));
    TEST_ASSERT_EQUAL_INT32(INT32_MAX, fx_mul_gain(INT32_MAX, GAIN(16384, 2)));      /* saturates */
}

static void test_limits_gains_match_their_design_values(void)
{
    TEST_ASSERT_DOUBLE_WITHIN(1e-3, -1.9160, TO_F(fx_mul_gain(Q16_ONE, K_TILT_GAIN)));
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, -0.14896, TO_F(fx_mul_gain(Q16_ONE, K_RATE_GAIN)));
    TEST_ASSERT_DOUBLE_WITHIN(1e-3, -16.446, TO_F(fx_mul_gain(Q16_ONE, K_SPEED_GAIN)));
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, 1.0 / 0.45, TO_F(fx_mul_gain(Q16_ONE, INV_STALL_GAIN)));
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, 1.0 / 1.26, TO_F(fx_mul_gain(Q16_ONE, INV_NOLOAD_GAIN)));
    TEST_ASSERT_DOUBLE_WITHIN(0.5, 65536.0 / 16.4, fx_mul_gain(1, GYRO_SCALE_GAIN));
}

static void test_clamp_reports_the_limit(void)
{
    uint8_t hit = 0;
    TEST_ASSERT_EQUAL_INT32(100, fx_clamp(100, 200, &hit));
    TEST_ASSERT_EQUAL_UINT8(0, hit);
    TEST_ASSERT_EQUAL_INT32(-200, fx_clamp(-300, 200, &hit));
    TEST_ASSERT_EQUAL_UINT8(1, hit);
}

static void test_atan2_in_all_quadrants(void)
{
    const double angles[] = {0, 1, -1, 30, -32, 45, 60, -60, 89, 91, 135, 179.5, -135, -179.5};
    for (size_t i = 0; i < sizeof angles / sizeof angles[0]; i++) {
        const double a = angles[i] * 3.14159265358979323846 / 180.0;
        const int32_t x = (int32_t)lround(4096.0 * cos(a));
        const int32_t y = (int32_t)lround(4096.0 * sin(a));
        TEST_ASSERT_DOUBLE_WITHIN(0.02, atan2(y, x) * 180.0 / 3.14159265358979323846, TO_F(fx_atan2_deg(y, x)));
    }
    const double back = TO_F(fx_atan2_deg(0, -4096));
    TEST_ASSERT_TRUE(back > 179.99 || back < -179.99);
    TEST_ASSERT_EQUAL_INT32(0, fx_atan2_deg(0, 0));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_gain_multiplies_with_rounding);
    RUN_TEST(test_limits_gains_match_their_design_values);
    RUN_TEST(test_clamp_reports_the_limit);
    RUN_TEST(test_atan2_in_all_quadrants);
    return UNITY_END();
}
