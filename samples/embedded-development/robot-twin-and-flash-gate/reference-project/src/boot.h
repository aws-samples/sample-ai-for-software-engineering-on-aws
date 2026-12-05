/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * The firmware's side of the trial start [RB1-NOTES p.6 §5.3, §5.4] (BOOT-TRIAL), written against MCUboot 2.5.0
 * in swap-using-scratch mode with its default BOOT_MAX_ALIGN of 8 (boot/bootutil/src/bootutil_misc.h and
 * bootutil_public.c, https://docs.mcuboot.com/design.html#image-trailer):
 *   - the image trailer ends the slot: the 16-byte magic in its last 16 bytes, and the image-ok byte at
 *     ALIGN_DOWN(slot size - 16 - 8, 8), written as 0x01 followed by seven 0xff;
 *   - after a test swap the primary slot's trailer has a good magic and image-ok unset (0xff); the image confirms
 *     itself by setting image-ok, as boot_set_confirmed() does. A slot with no magic was not swapped in as a trial
 *     (it was written by a programmer) and needs no confirmation.
 * The image header is MCUboot's (magic 0x96f3b83d); the sequence number of the notes is its build number, the last
 * field of the version (ih_ver at offset 20; the build number at offset 24). Build plan item 4 confirms both against
 * the real MCUboot on the emulated board.
 */
#ifndef RB1_BOOT_H
#define RB1_BOOT_H

#include <stdbool.h>
#include <stdint.h>

#include "limits.h"

#define BOOT_MAX_ALIGN 8u
#define BOOT_MAGIC_SZ 16u
#define BOOT_IMAGE_MAGIC 0x96f3b83du
#define BOOT_IMAGE_OK_OFF (((FLASH_SLOT_SIZE - BOOT_MAGIC_SZ - BOOT_MAX_ALIGN) / BOOT_MAX_ALIGN) * BOOT_MAX_ALIGN)

typedef enum {
    BOOT_CONFIRMED = 0,      /* image-ok set now, and read back */
    BOOT_ALREADY_CONFIRMED,  /* nothing to do */
    BOOT_NOT_A_TRIAL,        /* no trailer magic: nothing to confirm */
    BOOT_BAD_TRAILER,        /* magic neither good nor erased */
    BOOT_FLASH_ERROR,
} boot_confirm_result_t;

boot_confirm_result_t boot_confirm_primary(void);

/* True when the image in the primary slot runs as an unconfirmed trial: a good trailer magic and image-ok unset.
 * Only then does a reset make MCUboot swap the previous image back. */
bool boot_primary_is_trial(void);

/* The build number in the primary slot's image header, or 0 without a valid header. */
uint32_t boot_primary_sequence(void);

#endif
