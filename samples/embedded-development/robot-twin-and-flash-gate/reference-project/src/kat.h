/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * Known-answer test of the tilt and speed estimate, the balance controller and the guard [RB1-NOTES p.6 §5.5].
 * kat_run() feeds a fixed sequence of IMU, encoder, battery and drive inputs through them, from reset, and returns the
 * CRC-32 of every output. The expected value in kat_expected.h is what the host build computes: the unit tests fail
 * when it is out of date, and the self-test fails when the controller build computes something else. That catches what
 * the twin cannot see because it runs the host build: integer widths that differ between the two compilers (long, int64
 * helpers), plain char signedness, and undefined behaviour the two optimisers treat differently.
 */
#ifndef RB1_KAT_H
#define RB1_KAT_H

#include <stdbool.h>
#include <stdint.h>

#include "controller.h"
#include "estimator.h"

#define KAT_CYCLES 256u
/* The last of them have a drive target of zero, so the code that runs only when the robot is told to stand still runs
 * too. Part of KAT_CYCLES, so the self-test takes as long as before. */
#define KAT_ZERO_TARGET_CYCLES 64u

typedef struct {
    estimator_t est;
    controller_t ctl;
    uint32_t seed;
    uint32_t crc;
    int32_t enc[2];
    uint32_t done;
} kat_t;

void kat_start(kat_t *k);

/* Runs up to `cycles` more cycles; true when all KAT_CYCLES have run. The self-test runs a few per pass of the main
 * loop, so the main loop keeps answering the link and the watchdog keeps being fed while it runs. */
bool kat_step(kat_t *k, uint32_t cycles);

uint32_t kat_result(const kat_t *k);

/* All of it at once, for the host. */
uint32_t kat_run(void);

#endif
