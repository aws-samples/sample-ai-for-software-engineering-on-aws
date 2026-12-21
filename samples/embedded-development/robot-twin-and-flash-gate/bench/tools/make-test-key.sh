#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# Makes the bench's ECDSA P-256 TEST key, outside the repository: <dir>/bench-ec-p256.pem (the private key, mode 600)
# and <dir>/bench-ec-p256.pub.pem (its public key, which the bootloader build embeds). <dir> is created with mode 700.
# It is a test key for an emulated board; a team uses its own key, held by the build server's signing step (build
# plan item 6). Refuses to overwrite an existing key. Needs imgtool (the board image, bench/tools/Dockerfile). Make
# the folder on the host first: on Linux, Docker creates a missing bind-mount folder as root, and chmod then fails.
#   mkdir -p -m 700 ~/workplace/robot-bench/keys
#   docker run --rm -u "$(id -u):$(id -g)" -v ~/workplace/robot-bench/keys:/keys -v "$PWD":/work rb1-board \
#       bench/tools/make-test-key.sh /keys
set -eu
dir=${1:?usage: make-test-key.sh <dir>}
mkdir -p "$dir"
chmod 700 "$dir"
key=$dir/bench-ec-p256.pem
if [ -e "$key" ]; then
    echo "$key exists; not overwriting it" >&2
    exit 1
fi
umask 077
imgtool keygen -k "$key" -t ecdsa-p256
imgtool getpub -k "$key" -e pem > "$dir/bench-ec-p256.pub.pem"
chmod 600 "$key"
chmod 644 "$dir/bench-ec-p256.pub.pem"
echo "test key: $key (public key bench-ec-p256.pub.pem)"
