/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "boot.h"

#include <stdbool.h>
#include <string.h>

#include "hal.h"
#include "limits.h"

/* MCUboot's image header up to and including the build number of its version. */
#define HEADER_READ_LEN 28u

/* MCUboot's trailer magic for BOOT_MAX_ALIGN 8 (bootutil_public.c). */
static const uint8_t trailer_magic[BOOT_MAGIC_SZ] = {
    0x77, 0xc2, 0x95, 0xf3, 0x60, 0xd2, 0xef, 0x7f, 0x35, 0x52, 0x50, 0x0f, 0x2c, 0xb6, 0x79, 0x80,
};

static bool all_erased(const uint8_t *buf, size_t len)
{
    for (size_t i = 0; i < len; i++) {
        if (buf[i] != 0xFFu) {
            return false;
        }
    }
    return true;
}

boot_confirm_result_t boot_confirm_primary(void)
{
    uint8_t magic[BOOT_MAGIC_SZ];
    uint8_t ok[BOOT_MAX_ALIGN];
    const uint32_t magic_off = FLASH_PRIMARY_OFF + FLASH_SLOT_SIZE - BOOT_MAGIC_SZ;
    const uint32_t ok_off = FLASH_PRIMARY_OFF + BOOT_IMAGE_OK_OFF;

    if (!hal_flash_read(magic_off, magic, sizeof magic) || !hal_flash_read(ok_off, ok, sizeof ok)) {
        return BOOT_FLASH_ERROR;
    }
    if (all_erased(magic, sizeof magic)) {
        return BOOT_NOT_A_TRIAL;
    }
    if (memcmp(magic, trailer_magic, sizeof magic) != 0) {
        return BOOT_BAD_TRAILER;
    }
    if (ok[0] != 0xFFu) {
        /* 0x01, or a value MCUboot reads as a bad flag: either way it does not revert the image, and its own
         * boot_set_confirmed() writes nothing. */
        return BOOT_ALREADY_CONFIRMED;
    }
    uint8_t set[BOOT_MAX_ALIGN];
    memset(set, 0xFF, sizeof set);
    set[0] = 0x01u;
    if (!hal_flash_write(ok_off, set, sizeof set) || !hal_flash_read(ok_off, ok, sizeof ok) || ok[0] != 0x01u) {
        return BOOT_FLASH_ERROR;
    }
    return BOOT_CONFIRMED;
}

bool boot_primary_is_trial(void)
{
    uint8_t magic[BOOT_MAGIC_SZ];
    uint8_t ok = 0;
    if (!hal_flash_read(FLASH_PRIMARY_OFF + FLASH_SLOT_SIZE - BOOT_MAGIC_SZ, magic, sizeof magic) ||
        !hal_flash_read(FLASH_PRIMARY_OFF + BOOT_IMAGE_OK_OFF, &ok, 1)) {
        return false;
    }
    return memcmp(magic, trailer_magic, sizeof magic) == 0 && ok == 0xFFu;
}

uint32_t boot_primary_sequence(void)
{
    uint8_t hdr[HEADER_READ_LEN];
    if (!hal_flash_read(FLASH_PRIMARY_OFF, hdr, sizeof hdr)) {
        return 0;
    }
    const uint32_t magic = (uint32_t)hdr[0] | ((uint32_t)hdr[1] << 8) | ((uint32_t)hdr[2] << 16) |
                           ((uint32_t)hdr[3] << 24);
    if (magic != BOOT_IMAGE_MAGIC) {
        return 0;
    }
    /* ih_ver at offset 20: major, minor, revision (uint16), build number (uint32) at 24. */
    return (uint32_t)hdr[24] | ((uint32_t)hdr[25] << 8) | ((uint32_t)hdr[26] << 16) | ((uint32_t)hdr[27] << 24);
}
