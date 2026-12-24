# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The harness refuses a library that is not the recorded build or does not speak its interface."""
import ctypes as C
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import support

import fil


class Refusals(unittest.TestCase):
    def setUp(self):
        self.lib, self.record = support.build()
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def record_with(self, **sha):
        with open(self.record, encoding="utf-8") as f:
            rec = json.load(f)
        rec["sha256"].update(sha)
        path = os.path.join(self.tmp, "candidate.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        return path

    def test_the_recorded_build_loads(self):
        fw = fil.Firmware(self.lib, self.record)
        self.assertEqual(fw.sha256, fil.sha256_file(self.lib))

    def test_a_digest_other_than_the_recorded_one_is_refused(self):
        rec = self.record_with(**{"build-host/librb1_fil.so": "0" * 64})
        with self.assertRaisesRegex(fil.FilRefused, "SHA-256"):
            fil.Firmware(self.lib, rec)

    def test_a_changed_library_is_refused(self):
        changed = os.path.join(self.tmp, "librb1_fil.so")
        shutil.copy(self.lib, changed)
        with open(changed, "ab") as f:
            f.write(b"\0")
        with self.assertRaisesRegex(fil.FilRefused, "SHA-256"):
            fil.Firmware(changed, self.record)

    def test_a_record_without_the_library_is_refused(self):
        rec = self.record_with(**{"build-host/librb1_fil.so": None})
        with self.assertRaisesRegex(fil.FilRefused, "no single SHA-256"):
            fil.Firmware(self.lib, rec)

    def test_other_structure_sizes_are_refused(self):
        class Short(C.Structure):
            _fields_ = [(n, t) for n, t in fil.Outputs._fields_ if n != "travel_mm"]

        with mock.patch.object(fil, "Outputs", Short):
            with self.assertRaisesRegex(fil.FilRefused, "sizeof"):
                fil.Firmware(self.lib, self.record)
        with mock.patch.object(fil, "Inputs", Short):
            with self.assertRaisesRegex(fil.FilRefused, "sizeof"):
                fil.Firmware(self.lib, self.record)

    def test_another_api_version_is_refused(self):
        with mock.patch.object(fil, "API_VERSION", fil.API_VERSION + 1):
            with self.assertRaisesRegex(fil.FilRefused, "version"):
                fil.Firmware(self.lib, self.record)

    def test_a_second_library_in_the_same_process_is_refused(self):
        fil.Firmware(self.lib, self.record)  # this process's one library (the tests load the release build only)
        # The same build at another path: ctypes would load it as a second library, a second firmware instance.
        other = os.path.join(self.tmp, os.path.basename(self.lib))
        shutil.copy(self.lib, other)
        with self.assertRaisesRegex(fil.FilRefused, "already loaded"):
            fil.Firmware(other, self.record)
        fil.Firmware(self.lib, self.record)  # the same one again is fine


if __name__ == "__main__":
    unittest.main()
