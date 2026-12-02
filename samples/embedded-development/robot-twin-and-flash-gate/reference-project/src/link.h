/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * The serial link to the main computer [RB1-NOTES p.5 §4]: frames 0xA5 <type> <length> <payload> <crc8>, CRC-8/SMBUS
 * (polynomial 0x07, initial value 0) over type, length and payload. Multi-byte fields are little-endian.
 */
#ifndef RB1_LINK_H
#define RB1_LINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define LINK_SYNC 0xA5u
#define LINK_MAX_PAYLOAD 16u
#define LINK_MAX_FRAME (LINK_MAX_PAYLOAD + 4u)

enum {
    LINK_DRIVE = 0x10,
    LINK_MOTION = 0x11,
    LINK_STOP = 0x12,
    LINK_READ = 0x20,
    LINK_VALUE = 0x21,
    LINK_TELEMETRY = 0x30,
};

typedef struct {
    uint8_t type;
    uint8_t len;
    uint8_t payload[LINK_MAX_PAYLOAD];
} link_frame_t;

typedef struct {
    uint8_t state;
    uint8_t got;
    uint8_t crc;
    link_frame_t frame;
    uint32_t crc_errors;
} link_parser_t;

uint8_t link_crc8(const uint8_t *buf, size_t len);

void link_parser_reset(link_parser_t *p);

/* Feeds one byte; true when it completes a frame with a good CRC, which is then in p->frame. */
bool link_parser_feed(link_parser_t *p, uint8_t byte);

/* Encodes a frame into out (at least LINK_MAX_FRAME bytes); returns its length, 0 if the payload is too long. */
size_t link_encode(uint8_t type, const uint8_t *payload, uint8_t len, uint8_t *out);

typedef struct {
    int16_t tilt_centideg;
    int16_t rate_decideg_s;
    int16_t wheel_mm_s[2];
    int32_t travel_mm;
    uint16_t battery_mv;
    uint16_t flags;
} link_telemetry_t;

enum {
    FLAG_FALLEN = 1u << 0,
    FLAG_ON_STAND = 1u << 1,
    FLAG_SPEED_LIMITED = 1u << 2,
    FLAG_TORQUE_LIMITED = 1u << 3,
    FLAG_MOTION_ENABLED = 1u << 4,
};

size_t link_encode_telemetry(const link_telemetry_t *t, uint8_t *out);

/* A value frame answers a read: register (uint8), value (uint32). */
size_t link_encode_value(uint8_t reg, uint32_t value, uint8_t *out);

void link_put_u16(uint8_t *p, uint16_t v);
void link_put_u32(uint8_t *p, uint32_t v);
uint16_t link_get_u16(const uint8_t *p);

#endif
