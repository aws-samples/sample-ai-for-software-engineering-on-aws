/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * The controller firmware. fw_tick() is the balance loop, called every 5 ms from the timer interrupt on the target
 * and by the firmware-in-the-loop harness on the host; it does no blocking call, no serial output and no flash access
 * [TR §1.4]. fw_background() does the serial link, the telemetry and the flash access of the self-test; the target
 * calls it continuously from its main loop, the host harness once per cycle after fw_tick().
 */
#ifndef RB1_FIRMWARE_H
#define RB1_FIRMWARE_H

#include <stdbool.h>
#include <stdint.h>

#include "boot.h"
#include "calibration.h"
#include "controller.h"
#include "estimator.h"
#include "guard.h"
#include "kat.h"
#include "link.h"

typedef enum {
    MODE_SELFTEST = 0, /* motors disabled, 10 loop cycles [RB1-NOTES p.6 §5.5] */
    MODE_IDLE,         /* motors disabled, waiting to be on the stand and then stood up */
    MODE_BALANCING,
    MODE_FALLEN,       /* motors stopped until the robot has been on its stand and stood up again */
    MODE_HALTED,       /* self-test failed: motors disabled; a trial start resets to go back to the previous image */
} fw_mode_t;

/* Self-test result bits, register 0x06; 0 is all passed. */
enum {
    ST_IMU = 1u << 0,
    ST_LOOP_PERIOD = 1u << 1,
    ST_GUARD = 1u << 2,
    ST_MOTION = 1u << 3,
    ST_CALIBRATION = 1u << 4,
    ST_CONFIRM = 1u << 5,
    ST_KAT = 1u << 6, /* the known-answer test (kat.h) gave another result than the host build */
};

enum {
    REG_FW_VERSION = 0x01,
    REG_SEQUENCE = 0x02,
    REG_GUARD_SPEED = 0x03,
    REG_GUARD_TORQUE = 0x04,
    REG_LOOP_PERIOD = 0x05,
    REG_SELFTEST = 0x06,
};

typedef struct {
    /* Written by fw_tick(), read by fw_background() and the harness. */
    volatile fw_mode_t mode;
    volatile uint32_t ticks;
    volatile uint16_t flags;
    volatile uint16_t last_period_us;
    volatile uint8_t selftest_result;
    volatile bool selftest_done;
    volatile uint16_t halt_ticks;
    /* Written by fw_background() from the link, read by fw_tick(). */
    volatile bool motion_enabled;
    volatile q16_t target_speed;
    volatile q16_t target_turn;
    volatile bool background_alive;

    rb1_cal_t cal;
    bool cal_ok;
    guard_config_t guard;
    estimator_t est;
    controller_t ctl;
    guard_flags_t guard_flags;
    uint32_t sequence;
    uint32_t prev_time_us;
    uint16_t fall_ticks;
    uint16_t stand_ticks;
    uint16_t upright_ticks;
    bool been_on_stand;
    uint8_t selftest_cycles;
    int32_t selftest_gyro_sum;
    volatile bool confirm_handled;
    bool kat_started;
    kat_t kat;
    bool trial; /* the image runs as an unconfirmed trial (boot_primary_is_trial() at start) */
    boot_confirm_result_t confirm_result;
    uint32_t last_frame_tick;
    uint32_t last_telemetry_tick;
    link_parser_t parser;
} firmware_t;

/* Resets all state, reads the calibration and the image sequence number; motion is disabled [RB1-NOTES p.7 §6.2]. */
void fw_init(firmware_t *fw);
void fw_tick(firmware_t *fw);
void fw_background(firmware_t *fw);

/* Register values [RB1-NOTES p.5 §4.5]; false for an unknown register. */
bool fw_read_register(const firmware_t *fw, uint8_t reg, uint32_t *value);

#endif
