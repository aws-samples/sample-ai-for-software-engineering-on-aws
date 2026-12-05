/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include <string.h>

#include "boot.h"
#include "link.h"
#include "test_support.h"
#include "unity.h"

static const uint8_t magic[16] = {
    0x77, 0xc2, 0x95, 0xf3, 0x60, 0xd2, 0xef, 0x7f, 0x35, 0x52, 0x50, 0x0f, 0x2c, 0xb6, 0x79, 0x80,
};
#define SLOT_END (FLASH_PRIMARY_OFF + FLASH_SLOT_SIZE)

void setUp(void)
{
    host_io_reset();
}

void tearDown(void)
{
}

static void test_the_image_ok_offset_is_mcuboot_s(void)
{
    /* ALIGN_DOWN(256 KiB - 16 - 8, 8): the image-ok byte is 24 bytes before the end of the slot. */
    TEST_ASSERT_EQUAL_UINT32(FLASH_SLOT_SIZE - 24u, BOOT_IMAGE_OK_OFF);
}

static void test_a_trial_image_confirms_itself_in_the_primary_trailer(void)
{
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    TEST_ASSERT_EQUAL_INT(BOOT_CONFIRMED, boot_confirm_primary());
    const uint8_t expect[8] = {0x01, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
    TEST_ASSERT_EQUAL_HEX8_ARRAY(expect, host_io.flash + SLOT_END - 24, 8);
    /* Nothing else in the slot or the secondary slot changed. */
    TEST_ASSERT_EQUAL_HEX8(0xff, host_io.flash[SLOT_END - 25]);
    TEST_ASSERT_EQUAL_HEX8(0xff, host_io.flash[FLASH_SECONDARY_OFF + FLASH_SLOT_SIZE - 24]);
    TEST_ASSERT_EQUAL_INT(BOOT_ALREADY_CONFIRMED, boot_confirm_primary());
    TEST_ASSERT_EQUAL_UINT32(1, host_io.flash_writes);
}

static void test_no_magic_means_no_trial_and_no_write(void)
{
    TEST_ASSERT_EQUAL_INT(BOOT_NOT_A_TRIAL, boot_confirm_primary());
    TEST_ASSERT_EQUAL_UINT32(0, host_io.flash_writes);
}

static void test_an_image_ok_byte_mcuboot_reads_as_bad_is_left_alone(void)
{
    /* MCUboot does not revert this image and its boot_set_confirmed() writes nothing: neither does the firmware. */
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    host_io.flash[SLOT_END - 24] = 0x00;
    TEST_ASSERT_FALSE(boot_primary_is_trial());
    TEST_ASSERT_EQUAL_INT(BOOT_ALREADY_CONFIRMED, boot_confirm_primary());
    TEST_ASSERT_EQUAL_UINT32(0, host_io.flash_writes);
}

static void test_only_a_good_magic_with_image_ok_unset_is_a_trial(void)
{
    TEST_ASSERT_FALSE(boot_primary_is_trial());
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    TEST_ASSERT_TRUE(boot_primary_is_trial());
    TEST_ASSERT_EQUAL_INT(BOOT_CONFIRMED, boot_confirm_primary());
    TEST_ASSERT_FALSE(boot_primary_is_trial());
}

static void test_a_bad_magic_or_a_failed_write_is_an_error(void)
{
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    host_io.flash[SLOT_END - 1] = 0x00;
    TEST_ASSERT_EQUAL_INT(BOOT_BAD_TRAILER, boot_confirm_primary());
    host_io_reset();
    memcpy(host_io.flash + SLOT_END - 16, magic, sizeof magic);
    host_io.flash_write_fails = true;
    TEST_ASSERT_EQUAL_INT(BOOT_FLASH_ERROR, boot_confirm_primary());
}

static void test_the_sequence_number_is_the_header_s_build_number(void)
{
    TEST_ASSERT_EQUAL_UINT32(0, boot_primary_sequence());
    uint8_t *h = host_io.flash + FLASH_PRIMARY_OFF;
    link_put_u32(h, BOOT_IMAGE_MAGIC);
    h[20] = 1;               /* major */
    h[21] = 0;               /* minor */
    link_put_u16(h + 22, 0); /* revision */
    link_put_u32(h + 24, 42);
    TEST_ASSERT_EQUAL_UINT32(42, boot_primary_sequence());
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_the_image_ok_offset_is_mcuboot_s);
    RUN_TEST(test_a_trial_image_confirms_itself_in_the_primary_trailer);
    RUN_TEST(test_no_magic_means_no_trial_and_no_write);
    RUN_TEST(test_an_image_ok_byte_mcuboot_reads_as_bad_is_left_alone);
    RUN_TEST(test_only_a_good_magic_with_image_ok_unset_is_a_trial);
    RUN_TEST(test_a_bad_magic_or_a_failed_write_is_an_error);
    RUN_TEST(test_the_sequence_number_is_the_header_s_build_number);
    return UNITY_END();
}
