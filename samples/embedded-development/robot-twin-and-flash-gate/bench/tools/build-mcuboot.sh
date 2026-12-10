#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# The bootloader step of the emulated board (build plan item 4): builds the image of Dockerfile.mcuboot and runs it
# with the public half of the bench's test key, writing bootloader.bin, .elf, .map, .config and
# bootloader-record.json to <out>. The board then takes bootloader.bin by the SHA-256 in that record.
#   bench/tools/build-mcuboot.sh ~/workplace/robot-bench/keys/bench-ec-p256.pub.pem ~/workplace/robot-bench/mcuboot
set -eu
pub=${1:?usage: build-mcuboot.sh <public key PEM> <out dir>}
out=${2:?usage: build-mcuboot.sh <public key PEM> <out dir>}
here=$(cd "$(dirname "$0")" && pwd)
pub=$(cd "$(dirname "$pub")" && pwd)/$(basename "$pub")
mkdir -p "$out"
out=$(cd "$out" && pwd)
docker build -t rb1-mcuboot -f "$here/Dockerfile.mcuboot" "$here"
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$pub:/key/bench-ec-p256.pub.pem:ro" -v "$out:/out" rb1-mcuboot
