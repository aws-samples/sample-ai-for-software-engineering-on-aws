# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The firmware in the loop: loads the host build's librb1_fil.so with ctypes, after checking it against its build.

The interface is reference-project/src/hal/host/rb1_fil.h. The library holds one firmware instance and is not
thread-safe, so a process loads one library and runs its scenarios one after another; parallel runs are separate
processes. A second, different library path in the same process is refused. Before anything runs, the library must
be the one its build recorded (the SHA-256 in candidate.json of the same build, since the digest depends on the host
architecture) and speak this harness's interface version and structure sizes. Otherwise FilRefused is raised and
nothing is run.
"""
import ctypes as C
import hashlib
import json
import os

API_VERSION = 1  # RB1_FIL_API_VERSION of rb1_fil.h

MODE_SELFTEST, MODE_IDLE, MODE_BALANCING, MODE_FALLEN, MODE_HALTED = range(5)


class Inputs(C.Structure):
    _fields_ = [("accel", C.c_int16 * 3), ("gyro", C.c_int16 * 3), ("imu_ok", C.c_uint8), ("pad0", C.c_uint8 * 3),
                ("encoder", C.c_int32 * 2), ("battery_mv", C.c_uint16), ("pad1", C.c_uint16)]


class Outputs(C.Structure):
    _fields_ = [("mode", C.c_uint32), ("duty", C.c_int16 * 2), ("motors_enabled", C.c_uint8),
                ("reset_requested", C.c_uint8), ("flags", C.c_uint16), ("tilt_q16", C.c_int32),
                ("wheel_cmd_q16", C.c_int32 * 2), ("torque_cmd_q16", C.c_int32 * 2), ("selftest_result", C.c_uint8),
                ("pad0", C.c_uint8 * 3), ("rate_q16", C.c_int32), ("v_wheel_q16", C.c_int32 * 2),
                ("v_cmd_q16", C.c_int32), ("accel_q16", C.c_int32), ("travel_mm", C.c_int32)]


class FilRefused(Exception):
    """The library is not the recorded build, or does not speak this harness's interface."""


_loaded_path = None  # the one library this process has loaded (one firmware instance per process)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def recorded_digest(record, lib_path):
    """The SHA-256 the build record gives for this library: the entry whose file name is the library's
    (build-host/librb1_fil.so, or .dylib on macOS)."""
    name = os.path.basename(lib_path)
    hits = [v for k, v in record.get("sha256", {}).items() if os.path.basename(k) == name]
    if len(hits) != 1 or not hits[0]:
        raise FilRefused(f"the build record has no single SHA-256 for {name}")
    return hits[0]


class Firmware:
    """One firmware instance, behind the checks of the module docstring."""

    def __init__(self, lib_path, record_path):
        with open(record_path, encoding="utf-8") as f:
            self.record = json.load(f)
        want = recorded_digest(self.record, lib_path)
        self.sha256 = sha256_file(lib_path)
        if self.sha256 != want:
            raise FilRefused(f"SHA-256 of {os.path.basename(lib_path)} is {self.sha256}, the build recorded {want}")
        global _loaded_path
        path = os.path.realpath(lib_path)
        if _loaded_path not in (None, path):
            # ctypes loads a second path as a second library: a second firmware instance in this process.
            raise FilRefused(f"this process already loaded {_loaded_path}; run another library in another process")
        lib = C.CDLL(path)
        _loaded_path = path
        lib.rb1_fil_api_version.restype = C.c_uint32
        lib.rb1_fil_sizeof_inputs.restype = C.c_size_t
        lib.rb1_fil_sizeof_outputs.restype = C.c_size_t
        lib.rb1_fil_init.restype = C.c_int
        lib.rb1_fil_init.argtypes = [C.c_char_p, C.c_size_t]
        lib.rb1_fil_uart_receive.restype = C.c_size_t
        self.check_interface(lib)
        self.lib = lib
        self.inputs, self.outputs = Inputs(), Outputs()
        self._rx = (C.c_uint8 * 512)()

    @staticmethod
    def check_interface(lib):
        got = (lib.rb1_fil_api_version(), lib.rb1_fil_sizeof_inputs(), lib.rb1_fil_sizeof_outputs())
        want = (API_VERSION, C.sizeof(Inputs), C.sizeof(Outputs))
        if got != want:
            raise FilRefused(f"interface (version, sizeof inputs, sizeof outputs) is {got}, the harness has {want}")

    def init(self, cal):
        if self.lib.rb1_fil_init(cal, len(cal)) != 0:
            raise FilRefused("rb1_fil_init refused the calibration record")

    def step(self, accel, gyro, encoder, battery_mv):
        """One 5 ms loop cycle with these raw inputs; returns the outputs."""
        i = self.inputs
        i.accel[:] = accel
        i.gyro[:] = gyro
        i.imu_ok = 1
        i.encoder[:] = encoder
        i.battery_mv = battery_mv
        self.lib.rb1_fil_set_inputs(C.byref(i))
        self.lib.rb1_fil_step()
        self.lib.rb1_fil_get_outputs(C.byref(self.outputs))
        # Telemetry is drained so the host UART never fills; the twin judges by physics, not by telemetry.
        self.lib.rb1_fil_uart_receive(self._rx, len(self._rx))
        return self.outputs
