/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * Hardware abstraction layer [TR §1.5]. Everything that touches a register goes through these functions, so the same
 * source builds for the controller (hal/mps2_an385/) and for the host (hal/host/), where the twin and the unit tests
 * drive the inputs and read the outputs.
 *
 * Conventions [RB1-NOTES p.1 §0.4, p.3 §2.3]: IMU axes x forward, y left, z up. The accelerometer reads +1 g on z
 * when the body is upright and at rest. A positive pitch rate (gyroscope y) increases the tilt, which is positive when
 * the top leans forward. Encoder counts and motor duty are positive for forward motion of that wheel; the encoders
 * measure the wheel's rotation relative to the body.
 */
#ifndef RB1_HAL_H
#define RB1_HAL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    int16_t accel[3]; /* LSB, 4096 per g (IMU-ACCEL) */
    int16_t gyro[3];  /* LSB, 16.4 per deg/s (IMU-GYRO) */
} hal_imu_raw_t;

void hal_init(void);

/* A free-running microsecond counter that wraps at 2^32. Called from the loop interrupt only. */
uint32_t hal_time_us(void);

/* Reads the latest IMU sample; false if the IMU did not answer. */
bool hal_imu_read(hal_imu_raw_t *out);

/* Cumulative encoder counts since start, 1320 per wheel revolution (ENCODER-RES). */
void hal_encoders_read(int32_t *left, int32_t *right);

uint16_t hal_battery_mv(void);

/* Duty per wheel in Q1.15, -32767 to 32767; with the motors disabled the bridge is off whatever the duty. */
void hal_motor_write(int16_t left, int16_t right);
void hal_motor_enable(bool on);

/* Read does not wait and returns the number of bytes copied. Write returns the number of bytes sent; on the target it
 * waits for the UART, so it is called from the background only [TR §1.4]. */
size_t hal_uart_read(uint8_t *buf, size_t max);
size_t hal_uart_write(const uint8_t *buf, size_t len);

/* Offsets from the start of the controller's flash [RB1-NOTES p.6 §5.1]; false when out of range or failed. A write
 * only clears bits of erased (0xff) flash, as NOR flash does. */
bool hal_flash_read(uint32_t off, uint8_t *buf, size_t len);
bool hal_flash_write(uint32_t off, const uint8_t *buf, size_t len);

void hal_watchdog_feed(void);

/* Resets the controller. On the target it does not return; on the host it records the request and returns. */
void hal_reset(void);

/* Masks the loop interrupt for a short critical section in the background code. */
uint32_t hal_irq_save(void);
void hal_irq_restore(uint32_t state);

#endif
