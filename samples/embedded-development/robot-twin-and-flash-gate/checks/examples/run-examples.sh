#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# checks/examples/run-examples.sh <scratch dir>: every check on the reference project, and on copies with one
# seeded fault each (see run_examples.py). Run in the build environment of reference-project/tools/Dockerfile.
# checks/examples/run-examples.sh --twin <release build> <candidate A> <candidate B> <scratch dir>: fidelity.sh and
# twin.sh, passing and failing, in the twin's environment (twin/fidelity/Dockerfile).
exec python3 "$(dirname "$0")/run_examples.py" "$@"
