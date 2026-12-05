/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#ifndef RB1_HAL_HOST_H
#define RB1_HAL_HOST_H

#include <stdbool.h>
#include <stdint.h>

#include "hal.h"
#include "limits.h"

#define HOST_UART_BUF 1024u

typedef struct {
    uint32_t time_us;
    hal_imu_raw_t imu;
    bool imu_ok;
    int32_t encoder[2];
    uint16_t battery_mv;
    int16_t duty[2];
    bool motors_enabled;
    uint8_t rx[HOST_UART_BUF];
    uint32_t rx_head;
    uint32_t rx_tail;
    uint8_t tx[HOST_UART_BUF];
    uint32_t tx_len;
    uint8_t flash[FLASH_END];
    bool flash_write_fails;
    uint32_t flash_writes;
    uint32_t watchdog_feeds;
    bool reset_requested;
} host_io_t;

extern host_io_t host_io;

/* Erased flash, no bytes queued, upright and at rest, nominal battery. */
void host_io_reset(void);

#endif
