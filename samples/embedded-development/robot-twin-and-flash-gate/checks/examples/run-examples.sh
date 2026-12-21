#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# checks/examples/run-examples.sh <scratch dir>: every check on the reference project, and on copies with one
# seeded fault each (see run_examples.py). Run in the build environment of reference-project/tools/Dockerfile.
exec python3 "$(dirname "$0")/run_examples.py" "$@"
