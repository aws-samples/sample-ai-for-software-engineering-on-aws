#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/fidelity.sh: the twin's error on the recorded pushes, judged in the twin.

BLOCKED until the twin exists (build plan item 3).
"""

import sys

import common as c
import check_twin_pending as pending

if __name__ == "__main__":
    WHAT = "the twin's error on the recorded pushes"
    sys.exit(c.main("fidelity", "simulation", pending.add_args, pending.body_for(WHAT)))
