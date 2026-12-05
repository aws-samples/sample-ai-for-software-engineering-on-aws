#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Loads librb1_fil.so with ctypes, as the twin does, and runs it from the stand to balancing."""
import ctypes as C
import struct
import sys
import zlib


class Inputs(C.Structure):
    _fields_ = [("accel", C.c_int16 * 3), ("gyro", C.c_int16 * 3), ("imu_ok", C.c_uint8), ("pad0", C.c_uint8 * 3),
                ("encoder", C.c_int32 * 2), ("battery_mv", C.c_uint16), ("pad1", C.c_uint16)]


class Outputs(C.Structure):
    _fields_ = [("mode", C.c_uint32), ("duty", C.c_int16 * 2), ("motors_enabled", C.c_uint8),
                ("reset_requested", C.c_uint8), ("flags", C.c_uint16), ("tilt_q16", C.c_int32),
                ("wheel_cmd_q16", C.c_int32 * 2), ("torque_cmd_q16", C.c_int32 * 2), ("selftest_result", C.c_uint8),
                ("pad0", C.c_uint8 * 3), ("rate_q16", C.c_int32), ("v_wheel_q16", C.c_int32 * 2),
                ("v_cmd_q16", C.c_int32), ("accel_q16", C.c_int32), ("travel_mm", C.c_int32)]


def fail(msg):
    print("FAIL:", msg)
    sys.exit(1)


def main(path):
    lib = C.CDLL(path)
    lib.rb1_fil_api_version.restype = C.c_uint32
    lib.rb1_fil_sizeof_inputs.restype = C.c_size_t
    lib.rb1_fil_sizeof_outputs.restype = C.c_size_t
    lib.rb1_fil_uart_receive.restype = C.c_size_t
    if lib.rb1_fil_api_version() != 1:
        fail("API version")
    if lib.rb1_fil_sizeof_inputs() != C.sizeof(Inputs) or lib.rb1_fil_sizeof_outputs() != C.sizeof(Outputs):
        fail("structure sizes differ from the header")
    if hasattr(lib, "fw_tick") or hasattr(lib, "host_io"):
        fail("the library exports more than rb1_fil_*")

    body = struct.pack("<IHH3h3hi", 0x4C434252, 1, 28, 0, 0, 0, 0, 0, 0, 0)
    cal = body + struct.pack("<I", zlib.crc32(body))
    if lib.rb1_fil_init(cal, len(cal)) != 0:
        fail("init")
    inp, out = Inputs(), Outputs()
    inp.imu_ok, inp.battery_mv = 1, 7400
    inp.accel[0], inp.accel[2] = 2171, 3474  # on the stand, leaning back 32 deg
    lib.rb1_fil_set_inputs(C.byref(inp))
    for _ in range(120):
        lib.rb1_fil_step()
    lib.rb1_fil_get_outputs(C.byref(out))
    if out.selftest_result != 0 or out.mode != 1 or not out.flags & 0x2 or out.motors_enabled:
        fail(f"on the stand: mode {out.mode} self-test {out.selftest_result} flags {out.flags:#x}")
    inp.accel[0], inp.accel[2] = 0, 4096  # stood up
    lib.rb1_fil_set_inputs(C.byref(inp))
    for _ in range(200):
        lib.rb1_fil_step()
    lib.rb1_fil_get_outputs(C.byref(out))
    if out.mode != 2 or not out.motors_enabled:
        fail(f"stood up: mode {out.mode}")
    buf = (C.c_uint8 * 512)()
    n = lib.rb1_fil_uart_receive(buf, 512)
    if n < 20 or buf[0] != 0xA5:
        fail("no telemetry")
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
