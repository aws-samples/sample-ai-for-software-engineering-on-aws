/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include <string.h>

#include "link.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_crc8_smbus_check_value(void)
{
    /* The catalogued check value of CRC-8/SMBUS over "123456789". */
    TEST_ASSERT_EQUAL_HEX8(0xF4, link_crc8((const uint8_t *)"123456789", 9));
}

static bool feed_all(link_parser_t *p, const uint8_t *buf, size_t n, int *frames)
{
    bool last = false;
    for (size_t i = 0; i < n; i++) {
        last = link_parser_feed(p, buf[i]);
        if (last) {
            (*frames)++;
        }
    }
    return last;
}

static void test_a_drive_frame_round_trips(void)
{
    uint8_t pl[4];
    link_put_u16(pl, (uint16_t)-250);
    link_put_u16(pl + 2, 900);
    uint8_t buf[LINK_MAX_FRAME];
    const size_t n = link_encode(LINK_DRIVE, pl, 4, buf);
    TEST_ASSERT_EQUAL_size_t(8, n);
    TEST_ASSERT_EQUAL_HEX8(LINK_SYNC, buf[0]);

    link_parser_t p;
    link_parser_reset(&p);
    int frames = 0;
    TEST_ASSERT_TRUE(feed_all(&p, buf, n, &frames));
    TEST_ASSERT_EQUAL_INT(1, frames);
    TEST_ASSERT_EQUAL_HEX8(LINK_DRIVE, p.frame.type);
    TEST_ASSERT_EQUAL_INT16(-250, (int16_t)link_get_u16(p.frame.payload));
    TEST_ASSERT_EQUAL_INT16(900, (int16_t)link_get_u16(p.frame.payload + 2));
}

static void test_a_bad_crc_or_length_is_dropped_and_the_next_frame_is_read(void)
{
    uint8_t buf[2 * LINK_MAX_FRAME + 8];
    size_t n = link_encode(LINK_STOP, NULL, 0, buf);
    buf[n - 1] ^= 0x01u;
    const uint8_t too_long[] = {LINK_SYNC, LINK_DRIVE, 200};
    memcpy(buf + n, too_long, sizeof too_long);
    n += sizeof too_long;
    n += link_encode(LINK_MOTION, (const uint8_t[]){0}, 1, buf + n);

    link_parser_t p;
    link_parser_reset(&p);
    int frames = 0;
    feed_all(&p, buf, n, &frames);
    TEST_ASSERT_EQUAL_INT(1, frames);
    TEST_ASSERT_EQUAL_HEX8(LINK_MOTION, p.frame.type);
    TEST_ASSERT_EQUAL_UINT32(1, p.crc_errors);
}

static void test_telemetry_fields_and_order(void)
{
    const link_telemetry_t t = {-1234, 56, {-800, 799}, -150, 7400, FLAG_ON_STAND | FLAG_MOTION_ENABLED};
    uint8_t buf[LINK_MAX_FRAME];
    TEST_ASSERT_EQUAL_size_t(20, link_encode_telemetry(&t, buf));
    TEST_ASSERT_EQUAL_HEX8(LINK_TELEMETRY, buf[1]);
    TEST_ASSERT_EQUAL_UINT8(16, buf[2]);
    const uint8_t *pl = buf + 3;
    TEST_ASSERT_EQUAL_INT16(-1234, (int16_t)link_get_u16(pl));
    TEST_ASSERT_EQUAL_INT16(56, (int16_t)link_get_u16(pl + 2));
    TEST_ASSERT_EQUAL_INT16(-800, (int16_t)link_get_u16(pl + 4));
    TEST_ASSERT_EQUAL_INT16(799, (int16_t)link_get_u16(pl + 6));
    TEST_ASSERT_EQUAL_INT32(-150, (int32_t)(link_get_u16(pl + 8) | ((uint32_t)link_get_u16(pl + 10) << 16)));
    TEST_ASSERT_EQUAL_UINT16(7400, link_get_u16(pl + 12));
    TEST_ASSERT_EQUAL_UINT16(FLAG_ON_STAND | FLAG_MOTION_ENABLED, link_get_u16(pl + 14));
    TEST_ASSERT_EQUAL_HEX8(link_crc8(buf + 1, 18), buf[19]);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_crc8_smbus_check_value);
    RUN_TEST(test_a_drive_frame_round_trips);
    RUN_TEST(test_a_bad_crc_or_length_is_dropped_and_the_next_frame_is_read);
    RUN_TEST(test_telemetry_fields_and_order);
    return UNITY_END();
}
