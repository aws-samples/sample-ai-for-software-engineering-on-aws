/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * The actuator guard [RB1-NOTES p.4 §3.3]: after the balance controller and before the PWM, it limits the commanded
 * wheel speed, the commanded torque per wheel and the turn rate the main computer commands, and reports a limit
 * reached in the telemetry flags [RB1-NOTES p.5 §4.3]. REQ-RB1-007 adds a recovery limit here.
 */
#ifndef RB1_GUARD_H
#define RB1_GUARD_H

#include <stdbool.h>
#include <stdint.h>

#include "fixed.h"

typedef struct {
    q16_t speed_limit;  /* m/s at the tyre */
    q16_t torque_limit; /* N*m per wheel */
    q16_t turn_limit;   /* deg/s */
} guard_config_t;

typedef struct {
    uint8_t speed_limited;
    uint8_t torque_limited;
} guard_flags_t;

/* The limits of limits.h. */
guard_config_t guard_default_config(void);

/* True when every limit is in place: positive and no looser than the notes allow. The self-test checks it. */
bool guard_config_ok(const guard_config_t *cfg);

q16_t guard_speed(const guard_config_t *cfg, q16_t v, guard_flags_t *flags);
q16_t guard_torque(const guard_config_t *cfg, q16_t tq, guard_flags_t *flags);
q16_t guard_turn(const guard_config_t *cfg, q16_t turn);

#endif
