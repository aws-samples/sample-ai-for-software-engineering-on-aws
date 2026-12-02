/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/* The twin's interface: what a harness sees through rb1_fil.h. */
#include <string.h>

#include "rb1_fil.h"
#include "test_support.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static rb1_fil_inputs_t upright(void)
{
    rb1_fil_inputs_t in;
    memset(&in, 0, sizeof in);
    in.accel[2] = 4096;
    in.imu_ok = 1;
    in.battery_mv = 7400;
    return in;
}

static void steps(int n)
{
    for (int i = 0; i < n; i++) {
        rb1_fil_step();
    }
}

static void test_the_harness_sees_self_test_stand_then_balancing(void)
{
    uint8_t cal[RB1_CAL_RECORD_LEN];
    make_cal(0.0, cal);
    TEST_ASSERT_EQUAL_UINT32(RB1_FIL_API_VERSION, rb1_fil_api_version());
    TEST_ASSERT_EQUAL_size_t(sizeof(rb1_fil_inputs_t), rb1_fil_sizeof_inputs());
    TEST_ASSERT_EQUAL_INT(0, rb1_fil_init(cal, sizeof cal));
    rb1_fil_inputs_t in = upright();
    in.accel[0] = 2171; /* on the stand, leaning back 32 deg */
    in.accel[2] = 3474;
    rb1_fil_set_inputs(&in);
    rb1_fil_outputs_t out;
    rb1_fil_step();
    rb1_fil_get_outputs(&out);
    TEST_ASSERT_EQUAL_UINT32(RB1_FIL_MODE_SELFTEST, out.mode);
    TEST_ASSERT_EQUAL_UINT8(0, out.motors_enabled);
    steps(120);
    in = upright();
    rb1_fil_set_inputs(&in);
    steps(200);
    rb1_fil_get_outputs(&out);
    TEST_ASSERT_EQUAL_UINT32(RB1_FIL_MODE_BALANCING, out.mode);
    TEST_ASSERT_EQUAL_UINT8(1, out.motors_enabled);
    TEST_ASSERT_EQUAL_UINT8(0, out.selftest_result);

    uint8_t rx[256];
    const size_t n = rb1_fil_uart_receive(rx, sizeof rx);
    TEST_ASSERT_TRUE(n >= 20);
    TEST_ASSERT_EQUAL_HEX8(0xA5, rx[0]);
    TEST_ASSERT_EQUAL_HEX8(0x30, rx[1]);
}

static void test_a_restart_keeps_the_flash(void)
{
    uint8_t cal[RB1_CAL_RECORD_LEN];
    make_cal(0.0, cal);
    TEST_ASSERT_EQUAL_INT(0, rb1_fil_init(cal, sizeof cal));
    const uint8_t marker[4] = {1, 2, 3, 4};
    TEST_ASSERT_EQUAL_INT(0, rb1_fil_flash_write(FLASH_SECONDARY_OFF, marker, sizeof marker));
    rb1_fil_restart();
    uint8_t back[4];
    TEST_ASSERT_EQUAL_INT(0, rb1_fil_flash_read(FLASH_SECONDARY_OFF, back, sizeof back));
    TEST_ASSERT_EQUAL_HEX8_ARRAY(marker, back, sizeof marker);
    rb1_fil_inputs_t in = upright();
    rb1_fil_set_inputs(&in);
    steps(12);
    rb1_fil_outputs_t out;
    rb1_fil_get_outputs(&out);
    TEST_ASSERT_EQUAL_UINT8(0, out.selftest_result); /* the calibration survived */
}

static void test_a_calibration_larger_than_its_area_is_refused(void)
{
    static uint8_t big[FLASH_CAL_SIZE + 1];
    TEST_ASSERT_EQUAL_INT(-1, rb1_fil_init(big, sizeof big));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_the_harness_sees_self_test_stand_then_balancing);
    RUN_TEST(test_a_restart_keeps_the_flash);
    RUN_TEST(test_a_calibration_larger_than_its_area_is_refused);
    return UNITY_END();
}
