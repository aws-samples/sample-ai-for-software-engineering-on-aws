/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include <string.h>

#include "firmware.h"
#include "link.h"
#include "test_support.h"
#include "unity.h"

static firmware_t fw;
static const uint8_t magic[16] = {
    0x77, 0xc2, 0x95, 0xf3, 0x60, 0xd2, 0xef, 0x7f, 0x35, 0x52, 0x50, 0x0f, 0x2c, 0xb6, 0x79, 0x80,
};
#define SLOT_END (FLASH_PRIMARY_OFF + FLASH_SLOT_SIZE)

/* A trial start on its stand, as after a flash [RB1-NOTES p.6 §5.4, p.7 §6.1]. */
void setUp(void)
{
    setup_io(1.5, -32.0);
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    fw_init(&fw);
}

void tearDown(void)
{
}

static uint32_t read_register(uint8_t reg)
{
    host_io.tx_len = 0;
    send_frame(LINK_READ, &reg, 1);
    step(&fw, 1);
    uint8_t pl[LINK_MAX_PAYLOAD];
    TEST_ASSERT_EQUAL_INT(5, last_sent(LINK_VALUE, pl));
    TEST_ASSERT_EQUAL_UINT8(reg, pl[0]);
    return (uint32_t)link_get_u16(pl + 1) | ((uint32_t)link_get_u16(pl + 3) << 16);
}

static void enable_motion(void)
{
    const uint8_t on = 1;
    send_frame(LINK_MOTION, &on, 1);
    step(&fw, 1);
}

/* Self-test, the stand, then stood up: balancing. */
static void stand_up(void)
{
    pass_selftest(&fw);
    step(&fw, STAND_HOLD_TICKS);
    set_tilt(1.5);
    step(&fw, 200);
    TEST_ASSERT_EQUAL_INT(MODE_BALANCING, fw.mode);
}

static void test_the_timings_are_those_of_the_facts(void)
{
    TEST_ASSERT_EQUAL_INT(300000, FALL_STOP_TICKS * LOOP_PERIOD_US);       /* FALL-STOP 0.3 s */
    TEST_ASSERT_EQUAL_INT(500000, LINK_TIMEOUT_TICKS * LOOP_PERIOD_US);    /* LINK-TIMEOUT 500 ms */
    TEST_ASSERT_EQUAL_INT(20000, TELEMETRY_PERIOD_TICKS * LOOP_PERIOD_US); /* TELEMETRY 20 ms */
    TEST_ASSERT_EQUAL_INT(LOOP_PERIOD_US * LOOP_HZ, 1000000);              /* LOOP-PERIOD */
    /* SELF-TEST within 2 s, with the known-answer test at one pass of the main loop per cycle, its slowest. */
    TEST_ASSERT_TRUE((SELFTEST_CYCLES + 1 + KAT_CYCLES / KAT_CYCLES_PER_PASS) * LOOP_PERIOD_US < 2000000);
}

static void test_the_self_test_passes_confirms_the_image_and_leaves_motion_disabled(void)
{
    TEST_ASSERT_TRUE(fw.trial);
    TEST_ASSERT_FALSE(fw.motion_enabled);
    TEST_ASSERT_FALSE(host_io.motors_enabled);
    TEST_ASSERT_EQUAL_INT(MODE_IDLE, pass_selftest(&fw));
    TEST_ASSERT_EQUAL_UINT8(0, fw.selftest_result);
    TEST_ASSERT_EQUAL_HEX8(0x01, host_io.flash[SLOT_END - 24]);
    TEST_ASSERT_FALSE(host_io.motors_enabled);
    TEST_ASSERT_EQUAL_UINT32(0, read_register(REG_SELFTEST));
    TEST_ASSERT_EQUAL_UINT32(5000, read_register(REG_LOOP_PERIOD));
}

static void test_a_slow_loop_fails_the_trial_and_the_board_resets_unconfirmed(void)
{
    step(&fw, 1);
    host_io.time_us += 400; /* one period 400 us late */
    step(&fw, SELFTEST_CYCLES);
    TEST_ASSERT_EQUAL_INT(MODE_HALTED, fw.mode);
    TEST_ASSERT_EQUAL_UINT32(ST_LOOP_PERIOD, read_register(REG_SELFTEST));
    TEST_ASSERT_EQUAL_HEX8(0xff, host_io.flash[SLOT_END - 24]);
    step(&fw, SELFTEST_FAIL_RESET_TICKS - 3);
    TEST_ASSERT_FALSE(host_io.reset_requested);
    step(&fw, 2);
    TEST_ASSERT_TRUE(host_io.reset_requested);
    TEST_ASSERT_FALSE(host_io.motors_enabled);
}

static void test_a_failed_confirmation_halts_and_resets(void)
{
    host_io.flash_write_fails = true;
    pass_selftest(&fw);
    step(&fw, 1);
    TEST_ASSERT_EQUAL_INT(MODE_HALTED, fw.mode);
    TEST_ASSERT_EQUAL_UINT8(ST_CONFIRM, fw.selftest_result);
    step(&fw, SELFTEST_FAIL_RESET_TICKS);
    TEST_ASSERT_TRUE(host_io.reset_requested);
}

static void test_without_a_trial_a_failed_self_test_halts_without_a_reset_loop(void)
{
    /* Programmed directly, not swapped in: a reset would start the same image again. */
    memset(host_io.flash + SLOT_END - 16, 0xFF, 16);
    memset(host_io.flash + FLASH_CAL_OFF, 0xFF, RB1_CAL_RECORD_LEN);
    fw_init(&fw);
    TEST_ASSERT_FALSE(fw.trial);
    pass_selftest(&fw);
    TEST_ASSERT_EQUAL_UINT8(ST_CALIBRATION, fw.selftest_result);
    step(&fw, 2 * SELFTEST_FAIL_RESET_TICKS);
    TEST_ASSERT_EQUAL_INT(MODE_HALTED, fw.mode);
    TEST_ASSERT_FALSE(host_io.reset_requested);
    TEST_ASSERT_FALSE(host_io.motors_enabled);
}

static void test_a_missing_imu_fails_the_self_test(void)
{
    host_io.imu_ok = false;
    pass_selftest(&fw);
    TEST_ASSERT_EQUAL_UINT8(ST_IMU, fw.selftest_result);
}

static void test_motion_is_refused_before_the_self_test_and_disabling_is_always_accepted(void)
{
    const uint8_t off = 0;
    enable_motion();
    TEST_ASSERT_FALSE(fw.motion_enabled);
    pass_selftest(&fw);
    enable_motion();
    TEST_ASSERT_TRUE(fw.motion_enabled);
    send_frame(LINK_MOTION, &off, 1);
    step(&fw, 1);
    TEST_ASSERT_FALSE(fw.motion_enabled);
}

static void test_drive_needs_motion_and_balancing(void)
{
    uint8_t drive[4];
    link_put_u16(drive, 300);
    link_put_u16(drive + 2, 0);
    pass_selftest(&fw);
    enable_motion();
    send_frame(LINK_DRIVE, drive, 4);
    step(&fw, 1);
    TEST_ASSERT_EQUAL_INT32(0, fw.target_speed); /* idle on the stand: no target to drive off with later */

    step(&fw, STAND_HOLD_TICKS);
    set_tilt(1.5);
    step(&fw, 150);
    const uint8_t off = 0;
    send_frame(LINK_MOTION, &off, 1);
    step(&fw, 50);
    TEST_ASSERT_EQUAL_INT(MODE_BALANCING, fw.mode);
    send_frame(LINK_DRIVE, drive, 4);
    step(&fw, 1);
    TEST_ASSERT_EQUAL_INT32(0, fw.target_speed); /* balancing without motion */
    enable_motion();
    send_frame(LINK_DRIVE, drive, 4);
    step(&fw, 1);
    TEST_ASSERT_DOUBLE_WITHIN(1e-4, 0.300, TO_F(fw.target_speed));
}

static void test_the_link_timeout_is_500_ms_after_the_last_frame_of_any_kind(void)
{
    pass_selftest(&fw);
    enable_motion();
    /* A read every 80 cycles (400 ms) keeps motion enabled. */
    for (int i = 0; i < 5; i++) {
        step(&fw, 79);
        (void)read_register(REG_FW_VERSION);
    }
    TEST_ASSERT_TRUE(fw.motion_enabled);
    step(&fw, LINK_TIMEOUT_TICKS - 1);
    TEST_ASSERT_TRUE(fw.motion_enabled);
    step(&fw, 1);
    TEST_ASSERT_FALSE(fw.motion_enabled);
    TEST_ASSERT_EQUAL_INT32(0, fw.target_speed);
}

static void test_registers(void)
{
    pass_selftest(&fw);
    TEST_ASSERT_EQUAL_UINT32(256, read_register(REG_FW_VERSION));
    TEST_ASSERT_EQUAL_UINT32(800, read_register(REG_GUARD_SPEED));
    TEST_ASSERT_EQUAL_UINT32(315, read_register(REG_GUARD_TORQUE));
}

static void test_telemetry_every_20_ms_with_its_fields(void)
{
    pass_selftest(&fw);
    step(&fw, STAND_HOLD_TICKS);
    host_io.imu.gyro[1] = 41; /* 2.5 deg/s, inside the rest limit */
    host_io.encoder[0] = 100;
    host_io.encoder[1] = 100;
    step(&fw, 1);
    host_io.tx_len = 0;
    step(&fw, 100);
    link_parser_t p;
    link_parser_reset(&p);
    int frames = 0;
    uint8_t pl[LINK_MAX_PAYLOAD];
    for (uint32_t i = 0; i < host_io.tx_len; i++) {
        if (link_parser_feed(&p, host_io.tx[i]) && p.frame.type == LINK_TELEMETRY) {
            frames++;
            memcpy(pl, p.frame.payload, p.frame.len);
        }
    }
    TEST_ASSERT_EQUAL_INT(25, frames);
    TEST_ASSERT_INT_WITHIN(100, -3200, (int16_t)link_get_u16(pl));   /* tilt, 0.01 deg; the rate moves it a little */
    TEST_ASSERT_INT_WITHIN(1, 25, (int16_t)link_get_u16(pl + 2));    /* rate, 0.1 deg/s */
    TEST_ASSERT_INT_WITHIN(3, 2, (int16_t)link_get_u16(pl + 4));     /* wheel, mm/s: r x 2.5 deg/s = 1.7 mm/s */
    TEST_ASSERT_INT_WITHIN(1, 19, (int32_t)(link_get_u16(pl + 8) | ((uint32_t)link_get_u16(pl + 10) << 16)));
    TEST_ASSERT_EQUAL_UINT16(BATTERY_NOMINAL_MV, link_get_u16(pl + 12));
    TEST_ASSERT_EQUAL_UINT16(FLAG_ON_STAND, link_get_u16(pl + 14));
}

static void test_the_stand_and_the_upright_hold_times(void)
{
    pass_selftest(&fw);
    step(&fw, STAND_HOLD_TICKS - (SELFTEST_CYCLES + 1 + (int)(KAT_CYCLES / KAT_CYCLES_PER_PASS)) - 1);
    TEST_ASSERT_FALSE(fw.flags & FLAG_ON_STAND);
    step(&fw, 1);
    TEST_ASSERT_TRUE(fw.flags & FLAG_ON_STAND);
    /* Stood up: the estimate needs about 0.5 s to come within 5 deg, then 0.2 s upright. */
    set_tilt(1.5);
    int n = 0;
    while (fw.upright_ticks == 0 && n++ < 400) {
        step(&fw, 1);
    }
    step(&fw, UPRIGHT_HOLD_TICKS - 2);
    TEST_ASSERT_EQUAL_INT(MODE_IDLE, fw.mode);
    step(&fw, 1);
    TEST_ASSERT_EQUAL_INT(MODE_BALANCING, fw.mode);
    step(&fw, 1);
    TEST_ASSERT_TRUE(host_io.motors_enabled);
}

/* On the stand at either end of STAND-TILT, with the accelerometer's noise: the lean flips by 0.3 deg each way every
 * 50 cycles (the complementary filter's time constant), so the tilt estimate wanders by a few tenths of a degree
 * across the stand's own limits, and the window needs a margin [RB1-NOTES p.2 §1.4]. */
static void on_the_stand_at(double deg)
{
    setup_io(1.5, deg);
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    fw_init(&fw);
    pass_selftest(&fw);
    for (int i = 0; i < 3 * STAND_HOLD_TICKS; i++) {
        set_tilt(deg + ((i / 50) % 2 ? 0.3 : -0.3));
        step(&fw, 1);
    }
    TEST_ASSERT_TRUE(fw.flags & FLAG_ON_STAND);
}

static void test_on_the_stand_at_30_and_35_deg_with_noise(void)
{
    on_the_stand_at(-30.0);
    on_the_stand_at(-35.0);
}

static void test_upright_without_the_stand_does_not_start_the_motors(void)
{
    /* Started upright, for example reset after a fall and stood up again without the stand. */
    set_tilt(1.5);
    fw_init(&fw);
    pass_selftest(&fw);
    step(&fw, 400);
    TEST_ASSERT_EQUAL_INT(MODE_IDLE, fw.mode);
    TEST_ASSERT_FALSE(host_io.motors_enabled);
}

static void test_the_fall_stop_waits_0_3_s_beyond_60_deg_and_needs_the_stand_again(void)
{
    stand_up();
    set_tilt(75.0);
    int n = 0;
    while (fw.est.tilt <= FALL_STOP_Q16 && n++ < 400) {
        step(&fw, 1);
    }
    /* The first cycle beyond 60 deg has counted; 0.3 s is FALL_STOP_TICKS cycles in all. */
    TEST_ASSERT_EQUAL_INT(MODE_BALANCING, fw.mode);
    step(&fw, FALL_STOP_TICKS - 2);
    TEST_ASSERT_TRUE(fw.est.tilt > FALL_STOP_Q16);
    TEST_ASSERT_EQUAL_INT(MODE_BALANCING, fw.mode);
    step(&fw, 1);
    TEST_ASSERT_EQUAL_INT(MODE_FALLEN, fw.mode);
    TEST_ASSERT_FALSE(host_io.motors_enabled);

    set_tilt(1.5);
    step(&fw, 300);
    TEST_ASSERT_EQUAL_INT(MODE_FALLEN, fw.mode); /* stood up without the stand: still stopped */
    set_tilt(-32.0);
    step(&fw, 300);
    set_tilt(1.5);
    step(&fw, 300);
    TEST_ASSERT_EQUAL_INT(MODE_BALANCING, fw.mode);
}

static void test_the_watchdog_is_fed_only_while_the_background_runs(void)
{
    step(&fw, 3);
    const uint32_t fed = host_io.watchdog_feeds;
    host_io.time_us += LOOP_PERIOD_US;
    fw_tick(&fw);
    host_io.time_us += LOOP_PERIOD_US;
    fw_tick(&fw);
    TEST_ASSERT_EQUAL_UINT32(fed + 1, host_io.watchdog_feeds);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_the_timings_are_those_of_the_facts);
    RUN_TEST(test_the_self_test_passes_confirms_the_image_and_leaves_motion_disabled);
    RUN_TEST(test_a_slow_loop_fails_the_trial_and_the_board_resets_unconfirmed);
    RUN_TEST(test_a_failed_confirmation_halts_and_resets);
    RUN_TEST(test_without_a_trial_a_failed_self_test_halts_without_a_reset_loop);
    RUN_TEST(test_a_missing_imu_fails_the_self_test);
    RUN_TEST(test_motion_is_refused_before_the_self_test_and_disabling_is_always_accepted);
    RUN_TEST(test_drive_needs_motion_and_balancing);
    RUN_TEST(test_the_link_timeout_is_500_ms_after_the_last_frame_of_any_kind);
    RUN_TEST(test_registers);
    RUN_TEST(test_telemetry_every_20_ms_with_its_fields);
    RUN_TEST(test_the_stand_and_the_upright_hold_times);
    RUN_TEST(test_on_the_stand_at_30_and_35_deg_with_noise);
    RUN_TEST(test_upright_without_the_stand_does_not_start_the_motors);
    RUN_TEST(test_the_fall_stop_waits_0_3_s_beyond_60_deg_and_needs_the_stand_again);
    RUN_TEST(test_the_watchdog_is_fed_only_while_the_background_runs);
    return UNITY_END();
}
