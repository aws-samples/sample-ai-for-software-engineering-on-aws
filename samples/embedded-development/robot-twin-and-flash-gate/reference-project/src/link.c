/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "link.h"

#include <string.h>

enum { WAIT_SYNC, WAIT_TYPE, WAIT_LEN, IN_PAYLOAD, WAIT_CRC };

uint8_t link_crc8(const uint8_t *buf, size_t len)
{
    uint8_t crc = 0;
    for (size_t i = 0; i < len; i++) {
        crc ^= buf[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x80u) ? (uint8_t)((crc << 1) ^ 0x07u) : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

static uint8_t crc8_step(uint8_t crc, uint8_t byte)
{
    return link_crc8(&(uint8_t){(uint8_t)(crc ^ byte)}, 1);
}

void link_parser_reset(link_parser_t *p)
{
    memset(p, 0, sizeof *p);
}

bool link_parser_feed(link_parser_t *p, uint8_t byte)
{
    switch (p->state) {
    case WAIT_SYNC:
        if (byte == LINK_SYNC) {
            p->state = WAIT_TYPE;
        }
        return false;
    case WAIT_TYPE:
        p->frame.type = byte;
        p->crc = crc8_step(0, byte);
        p->state = WAIT_LEN;
        return false;
    case WAIT_LEN:
        if (byte > LINK_MAX_PAYLOAD) {
            p->state = WAIT_SYNC;
            return false;
        }
        p->frame.len = byte;
        p->crc = crc8_step(p->crc, byte);
        p->got = 0;
        p->state = byte ? IN_PAYLOAD : WAIT_CRC;
        return false;
    case IN_PAYLOAD:
        p->frame.payload[p->got++] = byte;
        p->crc = crc8_step(p->crc, byte);
        if (p->got == p->frame.len) {
            p->state = WAIT_CRC;
        }
        return false;
    default:
        p->state = WAIT_SYNC;
        if (byte != p->crc) {
            p->crc_errors++;
            return false;
        }
        return true;
    }
}

size_t link_encode(uint8_t type, const uint8_t *payload, uint8_t len, uint8_t *out)
{
    if (len > LINK_MAX_PAYLOAD) {
        return 0;
    }
    out[0] = LINK_SYNC;
    out[1] = type;
    out[2] = len;
    if (len) {
        memcpy(out + 3, payload, len);
    }
    out[3 + len] = link_crc8(out + 1, (size_t)len + 2);
    return (size_t)len + 4;
}

void link_put_u16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & UINT8_MAX);
    p[1] = (uint8_t)(v >> 8);
}

void link_put_u32(uint8_t *p, uint32_t v)
{
    link_put_u16(p, (uint16_t)(v & UINT16_MAX));
    link_put_u16(p + 2, (uint16_t)(v >> 16));
}

uint16_t link_get_u16(const uint8_t *p)
{
    return (uint16_t)(p[0] | (p[1] << 8));
}

size_t link_encode_telemetry(const link_telemetry_t *t, uint8_t *out)
{
    uint8_t pl[16];
    link_put_u16(pl + 0, (uint16_t)t->tilt_centideg);
    link_put_u16(pl + 2, (uint16_t)t->rate_decideg_s);
    link_put_u16(pl + 4, (uint16_t)t->wheel_mm_s[0]);
    link_put_u16(pl + 6, (uint16_t)t->wheel_mm_s[1]);
    link_put_u32(pl + 8, (uint32_t)t->travel_mm);
    link_put_u16(pl + 12, t->battery_mv);
    link_put_u16(pl + 14, t->flags);
    return link_encode(LINK_TELEMETRY, pl, sizeof pl, out);
}

size_t link_encode_value(uint8_t reg, uint32_t value, uint8_t *out)
{
    uint8_t pl[5];
    pl[0] = reg;
    link_put_u32(pl + 1, value);
    return link_encode(LINK_VALUE, pl, sizeof pl, out);
}
