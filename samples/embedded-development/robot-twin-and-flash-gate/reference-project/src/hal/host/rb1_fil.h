/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * Firmware-in-the-loop interface of the host build (librb1_fil.so), for the twin (build plan item 3) and the unit
 * tests. A plain C interface, so a Python harness can load it with ctypes. The library holds one firmware instance
 * and is not thread-safe: run parallel scenarios in separate processes. With ctypes, set restype to c_size_t or
 * c_uint32 for the functions that return them, and compare rb1_fil_sizeof_inputs() and rb1_fil_sizeof_outputs()
 * with the harness's own structures.
 *
 * Each call of rb1_fil_step() is one 5 ms loop cycle: the host HAL's clock advances by 5000 us, the firmware reads the
 * inputs set by rb1_fil_set_inputs(), runs the loop and then its background (serial link, telemetry, the self-test's
 * flash access), and the outputs can be read. The firmware starts with its self-test (about 0.2 s, motors disabled)
 * and starts balancing once the tilt has been within 5 deg of the calibrated balance angle for 0.2 s, as when a
 * person stands the robot up after it has been on its stand (tilt between -37 and -28 deg, at rest) for 0.5 s
 * [RB1-NOTES p.2 §1.4]. A harness starts with the IMU readings of the robot on its stand, then stands it up and holds
 * the body until rb1_fil_outputs_t.mode is RB1_FIL_MODE_BALANCING.
 */
#ifndef RB1_FIL_H
#define RB1_FIL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RB1_FIL_API_VERSION 1u

#if defined(__GNUC__)
#define RB1_FIL_EXPORT __attribute__((visibility("default")))
#else
#define RB1_FIL_EXPORT
#endif

enum {
    RB1_FIL_MODE_SELFTEST = 0,
    RB1_FIL_MODE_IDLE = 1,
    RB1_FIL_MODE_BALANCING = 2,
    RB1_FIL_MODE_FALLEN = 3,
    RB1_FIL_MODE_HALTED = 4,
};

typedef struct {
    int16_t accel[3];    /* LSB, IMU axes of hal.h */
    int16_t gyro[3];     /* LSB */
    uint8_t imu_ok;      /* 0: the IMU does not answer */
    uint8_t pad0[3];
    int32_t encoder[2];  /* cumulative counts, left and right */
    uint16_t battery_mv;
    uint16_t pad1;
} rb1_fil_inputs_t;     /* 28 bytes */

typedef struct {
    uint32_t mode;
    int16_t duty[2];          /* Q1.15, what the firmware wrote to the bridge */
    uint8_t motors_enabled;
    uint8_t reset_requested;  /* the firmware called hal_reset(); stop stepping and re-initialise */
    uint16_t flags;           /* telemetry flags [RB1-NOTES p.5 §4.3] */
    int32_t tilt_q16;         /* the firmware's own estimate, deg */
    int32_t wheel_cmd_q16[2]; /* commanded wheel speed after the guard, m/s (REQ-RB1-007 AC-3) */
    int32_t torque_cmd_q16[2];/* commanded torque after the guard, N*m (AC-4) */
    uint8_t selftest_result;  /* register 0x06 */
    uint8_t pad0[3];
    /* The firmware's internals, for the twin's trace output. */
    int32_t rate_q16;         /* tilt rate estimate, deg/s */
    int32_t v_wheel_q16[2];   /* wheel speed over the floor, estimate, m/s */
    int32_t v_cmd_q16;        /* commanded axle speed before the turn, m/s */
    int32_t accel_q16;        /* commanded acceleration, m/s^2 */
    int32_t travel_mm;        /* the firmware's travel estimate, as in the telemetry */
} rb1_fil_outputs_t;          /* 60 bytes */

RB1_FIL_EXPORT uint32_t rb1_fil_api_version(void);
RB1_FIL_EXPORT size_t rb1_fil_sizeof_inputs(void);
RB1_FIL_EXPORT size_t rb1_fil_sizeof_outputs(void);

/* Erases the host flash, writes the calibration record (cal, cal_len bytes; may be NULL) at the calibration area and
 * starts the firmware. Returns 0, or -1 if cal_len is larger than the 4 KiB area. */
RB1_FIL_EXPORT int rb1_fil_init(const uint8_t *cal, size_t cal_len);

/* A reset of the controller (after reset_requested, or a power cycle): starts the firmware again and keeps the flash,
 * so the calibration and the image trailer survive, as on the board. */
RB1_FIL_EXPORT void rb1_fil_restart(void);

RB1_FIL_EXPORT void rb1_fil_set_inputs(const rb1_fil_inputs_t *in);
RB1_FIL_EXPORT void rb1_fil_step(void);
RB1_FIL_EXPORT void rb1_fil_get_outputs(rb1_fil_outputs_t *out);

/* Bytes from the main computer to the controller, and back. */
RB1_FIL_EXPORT size_t rb1_fil_uart_send(const uint8_t *buf, size_t len);
RB1_FIL_EXPORT size_t rb1_fil_uart_receive(uint8_t *buf, size_t max);

/* The host flash, for tests: offsets of [RB1-NOTES p.6 §5.1]. */
RB1_FIL_EXPORT int rb1_fil_flash_write(uint32_t off, const uint8_t *buf, size_t len);
RB1_FIL_EXPORT int rb1_fil_flash_read(uint32_t off, uint8_t *buf, size_t len);

#ifdef __cplusplus
}
#endif

#endif
