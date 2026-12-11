/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "firmware.h"

#include <string.h>

#include "hal.h"
#include "kat_expected.h"
#include "limits.h"

static q16_t abs_q16(q16_t x)
{
    return x < 0 ? -x : x;
}

void fw_init(firmware_t *fw)
{
    memset(fw, 0, sizeof *fw);
    fw->mode = MODE_SELFTEST;
    fw->motion_enabled = false;
    fw->guard = guard_default_config();
    fw->cal_ok = rb1_cal_load(&fw->cal);
    fw->sequence = boot_primary_sequence();
    fw->trial = boot_primary_is_trial();
    estimator_reset(&fw->est);
    controller_reset(&fw->ctl);
    link_parser_reset(&fw->parser);
    hal_motor_write(0, 0);
    hal_motor_enable(false);
}

static bool imu_plausible(const hal_imu_raw_t *imu, q16_t rate)
{
    const int64_t g2 = (int64_t)imu->accel[0] * imu->accel[0] + (int64_t)imu->accel[1] * imu->accel[1] +
                       (int64_t)imu->accel[2] * imu->accel[2];
    return g2 >= SELFTEST_G2_MIN && g2 <= SELFTEST_G2_MAX && abs_q16(rate) < SELFTEST_GYRO_REST_Q16;
}

static void motors_off(void)
{
    hal_motor_write(0, 0);
    hal_motor_enable(false);
}

static void selftest_cycle(firmware_t *fw, bool imu_ok, const hal_imu_raw_t *imu, uint32_t period_us)
{
    uint8_t r = fw->selftest_result;
    motors_off();
    if (!imu_ok || !imu_plausible(imu, fw->est.rate)) {
        r |= ST_IMU;
    }
    if (fw->ticks > 1) {
        /* The first cycle has no period yet. */
        const uint32_t lo = LOOP_PERIOD_US - SELFTEST_PERIOD_TOL_US;
        const uint32_t hi = LOOP_PERIOD_US + SELFTEST_PERIOD_TOL_US;
        if (period_us < lo || period_us > hi) {
            r |= ST_LOOP_PERIOD;
        }
        fw->selftest_cycles++;
        fw->selftest_gyro_sum += (int32_t)imu->gyro[1] - fw->cal.gyro_bias[1];
    }
    if (fw->selftest_cycles >= SELFTEST_CYCLES) {
        if (!guard_config_ok(&fw->guard)) {
            r |= ST_GUARD;
        }
        if (fw->motion_enabled) {
            r |= ST_MOTION;
        }
        if (!fw->cal_ok) {
            r |= ST_CALIBRATION;
        }
        if (r == 0) {
            /* The robot rests during the self-test: what the gyroscope still reads is its power-on bias
             * (IMU-GYRO, within 0.5 deg/s), measured here and removed from then on. */
            fw->est.gyro_rest_bias = (int16_t)(fw->selftest_gyro_sum / SELFTEST_CYCLES);
        }
        fw->mode = r ? MODE_HALTED : MODE_IDLE;
        fw->selftest_done = true;
    }
    fw->selftest_result = r;
}

static void start_balancing(firmware_t *fw)
{
    controller_reset(&fw->ctl);
    fw->target_speed = 0;
    fw->target_turn = 0;
    fw->est.enc_start = (int32_t)(((int64_t)fw->est.enc_prev[0] + fw->est.enc_prev[1]) / 2);
    fw->est.tilt_start = fw->est.tilt;
    fw->fall_ticks = 0;
    fw->been_on_stand = false;
    fw->mode = MODE_BALANCING;
}

static void watch_posture(firmware_t *fw)
{
    const q16_t tilt = fw->est.tilt;
    if (tilt >= STAND_MIN_Q16 && tilt <= STAND_MAX_Q16) {
        if (fw->stand_ticks < STAND_HOLD_TICKS) {
            fw->stand_ticks++;
        }
    } else {
        fw->stand_ticks = 0;
    }
    if (fw->stand_ticks >= STAND_HOLD_TICKS) {
        fw->been_on_stand = true;
    }
    if (abs_q16(tilt - fw->cal.balance_angle) < UPRIGHT_Q16) {
        if (fw->upright_ticks < UPRIGHT_HOLD_TICKS) {
            fw->upright_ticks++;
        }
    } else {
        fw->upright_ticks = 0;
    }
}

static void balance(firmware_t *fw)
{
    const bool motion = fw->motion_enabled;
    const controller_input_t in = {
        .target_speed = motion ? fw->target_speed : 0,
        .target_turn = motion ? fw->target_turn : 0,
        .balance_angle = fw->cal.balance_angle,
        .battery_mv = hal_battery_mv(),
    };
    controller_step(&fw->ctl, &fw->est, &in, &fw->guard, &fw->guard_flags);
    hal_motor_enable(true);
    hal_motor_write(fw->ctl.duty[0], fw->ctl.duty[1]);

    /* Fall stop [RB1-NOTES p.4 §3.4] (FALL-STOP). */
    if (abs_q16(fw->est.tilt) > FALL_STOP_Q16) {
        fw->fall_ticks++;
    } else {
        fw->fall_ticks = 0;
    }
    if (fw->fall_ticks >= FALL_STOP_TICKS) {
        motors_off();
        fw->been_on_stand = false;
        fw->upright_ticks = 0;
        fw->mode = MODE_FALLEN;
    }
}

void fw_tick(firmware_t *fw)
{
    const uint32_t now = hal_time_us();
    const uint32_t period = now - fw->prev_time_us;
    fw->prev_time_us = now;
    fw->ticks++;
    if (fw->ticks > 1) {
        fw->last_period_us = (uint16_t)(period > UINT16_MAX ? UINT16_MAX : period);
    }

    hal_imu_raw_t imu;
    memset(&imu, 0, sizeof imu);
    const bool imu_ok = hal_imu_read(&imu);
    int32_t enc_l = 0;
    int32_t enc_r = 0;
    hal_encoders_read(&enc_l, &enc_r);
    estimator_update(&fw->est, &imu, enc_l, enc_r, &fw->cal, fw->mode == MODE_BALANCING ? fw->ctl.accel : 0);
    memset(&fw->guard_flags, 0, sizeof fw->guard_flags);
    watch_posture(fw);

    switch (fw->mode) {
    case MODE_SELFTEST:
        selftest_cycle(fw, imu_ok, &imu, period);
        break;
    case MODE_IDLE:
    case MODE_FALLEN:
        /* After every start and after a fall the robot balances only once it has been on its stand and a person
         * has stood it up [RB1-NOTES p.2 §1.4, p.4 §3.4]: a reset after a fall does not start the motors. */
        motors_off();
        /* Never before the whole self-test, known-answer test and confirmation included, has passed. */
        if (fw->confirm_handled && fw->selftest_result == 0 && fw->been_on_stand &&
            fw->upright_ticks >= UPRIGHT_HOLD_TICKS) {
            start_balancing(fw);
        }
        break;
    case MODE_BALANCING:
        if (!imu_ok) {
            /* Without the IMU the robot cannot balance; stop as for a fall. */
            motors_off();
            fw->mode = MODE_FALLEN;
            break;
        }
        balance(fw);
        break;
    default:
        motors_off();
        if (fw->halt_ticks < UINT16_MAX) {
            fw->halt_ticks++;
        }
        break;
    }

    uint16_t flags = 0;
    if (fw->mode == MODE_FALLEN) {
        flags |= FLAG_FALLEN;
    }
    if (fw->stand_ticks >= STAND_HOLD_TICKS) {
        flags |= FLAG_ON_STAND;
    }
    if (fw->guard_flags.speed_limited) {
        flags |= FLAG_SPEED_LIMITED;
    }
    if (fw->guard_flags.torque_limited) {
        flags |= FLAG_TORQUE_LIMITED;
    }
    if (fw->motion_enabled) {
        flags |= FLAG_MOTION_ENABLED;
    }
    fw->flags = flags;
    /* The watchdog is fed only while the background has run since the last cycle, so a hung main loop also ends in a
     * reset. Design choice. */
    if (fw->background_alive) {
        fw->background_alive = false;
        hal_watchdog_feed();
    }
}

bool fw_read_register(const firmware_t *fw, uint8_t reg, uint32_t *value)
{
    switch (reg) {
    case REG_FW_VERSION:
        *value = RB1_FW_VERSION_MAJOR * 256u + RB1_FW_VERSION_MINOR;
        return true;
    case REG_SEQUENCE:
        *value = fw->sequence;
        return true;
    case REG_GUARD_SPEED:
        *value = (uint32_t)(((int64_t)fw->guard.speed_limit * 1000 + Q16_ONE / 2) / Q16_ONE);
        return true;
    case REG_GUARD_TORQUE:
        *value = (uint32_t)(((int64_t)fw->guard.torque_limit * 1000 + Q16_ONE / 2) / Q16_ONE);
        return true;
    case REG_LOOP_PERIOD:
        *value = fw->last_period_us;
        return true;
    case REG_SELFTEST:
        *value = fw->selftest_result;
        return true;
    default:
        return false;
    }
}

static void send(const uint8_t *buf, size_t len)
{
    /* In the background only: on the target the write waits for the UART, about 1.7 ms for a telemetry frame. */
    (void)hal_uart_write(buf, len);
}

static void set_targets(firmware_t *fw, q16_t speed, q16_t turn)
{
    /* Both at once, so the loop never uses a new speed with the old turn rate. */
    const uint32_t irq = hal_irq_save();
    fw->target_speed = speed;
    fw->target_turn = turn;
    hal_irq_restore(irq);
}

static void disable_motion(firmware_t *fw)
{
    fw->motion_enabled = false;
    set_targets(fw, 0, 0);
}

static void handle_frame(firmware_t *fw, const link_frame_t *f)
{
    fw->last_frame_tick = fw->ticks;
    switch (f->type) {
    case LINK_DRIVE:
        /* Only while balancing with motion enabled: a target kept from before would drive the robot off as soon as
         * it is stood up. */
        if (f->len == 4 && fw->motion_enabled && fw->mode == MODE_BALANCING) {
            const int16_t mm_s = (int16_t)link_get_u16(f->payload);
            const int16_t deci_dps = (int16_t)link_get_u16(f->payload + 2);
            set_targets(fw, (q16_t)((int32_t)mm_s * Q16_ONE / 1000), (q16_t)((int32_t)deci_dps * Q16_ONE / 10));
        }
        break;
    case LINK_MOTION:
        if (f->len == 1 && f->payload[0] == 0) {
            disable_motion(fw);
        } else if (f->len == 1 && f->payload[0] == 1 && fw->confirm_handled && fw->mode != MODE_HALTED) {
            /* Only after a passed self-test; enabling is the operator console's decision, relayed by the main
             * computer [RB1-NOTES p.7 §6.2]. */
            fw->motion_enabled = true;
        }
        break;
    case LINK_STOP:
        set_targets(fw, 0, 0);
        break;
    case LINK_READ: {
        uint32_t v = 0;
        if (f->len == 1 && fw_read_register(fw, f->payload[0], &v)) {
            uint8_t out[LINK_MAX_FRAME];
            send(out, link_encode_value(f->payload[0], v, out));
        }
        break;
    }
    default:
        break;
    }
}

static int16_t to_i16(int64_t v)
{
    return (int16_t)(v > INT16_MAX ? INT16_MAX : (v < INT16_MIN ? INT16_MIN : v));
}

static void send_telemetry(firmware_t *fw)
{
    link_telemetry_t t;
    const uint32_t irq = hal_irq_save();
    t.tilt_centideg = to_i16((int64_t)fw->est.tilt * 100 / Q16_ONE);
    t.rate_decideg_s = to_i16((int64_t)fw->est.rate * 10 / Q16_ONE);
    t.wheel_mm_s[0] = to_i16((int64_t)fw->est.v_wheel[0] * 1000 / Q16_ONE);
    t.wheel_mm_s[1] = to_i16((int64_t)fw->est.v_wheel[1] * 1000 / Q16_ONE);
    t.travel_mm = fw->est.travel_mm;
    t.flags = fw->flags;
    hal_irq_restore(irq);
    t.battery_mv = hal_battery_mv();
    uint8_t out[LINK_MAX_FRAME];
    send(out, link_encode_telemetry(&t, out));
}

static void halt(firmware_t *fw, uint8_t bit)
{
    const uint32_t irq = hal_irq_save();
    fw->selftest_result |= bit;
    fw->mode = MODE_HALTED;
    hal_irq_restore(irq);
}

static void selftest_finish(firmware_t *fw)
{
    if (fw->selftest_result == 0) {
        if (!fw->kat_started) {
            kat_start(&fw->kat);
            fw->kat_started = true;
        }
        if (!kat_step(&fw->kat, KAT_CYCLES_PER_PASS)) {
            return; /* more cycles on the next pass */
        }
        if (kat_result(&fw->kat) != KAT_EXPECTED_CRC) {
            halt(fw, ST_KAT);
        }
    }
    if (fw->selftest_result == 0) {
        fw->confirm_result = boot_confirm_primary();
        if (fw->confirm_result != BOOT_CONFIRMED && fw->confirm_result != BOOT_ALREADY_CONFIRMED &&
            fw->confirm_result != BOOT_NOT_A_TRIAL) {
            halt(fw, ST_CONFIRM);
        }
    }
    fw->confirm_handled = true;
}

void fw_background(firmware_t *fw)
{
    fw->background_alive = true;
    uint8_t rx[32];
    const size_t n = hal_uart_read(rx, sizeof rx);
    for (size_t i = 0; i < n; i++) {
        if (link_parser_feed(&fw->parser, rx[i])) {
            handle_frame(fw, &fw->parser.frame);
        }
    }

    /* Link timeout [RB1-NOTES p.5 §4.4] (LINK-TIMEOUT). */
    if (fw->motion_enabled && fw->ticks - fw->last_frame_tick >= LINK_TIMEOUT_TICKS) {
        disable_motion(fw);
    }

    /* The rest of the self-test, outside the loop interrupt [TR §1.4]: the known-answer test, a few cycles per pass so
     * the rest of the main loop keeps running, then the flash write of the confirmation. */
    if (fw->selftest_done && !fw->confirm_handled) {
        selftest_finish(fw);
    }

    /* A failed self-test leaves the image unconfirmed. On a trial start the reset makes the bootloader swap the
     * previous image back [RB1-NOTES p.6 §5.4]; register 0x06 can be read until then. On any other start a reset
     * would only start the same image again, so the controller stays halted with the motors disabled until a person
     * acts. */
    if (fw->mode == MODE_HALTED && fw->trial && fw->halt_ticks >= SELFTEST_FAIL_RESET_TICKS) {
        hal_reset();
    }

    if (fw->ticks - fw->last_telemetry_tick >= TELEMETRY_PERIOD_TICKS) {
        fw->last_telemetry_tick = fw->ticks;
        send_telemetry(fw);
    }
}
