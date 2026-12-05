#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/twin.sh: the frozen push tests, judged in the twin.

BLOCKED until the twin exists (build plan item 3).
"""

import sys

import common as c
import check_twin_pending as pending

if __name__ == "__main__":
    WHAT = "the frozen push tests"
    sys.exit(c.main("twin", "simulation", pending.add_args, pending.body_for(WHAT)))
