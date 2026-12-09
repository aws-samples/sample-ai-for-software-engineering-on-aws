/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "kat.h"
#include "kat_expected.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_the_expected_value_is_the_host_build_s(void)
{
    /* On a failure after a change to the estimator, the controller or the guard: build-host/tests/rb1_kat >
     * src/kat_expected.h, and commit it with the change. */
    TEST_ASSERT_EQUAL_HEX32(KAT_EXPECTED_CRC, kat_run());
}

static void test_it_is_deterministic(void)
{
    TEST_ASSERT_EQUAL_HEX32(kat_run(), kat_run());
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_the_expected_value_is_the_host_build_s);
    RUN_TEST(test_it_is_deterministic);
    return UNITY_END();
}
