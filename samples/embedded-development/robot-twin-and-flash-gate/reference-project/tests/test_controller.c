/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "controller.h"
#include "limits.h"
#include "test_support.h"
#include "unity.h"

static controller_t c;
static estimator_t e;
static guard_config_t g;
static guard_flags_t f;

void setUp(void)
{
    controller_reset(&c);
    estimator_reset(&e);
    g = guard_default_config();
    f = (guard_flags_t){0, 0};
}

void tearDown(void)
{
}

static controller_input_t input(double balance_deg)
{
    const controller_input_t in = {0, 0, Q16F(balance_deg), BATTERY_NOMINAL_MV};
    return in;
}

static void test_at_the_balance_angle_and_at_rest_nothing_is_commanded(void)
{
    e.tilt = Q16F(2.0);
    const controller_input_t in = input(2.0);
    controller_step(&c, &e, &in, &g, &f);
    TEST_ASSERT_EQUAL_INT32(0, c.v_cmd);
    TEST_ASSERT_EQUAL_INT16(0, c.duty[0]);
    TEST_ASSERT_EQUAL_INT16(0, c.duty[1]);
}

static void test_leaning_forward_drives_both_wheels_forward(void)
{
    e.tilt = Q16F(3.0);
    const controller_input_t in = input(0.0);
    controller_step(&c, &e, &in, &g, &f);
    TEST_ASSERT_TRUE(c.accel > 0);
    TEST_ASSERT_TRUE(c.torque[0] > 0 && c.torque[1] > 0);
    TEST_ASSERT_TRUE(c.duty[0] > 0 && c.duty[0] == c.duty[1]);
}

static void test_the_balance_angle_from_the_calibration_is_the_setpoint(void)
{
    /* Upright (tilt 0) on a robot that balances at 2 deg leans back from its balance angle: drive backwards. */
    const controller_input_t in = input(2.0);
    controller_step(&c, &e, &in, &g, &f);
    TEST_ASSERT_TRUE(c.accel < 0);
}

static void test_the_guard_limits_what_is_commanded(void)
{
    e.tilt = Q16F(40.0);
    const controller_input_t in = input(0.0);
    for (int i = 0; i < 50; i++) {
        controller_step(&c, &e, &in, &g, &f);
        TEST_ASSERT_TRUE(c.wheel_cmd[0] <= GUARD_SPEED_Q16 && c.wheel_cmd[1] <= GUARD_SPEED_Q16);
        TEST_ASSERT_TRUE(c.torque[0] <= GUARD_TORQUE_Q16 && c.torque[1] <= GUARD_TORQUE_Q16);
    }
    TEST_ASSERT_EQUAL_INT32(GUARD_SPEED_Q16, c.v_cmd);
    TEST_ASSERT_EQUAL_UINT8(1, f.speed_limited);
    TEST_ASSERT_EQUAL_UINT8(1, f.torque_limited);
}

static void test_a_turn_speeds_up_the_right_wheel(void)
{
    controller_input_t in = input(0.0);
    in.target_turn = Q16F(90.0);
    controller_step(&c, &e, &in, &g, &f);
    TEST_ASSERT_TRUE(c.wheel_cmd[1] > c.wheel_cmd[0]);
    /* 90 deg/s x 0.070 m = 0.110 m/s each way. */
    TEST_ASSERT_DOUBLE_WITHIN(0.002, 0.110, TO_F(c.wheel_cmd[1] - c.v_cmd));
}

static void test_a_low_battery_needs_more_duty_for_the_same_torque(void)
{
    e.tilt = Q16F(1.0);
    controller_input_t in = input(0.0);
    controller_step(&c, &e, &in, &g, &f);
    const int16_t nominal = c.duty[0];
    controller_reset(&c);
    in.battery_mv = 6660;
    controller_step(&c, &e, &in, &g, &f);
    TEST_ASSERT_INT_WITHIN(2, nominal * 7400 / 6660, c.duty[0]);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_at_the_balance_angle_and_at_rest_nothing_is_commanded);
    RUN_TEST(test_leaning_forward_drives_both_wheels_forward);
    RUN_TEST(test_the_balance_angle_from_the_calibration_is_the_setpoint);
    RUN_TEST(test_the_guard_limits_what_is_commanded);
    RUN_TEST(test_a_turn_speeds_up_the_right_wheel);
    RUN_TEST(test_a_low_battery_needs_more_duty_for_the_same_torque);
    return UNITY_END();
}
