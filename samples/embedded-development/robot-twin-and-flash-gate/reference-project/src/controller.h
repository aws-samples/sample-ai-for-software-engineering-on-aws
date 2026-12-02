/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * The balance controller, once per loop cycle [RB1-NOTES p.4 §3.1]. A cascade:
 *   1. the balance law turns the tilt from the balance angle, the tilt rate and the commanded speed into a wheel
 *      acceleration, which is integrated into the commanded wheel speed;
 *   2. the guard limits the commanded wheel speed of each wheel;
 *   3. per wheel, the torque is a feed-forward of the acceleration plus a proportional term on the wheel's speed
 *      error; the guard limits it;
 *   4. the duty is the torque over the stall torque plus the back-EMF of the wheel's speed over the no-load speed,
 *      scaled by the battery voltage, from the motor's torque-speed line [RB1-NOTES p.3 §2.2].
 * The current firmware has no position term, so a push makes the robot travel until its speed is back to zero.
 */
#ifndef RB1_CONTROLLER_H
#define RB1_CONTROLLER_H

#include <stdint.h>

#include "estimator.h"
#include "fixed.h"
#include "guard.h"

typedef struct {
    q16_t v_cmd;       /* commanded speed of the axle, m/s, integrated */
    q16_t accel;       /* the acceleration actually applied to v_cmd in the last cycle, m/s^2 */
    q16_t wheel_cmd[2];/* commanded wheel speed after the guard, m/s */
    q16_t torque[2];   /* commanded torque after the guard, N*m */
    int16_t duty[2];   /* Q1.15 */
} controller_t;

typedef struct {
    q16_t target_speed; /* m/s, from the main computer's drive command, 0 without motion enabled */
    q16_t target_turn;  /* deg/s, positive turning left */
    q16_t balance_angle;
    uint16_t battery_mv;
} controller_input_t;

void controller_reset(controller_t *c);

void controller_step(controller_t *c, const estimator_t *est, const controller_input_t *in,
                     const guard_config_t *guard, guard_flags_t *flags);

#endif
