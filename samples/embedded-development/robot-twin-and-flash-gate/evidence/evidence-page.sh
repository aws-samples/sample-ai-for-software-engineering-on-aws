#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# evidence/evidence-page.sh --results <dir>: see evidence/README.md. Exits 0 when the page is written, 1 when the
# results directory is refused (no page), 2 on a usage error.
exec python3 "$(dirname "$0")/evidence_page.py" "$@"
