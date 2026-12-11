/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "calibration.h"
#include "test_support.h"
#include "unity.h"

void setUp(void)
{
    host_io_reset();
}

void tearDown(void)
{
}

static void test_crc32_check_value(void)
{
    TEST_ASSERT_EQUAL_HEX32(0xCBF43926u, rb1_crc32((const uint8_t *)"123456789", 9));
}

static void test_a_good_record_is_read_from_the_calibration_area(void)
{
    setup_io(1.75, 0);
    rb1_cal_t cal;
    TEST_ASSERT_TRUE(rb1_cal_load(&cal));
    TEST_ASSERT_EQUAL_INT32(Q16F(1.75), cal.balance_angle);
}

static void test_a_damaged_or_erased_record_is_refused(void)
{
    uint8_t rec[RB1_CAL_RECORD_LEN];
    make_cal(1.75, rec);
    rec[21] ^= 0x10u;
    rb1_cal_t cal;
    TEST_ASSERT_FALSE(rb1_cal_parse(rec, sizeof rec, &cal));
    TEST_ASSERT_EQUAL_INT32(0, cal.balance_angle);
    host_io_reset();
    TEST_ASSERT_FALSE(rb1_cal_load(&cal));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_crc32_check_value);
    RUN_TEST(test_a_good_record_is_read_from_the_calibration_area);
    RUN_TEST(test_a_damaged_or_erased_record_is_refused);
    return UNITY_END();
}
