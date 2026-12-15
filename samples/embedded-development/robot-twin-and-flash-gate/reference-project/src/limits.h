/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * Limits, thresholds and gains of the RB-1 controller firmware, in one place [TR §1.6]. Each value names the fact
 * entry of ../knowledge/facts/ it implements, or says that it is a design choice of this firmware. Fixed-point
 * formats are those of [RB1-NOTES p.4 §3.2]: Q16.16 for angles (degrees), rates and speeds, and gains as a Q1.15
 * mantissa with a power-of-two exponent (see fixed.h). Values are written as integers so that no floating-point
 * code reaches the controller build [TR §1.3]; the decimal value is in the comment.
 */
#ifndef RB1_LIMITS_H
#define RB1_LIMITS_H

#include "fixed.h"

/* Firmware version reported in register 0x01: major x 256 + minor [RB1-NOTES p.5 §4.5]. The numbers are the team's
 * release numbering, a design choice. */
#define RB1_FW_VERSION_MAJOR 1
#define RB1_FW_VERSION_MINOR 0

/* --- Loop and timing --- */
#define LOOP_PERIOD_US 5000          /* LOOP-PERIOD: 5 ms */
#define LOOP_HZ 200                  /* LOOP-PERIOD */
#define TELEMETRY_PERIOD_TICKS 4     /* TELEMETRY: 20 ms */
#define LINK_TIMEOUT_TICKS 100       /* LINK-TIMEOUT: 500 ms */

/* --- Actuator guard [RB1-NOTES p.4 §3.3] --- */
#define GUARD_SPEED_Q16 52429        /* GUARD-SPEED: 0.80 m/s at the tyre */
#define GUARD_TORQUE_Q16 20644       /* GUARD-TORQUE: 0.315 N*m per wheel, 70 % of MOTOR-STALL */
#define GUARD_TORQUE_MNM 315         /* GUARD-TORQUE, for register 0x04 */
#define GUARD_SPEED_MMS 800          /* GUARD-SPEED, for register 0x03 */
#define GUARD_TURN_Q16 11796480      /* GUARD-TURN: 180 deg/s */

/* --- Fall stop [RB1-NOTES p.4 §3.4] --- */
#define FALL_STOP_Q16 3932160        /* FALL-STOP: 60 deg */
#define FALL_STOP_TICKS 60           /* FALL-STOP: held 0.3 s, 60 cycles */

/* --- Stand and start of balancing --- */
/* STAND-TILT is 30 to 35 deg; the window adds a design margin of 2 deg on each side. Resting on the stand, the
 * filtered tilt estimate moves by about 0.3 deg with the IMU's noise (0.29 deg in a probe with the reference model's
 * noise, 0.57 deg with twice that), so without a margin a stand at an end of STAND-TILT leaves the window and the
 * 0.5 s hold is not reached. */
#define STAND_MIN_Q16 (-2424832)     /* STAND-TILT 35 deg + 2 deg margin: leans back 37 deg */
#define STAND_MAX_Q16 (-1835008)     /* STAND-TILT 30 deg - 2 deg margin: leans back 28 deg */
#define STAND_HOLD_TICKS 100         /* design choice: 0.5 s within the stand window counts as on the stand */
#define UPRIGHT_Q16 327680           /* design choice: within 5 deg of the balance angle counts as stood up */
#define UPRIGHT_HOLD_TICKS 40        /* design choice: held 0.2 s before the motors start balancing */

/* --- Self-test [RB1-NOTES p.6 §5.5] --- */
#define SELFTEST_CYCLES 10           /* SELF-TEST: 10 loop cycles with the motors disabled */
#define SELFTEST_PERIOD_TOL_US 250   /* design choice: each period within 5 % of LOOP-PERIOD */
#define SELFTEST_FAIL_RESET_TICKS 200 /* design choice: 1 s to read register 0x06 before a failed trial resets */
#define KAT_CYCLES_PER_PASS 8        /* design choice: known-answer cycles per pass of the main loop */
#define SELFTEST_GYRO_REST_Q16 655360 /* design choice: |rate| below 10 deg/s, the robot rests during a flash */
#define SELFTEST_G2_MIN 10737418     /* design choice: (0.8 g)^2 in accel LSB^2, IMU-ACCEL 4096 LSB/g */
#define SELFTEST_G2_MAX 24159191     /* design choice: (1.2 g)^2 in accel LSB^2 */

/* --- Battery [RB1-NOTES p.3 §2.1, p.7 §6.4] --- */
#define BATTERY_NOMINAL_MV 7400      /* BATTERY-VOLTAGE: nominal, at which MOTOR-STALL and MOTOR-NOLOAD hold */
#define BATTERY_MIN_VALID_MV 5000    /* design choice: below this the reading is treated as nominal for the duty */

/* --- Sensors and mechanics --- */
#define GYRO_SCALE_GAIN GAIN(31969, 12)   /* IMU-GYRO: 16.4 LSB per deg/s, so 3996.125 Q16 per LSB */
#define SPEED_PER_COUNT_Q16 2496     /* ENCODER-RES, WHEEL-RADIUS: 2 pi 0.040 / 1320 m per count in 5 ms, 0.03808 m/s */
#define TRAVEL_UM_PER_COUNT_X10 1904 /* ENCODER-RES, WHEEL-RADIUS: 190.4 um per count */
#define ACCEL_LSB_PER_MS2_GAIN GAIN(26722, 9) /* IMU-ACCEL: 4096 LSB per g = 417.5 LSB per m/s^2, g = 9.81 m/s^2 */
#define ACCEL_FILTER_CYCLES 8        /* design choice: one-pole filter of the accelerometer, about 40 ms */
#define ACCEL_FILTER_FRAC 256        /* design choice: the filter keeps 8 fraction bits, so it settles on the input */
#define SPEED_FILTER_CYCLES 2        /* design choice: one-pole filter of the wheel speeds, about 2 cycles */
#define TRAVEL_UM_PER_DEG 698        /* WHEEL-RADIUS: 0.040 m x pi/180 */
#define R_PER_DEG_GAIN GAIN(23425, -10)   /* WHEEL-RADIUS: 0.040 m x pi/180 = 0.000698 m per deg */
#define HALF_TRACK_PER_DPS_GAIN GAIN(20497, -9) /* TRACK-WIDTH: 0.070 m x pi/180 per deg/s */

/* --- Balance controller. Gains from design/balance_gains.py (a planar model, a design aid, not evidence) --- */
#define K_TILT_GAIN GAIN(-31391, 1)  /* design choice: -1.9160 m/s^2 per deg of tilt from the balance angle */
#define K_RATE_GAIN GAIN(-19525, -2) /* design choice: -0.14896 m/s^2 per deg/s */
#define K_SPEED_GAIN GAIN(-16841, 5) /* design choice: -16.446 m/s^2 per m/s of commanded speed above the target */
/* MASS-BODY, MASS-WHEEL, WHEEL-RADIUS: r (M + 2 m_w + 2 I_w / r^2) / 2 = 0.040 x 1.70 / 2 = 0.0340 N*m per m/s^2,
 * with I_w = m_w r^2 / 2 (each wheel a uniform disc, a design assumption). */
#define FF_TORQUE_GAIN GAIN(17826, -4)
#define K_WHEEL_GAIN GAIN(16384, 1)  /* design choice: 1.0 N*m per m/s of wheel speed error */
#define INV_STALL_GAIN GAIN(18204, 2) /* MOTOR-STALL: 1 / 0.45 N*m */
#define INV_NOLOAD_GAIN GAIN(26006, 0) /* MOTOR-NOLOAD: 1 / 1.26 m/s */

/* --- Flash layout [RB1-NOTES p.6 §5.1], offsets from the start of the controller's flash --- */
#define FLASH_CAL_OFF 0x0000C000u    /* FLASH-LAYOUT: calibration, after the 48 KiB bootloader */
#define FLASH_CAL_SIZE 0x00001000u   /* FLASH-LAYOUT: 4 KiB */
#define FLASH_PRIMARY_OFF 0x00010000u /* FLASH-LAYOUT: primary slot */
#define FLASH_SECONDARY_OFF 0x00050000u /* FLASH-LAYOUT: secondary slot */
#define FLASH_SLOT_SIZE 0x00040000u  /* FLASH-LAYOUT: 256 KiB */
#define FLASH_SCRATCH_OFF 0x00090000u /* FLASH-LAYOUT: scratch */
#define FLASH_END 0x00092000u        /* FLASH-LAYOUT: end of scratch, 8 KiB */

#endif
