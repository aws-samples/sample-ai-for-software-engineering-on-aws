# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The two checks that judge with the twin, until the twin exists (build plan item 3): each is BLOCKED, so the
quality gate stays shut. Build plan item 3 gives them the twin's run directory and its trace format."""

import common as c


def body_for(what):
    def body(args, r):
        if not (c.SAMPLE_DIR / "twin").is_dir():
            r.reason(f"no twin in this release (build plan item 3); {what} cannot be judged")
            return c.BLOCKED, "needs the twin"
        r.reason("the twin exists but this check does not read it yet (build plan item 3)")
        return c.BLOCKED, "not implemented for this twin"
    return body


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--run", help="the twin's run directory (build plan item 3)")
