/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * The calibration data in the calibration area [RB1-NOTES p.6 §5.2] (CAL-DATA). The firmware only reads it; the
 * calibration procedure writes it, and tools/make-calibration.py makes a file for the twin and the emulated board.
 *
 * Layout, little-endian, at the start of the area (the rest is 0xff):
 *   0  uint32 magic 0x4C434252 ("RBCL")   4  uint16 version (1)   6  uint16 length of this record (28)
 *   8  int16 accel offset x, y, z (LSB)  14  int16 gyro bias x, y, z (LSB)
 *  20  int32 balance angle (Q16.16 deg)  24  uint32 CRC-32 (IEEE 802.3) of bytes 0 to 23
 */
#ifndef RB1_CALIBRATION_H
#define RB1_CALIBRATION_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "fixed.h"

#define RB1_CAL_MAGIC 0x4C434252u
#define RB1_CAL_VERSION 1u
#define RB1_CAL_RECORD_LEN 28u

typedef struct {
    int16_t accel_offset[3];
    int16_t gyro_bias[3];
    q16_t balance_angle;
} rb1_cal_t;

uint32_t rb1_crc32(const uint8_t *buf, size_t len);

/* The same CRC in parts: start with UINT32_MAX, feed each part, and invert the result at the end. */
uint32_t rb1_crc32_update(uint32_t crc, const uint8_t *buf, size_t len);

/* Parses a record; false, with *out zeroed, if the magic, version, length or CRC is wrong. */
bool rb1_cal_parse(const uint8_t *rec, size_t len, rb1_cal_t *out);

/* Reads and parses the record from the calibration area through the HAL. */
bool rb1_cal_load(rb1_cal_t *out);

#endif
