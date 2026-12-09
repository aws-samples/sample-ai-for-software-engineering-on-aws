#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Writes the calibration area (4 KiB, src/calibration.h) for the twin or the emulated board's flash file.

The values are a robot's own calibration [RB1-NOTES p.6 §5.2]; the robot notes give none (§2.4). The twin's
calibration data (build plan item 3) holds its balance angle. Example:
    tools/make-calibration.py --balance-angle-deg 1.7 --out calibration.bin
"""
import argparse
import struct
import sys
import zlib

MAGIC, VERSION, LENGTH, AREA = 0x4C434252, 1, 28, 4096


def record(balance_deg, accel_offset, gyro_bias):
    q16 = round(balance_deg * 65536)
    body = struct.pack("<IHH3h3hi", MAGIC, VERSION, LENGTH, *accel_offset, *gyro_bias, q16)
    return body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--balance-angle-deg", type=float, required=True)
    ap.add_argument("--accel-offset", type=int, nargs=3, default=(0, 0, 0), metavar=("X", "Y", "Z"),
                    help="accelerometer offsets, LSB")
    ap.add_argument("--gyro-bias", type=int, nargs=3, default=(0, 0, 0), metavar=("X", "Y", "Z"),
                    help="gyroscope bias at the factory, LSB")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if not -45.0 < a.balance_angle_deg < 45.0:
        ap.error("--balance-angle-deg must be within +-45 deg")
    rec = record(a.balance_angle_deg, a.accel_offset, a.gyro_bias)
    with open(a.out, "wb") as f:
        f.write(rec + b"\xff" * (AREA - len(rec)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
