/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/* The host HAL: inputs and outputs in memory, driven by rb1_fil.c and the unit tests. It is the fake of [TR §4.4]. */
#include "hal_host.h"

#include <string.h>

#include "limits.h"

host_io_t host_io;

void host_io_reset(void)
{
    memset(&host_io, 0, sizeof host_io);
    memset(host_io.flash, 0xFF, sizeof host_io.flash);
    host_io.imu_ok = true;
    host_io.imu.accel[2] = 4096;
    host_io.battery_mv = BATTERY_NOMINAL_MV;
}

void hal_init(void)
{
}

uint32_t hal_time_us(void)
{
    return host_io.time_us;
}

bool hal_imu_read(hal_imu_raw_t *out)
{
    *out = host_io.imu;
    return host_io.imu_ok;
}

void hal_encoders_read(int32_t *left, int32_t *right)
{
    *left = host_io.encoder[0];
    *right = host_io.encoder[1];
}

uint16_t hal_battery_mv(void)
{
    return host_io.battery_mv;
}

void hal_motor_write(int16_t left, int16_t right)
{
    host_io.duty[0] = left;
    host_io.duty[1] = right;
}

void hal_motor_enable(bool on)
{
    host_io.motors_enabled = on;
}

size_t hal_uart_read(uint8_t *buf, size_t max)
{
    size_t n = 0;
    while (n < max && host_io.rx_tail != host_io.rx_head) {
        buf[n++] = host_io.rx[host_io.rx_tail];
        host_io.rx_tail = (host_io.rx_tail + 1u) % HOST_UART_BUF;
    }
    return n;
}

size_t hal_uart_write(const uint8_t *buf, size_t len)
{
    if (HOST_UART_BUF - host_io.tx_len < len) {
        return 0;
    }
    memcpy(host_io.tx + host_io.tx_len, buf, len);
    host_io.tx_len += len;
    return len;
}

bool hal_flash_read(uint32_t off, uint8_t *buf, size_t len)
{
    if (off > FLASH_END || len > FLASH_END - off) {
        return false;
    }
    memcpy(buf, host_io.flash + off, len);
    return true;
}

bool hal_flash_write(uint32_t off, const uint8_t *buf, size_t len)
{
    if (host_io.flash_write_fails || off > FLASH_END || len > FLASH_END - off) {
        return false;
    }
    for (size_t i = 0; i < len; i++) {
        host_io.flash[off + i] &= buf[i];
    }
    host_io.flash_writes++;
    return true;
}

void hal_watchdog_feed(void)
{
    host_io.watchdog_feeds++;
}

void hal_reset(void)
{
    host_io.reset_requested = true;
}

uint32_t hal_irq_save(void)
{
    return 0;
}

void hal_irq_restore(uint32_t state)
{
    (void)state;
}
