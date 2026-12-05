/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "rb1_fil.h"

#include <stddef.h>
#include <string.h>

#include "firmware.h"
#include "hal_host.h"

_Static_assert(sizeof(rb1_fil_inputs_t) == 28, "rb1_fil_inputs_t layout is part of the API");
_Static_assert(offsetof(rb1_fil_inputs_t, encoder) == 16, "rb1_fil_inputs_t layout is part of the API");
_Static_assert(sizeof(rb1_fil_outputs_t) == 60, "rb1_fil_outputs_t layout is part of the API");
_Static_assert(offsetof(rb1_fil_outputs_t, rate_q16) == 36, "rb1_fil_outputs_t layout is part of the API");

static firmware_t fw;

uint32_t rb1_fil_api_version(void)
{
    return RB1_FIL_API_VERSION;
}

size_t rb1_fil_sizeof_inputs(void)
{
    return sizeof(rb1_fil_inputs_t);
}

size_t rb1_fil_sizeof_outputs(void)
{
    return sizeof(rb1_fil_outputs_t);
}

int rb1_fil_init(const uint8_t *cal, size_t cal_len)
{
    if (cal_len > FLASH_CAL_SIZE) {
        return -1;
    }
    host_io_reset();
    if (cal && cal_len) {
        memcpy(host_io.flash + FLASH_CAL_OFF, cal, cal_len);
    }
    fw_init(&fw);
    return 0;
}

void rb1_fil_restart(void)
{
    host_io.reset_requested = false;
    host_io.rx_head = host_io.rx_tail = 0;
    host_io.tx_len = 0;
    fw_init(&fw);
}

void rb1_fil_set_inputs(const rb1_fil_inputs_t *in)
{
    memcpy(host_io.imu.accel, in->accel, sizeof host_io.imu.accel);
    memcpy(host_io.imu.gyro, in->gyro, sizeof host_io.imu.gyro);
    host_io.imu_ok = in->imu_ok != 0;
    host_io.encoder[0] = in->encoder[0];
    host_io.encoder[1] = in->encoder[1];
    host_io.battery_mv = in->battery_mv;
}

void rb1_fil_step(void)
{
    host_io.time_us += LOOP_PERIOD_US;
    fw_tick(&fw);
    fw_background(&fw);
}

void rb1_fil_get_outputs(rb1_fil_outputs_t *out)
{
    memset(out, 0, sizeof *out);
    out->mode = (uint32_t)fw.mode;
    out->duty[0] = host_io.duty[0];
    out->duty[1] = host_io.duty[1];
    out->motors_enabled = host_io.motors_enabled ? 1 : 0;
    out->reset_requested = host_io.reset_requested ? 1 : 0;
    out->flags = fw.flags;
    out->tilt_q16 = fw.est.tilt;
    for (int w = 0; w < 2; w++) {
        out->wheel_cmd_q16[w] = fw.ctl.wheel_cmd[w];
        out->torque_cmd_q16[w] = fw.ctl.torque[w];
    }
    out->selftest_result = fw.selftest_result;
    out->rate_q16 = fw.est.rate;
    out->v_wheel_q16[0] = fw.est.v_wheel[0];
    out->v_wheel_q16[1] = fw.est.v_wheel[1];
    out->v_cmd_q16 = fw.ctl.v_cmd;
    out->accel_q16 = fw.ctl.accel;
    out->travel_mm = fw.est.travel_mm;
}

size_t rb1_fil_uart_send(const uint8_t *buf, size_t len)
{
    size_t n = 0;
    while (n < len) {
        const uint32_t next = (host_io.rx_head + 1u) % HOST_UART_BUF;
        if (next == host_io.rx_tail) {
            break;
        }
        host_io.rx[host_io.rx_head] = buf[n++];
        host_io.rx_head = next;
    }
    return n;
}

size_t rb1_fil_uart_receive(uint8_t *buf, size_t max)
{
    const size_t n = host_io.tx_len < max ? host_io.tx_len : max;
    memcpy(buf, host_io.tx, n);
    memmove(host_io.tx, host_io.tx + n, host_io.tx_len - n);
    host_io.tx_len -= (uint32_t)n;
    return n;
}

int rb1_fil_flash_write(uint32_t off, const uint8_t *buf, size_t len)
{
    if (off > FLASH_END || len > FLASH_END - off) {
        return -1;
    }
    memcpy(host_io.flash + off, buf, len);
    return 0;
}

int rb1_fil_flash_read(uint32_t off, uint8_t *buf, size_t len)
{
    return hal_flash_read(off, buf, len) ? 0 : -1;
}
