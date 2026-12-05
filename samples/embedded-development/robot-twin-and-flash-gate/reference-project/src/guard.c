/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#include "guard.h"

#include "limits.h"

guard_config_t guard_default_config(void)
{
    const guard_config_t cfg = {GUARD_SPEED_Q16, GUARD_TORQUE_Q16, GUARD_TURN_Q16};
    return cfg;
}

bool guard_config_ok(const guard_config_t *cfg)
{
    return cfg->speed_limit > 0 && cfg->speed_limit <= GUARD_SPEED_Q16 && cfg->torque_limit > 0 &&
           cfg->torque_limit <= GUARD_TORQUE_Q16 && cfg->turn_limit > 0 && cfg->turn_limit <= GUARD_TURN_Q16;
}

q16_t guard_speed(const guard_config_t *cfg, q16_t v, guard_flags_t *flags)
{
    return fx_clamp(v, cfg->speed_limit, &flags->speed_limited);
}

q16_t guard_torque(const guard_config_t *cfg, q16_t tq, guard_flags_t *flags)
{
    return fx_clamp(tq, cfg->torque_limit, &flags->torque_limited);
}

q16_t guard_turn(const guard_config_t *cfg, q16_t turn)
{
    uint8_t unused = 0;
    return fx_clamp(turn, cfg->turn_limit, &unused);
}
