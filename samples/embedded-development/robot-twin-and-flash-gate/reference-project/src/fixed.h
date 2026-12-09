/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/* Fixed-point arithmetic of [RB1-NOTES p.4 §3.2]: the controller has no floating-point unit [TR §1.3]. */
#ifndef RB1_FIXED_H
#define RB1_FIXED_H

#include <stdint.h>

/* Q16.16: 16 integer bits, 16 fraction bits. Angles are in degrees, rates in degrees per second. */
typedef int32_t q16_t;
#define Q16_ONE 65536

/* A gain: a Q1.15 mantissa m and an exponent e, with the value m / 32768 x 2^e. */
typedef struct {
    int16_t m;
    int8_t e;
} gain_t;
#define GAIN(m, e) ((gain_t){(int16_t)(m), (int8_t)(e)})

/* x times the gain, rounded to nearest and saturated to the q16_t range. */
q16_t fx_mul_gain(int32_t x, gain_t g);

/* x times y, both Q16.16, rounded to nearest and saturated. */
q16_t fx_mul(q16_t x, q16_t y);

/* x limited to [-limit, limit]; *hit is set to 1 when x was limited. limit must not be negative. */
q16_t fx_clamp(q16_t x, q16_t limit, uint8_t *hit);

/* The angle of the vector (x, y) from the x axis, in Q16.16 degrees in (-180, 180], by CORDIC. */
q16_t fx_atan2_deg(int32_t y, int32_t x);

int32_t fx_sat32(int64_t v);

#endif
