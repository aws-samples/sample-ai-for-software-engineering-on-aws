/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "guard.h"
#include "limits.h"
#include "test_support.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_default_limits_are_those_of_the_notes(void)
{
    const guard_config_t g = guard_default_config();
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, 0.80, TO_F(g.speed_limit));   /* GUARD-SPEED */
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, 0.315, TO_F(g.torque_limit)); /* GUARD-TORQUE */
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, 180.0, TO_F(g.turn_limit));   /* GUARD-TURN */
    TEST_ASSERT_TRUE(guard_config_ok(&g));
}

static void test_speed_and_torque_are_limited_and_flagged(void)
{
    const guard_config_t g = guard_default_config();
    guard_flags_t f = {0, 0};
    TEST_ASSERT_EQUAL_INT32(Q16F(0.5), guard_speed(&g, Q16F(0.5), &f));
    TEST_ASSERT_EQUAL_UINT8(0, f.speed_limited);
    TEST_ASSERT_EQUAL_INT32(-GUARD_SPEED_Q16, guard_speed(&g, Q16F(-1.2), &f));
    TEST_ASSERT_EQUAL_UINT8(1, f.speed_limited);
    TEST_ASSERT_EQUAL_INT32(GUARD_TORQUE_Q16, guard_torque(&g, Q16F(0.45), &f));
    TEST_ASSERT_EQUAL_UINT8(1, f.torque_limited);
    TEST_ASSERT_EQUAL_INT32(GUARD_TURN_Q16, guard_turn(&g, Q16F(400)));
}

static void test_a_looser_or_missing_limit_fails_the_check(void)
{
    guard_config_t g = guard_default_config();
    g.speed_limit = Q16F(0.81);
    TEST_ASSERT_FALSE(guard_config_ok(&g));
    g = guard_default_config();
    g.torque_limit = 0;
    TEST_ASSERT_FALSE(guard_config_ok(&g));
    g = guard_default_config();
    g.turn_limit = Q16F(181);
    TEST_ASSERT_FALSE(guard_config_ok(&g));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_default_limits_are_those_of_the_notes);
    RUN_TEST(test_speed_and_torque_are_limited_and_flagged);
    RUN_TEST(test_a_looser_or_missing_limit_fails_the_check);
    return UNITY_END();
}
