/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "fixed.h"

#define DEG_HALF_TURN (180 * Q16_ONE)
#define DEG_FULL_TURN (360 * Q16_ONE)

int32_t fx_sat32(int64_t v)
{
    if (v > INT32_MAX) {
        return INT32_MAX;
    }
    if (v < INT32_MIN) {
        return INT32_MIN;
    }
    return (int32_t)v;
}

/* Divides by 2^s, rounding to nearest with halves away from zero, without shifting a negative value. */
static int64_t div_pow2_round(int64_t p, int s)
{
    const int64_t d = (int64_t)1 << s;
    if (p >= 0) {
        return (p + d / 2) / d;
    }
    return -((-p + d / 2) / d);
}

q16_t fx_mul_gain(int32_t x, gain_t g)
{
    int64_t p = (int64_t)x * g.m;
    const int s = 15 - g.e;
    if (s > 0) {
        p = div_pow2_round(p, s);
    } else if (s < 0) {
        p = p * ((int64_t)1 << -s);
    }
    return fx_sat32(p);
}

q16_t fx_mul(q16_t x, q16_t y)
{
    return fx_sat32(div_pow2_round((int64_t)x * y, 16));
}

q16_t fx_clamp(q16_t x, q16_t limit, uint8_t *hit)
{
    if (x > limit) {
        *hit = 1;
        return limit;
    }
    if (x < -limit) {
        *hit = 1;
        return -limit;
    }
    return x;
}

/* atan(2^-i) in Q16.16 degrees. */
static const int32_t atan_table[16] = {
    2949120, 1740967, 919879, 466945, 234379, 117304, 58666, 29335,
    14668, 7334, 3667, 1833, 917, 458, 229, 115,
};

q16_t fx_atan2_deg(int32_t y, int32_t x)
{
    int32_t angle = 0;
    int64_t xi = x;
    int64_t yi = y;
    if (xi == 0 && yi == 0) {
        return 0;
    }
    if (yi == 0 && xi < 0) {
        return DEG_HALF_TURN;
    }
    /* Rotate into the right half-plane first: CORDIC converges for |angle| <= 99.9 deg. */
    if (xi < 0) {
        xi = -xi;
        yi = -yi;
        angle = (y >= 0) ? DEG_HALF_TURN : -DEG_HALF_TURN;
    }
    /* Scale up for precision; |x|, |y| <= 2^31 so 2^31 x 2^8 x 1.65 fits in int64. */
    xi *= 256;
    yi *= 256;
    for (int i = 0; i < 16; i++) {
        const int64_t xs = xi / ((int64_t)1 << i);
        const int64_t ys = yi / ((int64_t)1 << i);
        if (yi > 0) {
            xi += ys;
            yi -= xs;
            angle += atan_table[i];
        } else {
            xi -= ys;
            yi += xs;
            angle -= atan_table[i];
        }
    }
    /* The CORDIC residual can leave an angle on the negative x axis just outside (-180, 180]. */
    if (angle <= -DEG_HALF_TURN) {
        angle += DEG_FULL_TURN;
    } else if (angle > DEG_HALF_TURN) {
        angle -= DEG_FULL_TURN;
    }
    return angle;
}
