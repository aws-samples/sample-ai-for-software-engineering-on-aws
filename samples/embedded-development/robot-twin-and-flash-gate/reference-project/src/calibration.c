/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "calibration.h"

#include <string.h>

#include "hal.h"
#include "limits.h"

/* CRC-32 of IEEE 802.3, reflected: polynomial 0x04C11DB7 reversed, initial value and final XOR all ones. */
#define CRC32_POLY_REFLECTED 0xEDB88320u

uint32_t rb1_crc32(const uint8_t *buf, size_t len)
{
    return ~rb1_crc32_update(UINT32_MAX, buf, len);
}

uint32_t rb1_crc32_update(uint32_t crc, const uint8_t *buf, size_t len)
{
    for (size_t i = 0; i < len; i++) {
        crc ^= buf[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 1u) ? (crc >> 1) ^ CRC32_POLY_REFLECTED : crc >> 1;
        }
    }
    return crc;
}

static uint16_t get_u16(const uint8_t *p)
{
    return (uint16_t)(p[0] | (p[1] << 8));
}

static uint32_t get_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

bool rb1_cal_parse(const uint8_t *rec, size_t len, rb1_cal_t *out)
{
    memset(out, 0, sizeof *out);
    if (len < RB1_CAL_RECORD_LEN || get_u32(rec) != RB1_CAL_MAGIC || get_u16(rec + 4) != RB1_CAL_VERSION ||
        get_u16(rec + 6) != RB1_CAL_RECORD_LEN || get_u32(rec + 24) != rb1_crc32(rec, 24)) {
        return false;
    }
    for (int i = 0; i < 3; i++) {
        out->accel_offset[i] = (int16_t)get_u16(rec + 8 + 2 * i);
        out->gyro_bias[i] = (int16_t)get_u16(rec + 14 + 2 * i);
    }
    out->balance_angle = (q16_t)get_u32(rec + 20);
    return true;
}

bool rb1_cal_load(rb1_cal_t *out)
{
    uint8_t rec[RB1_CAL_RECORD_LEN];
    if (!hal_flash_read(FLASH_CAL_OFF, rec, sizeof rec)) {
        memset(out, 0, sizeof *out);
        return false;
    }
    return rb1_cal_parse(rec, sizeof rec, out);
}
