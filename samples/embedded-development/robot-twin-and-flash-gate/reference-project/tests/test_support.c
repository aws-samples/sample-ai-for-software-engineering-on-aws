/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "test_support.h"

#include <math.h>
#include <string.h>

#include "link.h"

void make_cal(double balance_deg, uint8_t rec[RB1_CAL_RECORD_LEN])
{
    memset(rec, 0, RB1_CAL_RECORD_LEN);
    link_put_u32(rec, RB1_CAL_MAGIC);
    link_put_u16(rec + 4, RB1_CAL_VERSION);
    link_put_u16(rec + 6, RB1_CAL_RECORD_LEN);
    link_put_u32(rec + 20, (uint32_t)Q16F(balance_deg));
    link_put_u32(rec + 24, rb1_crc32(rec, 24));
}

void set_tilt(double tilt_deg)
{
    const double t = tilt_deg * 3.14159265358979323846 / 180.0;
    memset(&host_io.imu, 0, sizeof host_io.imu);
    host_io.imu.accel[0] = (int16_t)lround(-4096.0 * sin(t));
    host_io.imu.accel[2] = (int16_t)lround(4096.0 * cos(t));
}

void setup_io(double balance_deg, double tilt_deg)
{
    host_io_reset();
    uint8_t rec[RB1_CAL_RECORD_LEN];
    make_cal(balance_deg, rec);
    memcpy(host_io.flash + FLASH_CAL_OFF, rec, sizeof rec);
    set_tilt(tilt_deg);
}

void step(firmware_t *fw, int cycles)
{
    for (int i = 0; i < cycles; i++) {
        host_io.time_us += LOOP_PERIOD_US;
        fw_tick(fw);
        fw_background(fw);
    }
}

void send_frame(uint8_t type, const uint8_t *payload, uint8_t len)
{
    uint8_t buf[LINK_MAX_FRAME];
    const size_t n = link_encode(type, payload, len, buf);
    for (size_t i = 0; i < n; i++) {
        host_io.rx[host_io.rx_head] = buf[i];
        host_io.rx_head = (host_io.rx_head + 1u) % HOST_UART_BUF;
    }
}

int last_sent(uint8_t type, uint8_t *payload)
{
    link_parser_t p;
    link_parser_reset(&p);
    int found = -1;
    for (uint32_t i = 0; i < host_io.tx_len; i++) {
        if (link_parser_feed(&p, host_io.tx[i]) && p.frame.type == type) {
            memcpy(payload, p.frame.payload, p.frame.len);
            found = p.frame.len;
        }
    }
    host_io.tx_len = 0;
    return found;
}

fw_mode_t pass_selftest(firmware_t *fw)
{
    /* The loop cycles, then the known-answer test in the background, a few cycles per pass. */
    step(fw, SELFTEST_CYCLES + 1 + (int)(KAT_CYCLES / KAT_CYCLES_PER_PASS));
    return fw->mode;
}
