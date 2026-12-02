/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
#ifndef RB1_TEST_SUPPORT_H
#define RB1_TEST_SUPPORT_H

#include <stddef.h>
#include <stdint.h>

#include "firmware.h"
#include "hal_host.h"

#define Q16F(x) ((q16_t)((x) * 65536.0 + ((x) >= 0 ? 0.5 : -0.5)))
#define TO_F(q) ((double)(q) / 65536.0)

/* A calibration record (28 bytes) with zero offsets and biases and the given balance angle. */
void make_cal(double balance_deg, uint8_t rec[RB1_CAL_RECORD_LEN]);

/* Erased flash with a calibration record, upright IMU at tilt_deg and at rest. */
void setup_io(double balance_deg, double tilt_deg);

/* The IMU at rest at this tilt. */
void set_tilt(double tilt_deg);

/* One loop cycle and its background, as the host harness does. */
void step(firmware_t *fw, int cycles);

/* Puts a frame from the main computer into the controller's receive buffer. */
void send_frame(uint8_t type, const uint8_t *payload, uint8_t len);

/* Finds the last frame of this type the controller sent since the last call; returns its payload length or -1. */
int last_sent(uint8_t type, uint8_t *payload);

/* Runs the self-test, its known-answer test and the confirmation; returns the mode. */
fw_mode_t pass_selftest(firmware_t *fw);

#endif
