# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# The emulated board (build plan item 4): Ubuntu 24.04 with its QEMU (qemu-system-arm, mps2-an385), MCUboot's signing
# tool imgtool and Python for the board scripts and the boot-path tests. No toolchain: the bootloader comes from
# Dockerfile.mcuboot and the firmware from reference-project/tools/Dockerfile, both as files.
#   docker build -t rb1-board -f bench/tools/Dockerfile bench/tools/
#   docker run --rm -it -v "$PWD":/work -v <out>:/out rb1-board
FROM ubuntu:24.04

# The QEMU of the Ubuntu 24.04 archive. Pinned so the board's emulator does not change under the tests; when Ubuntu
# replaces this build in noble-updates, apt refuses the old version and the build fails: pass the new one with
# --build-arg QEMU_DEB_VERSION=... and rerun bench/board/tests.
ARG QEMU_DEB_VERSION=1:8.2.2+ds-0ubuntu1.20
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      "qemu-system-arm=${QEMU_DEB_VERSION}" python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*

# imgtool 2.5.0, the release of MCUboot 2.5.0 that Dockerfile.mcuboot builds, and its PyPI wheel's SHA-256.
ARG IMGTOOL_VERSION=2.5.0
ARG IMGTOOL_SHA256=1039763d2d7589f2fa370854d221ed1846380c5b14c21a3e7094e8a4dded4dc1
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip download --no-cache-dir --no-deps -d /tmp/whl "imgtool==${IMGTOOL_VERSION}" \
 && echo "${IMGTOOL_SHA256}  /tmp/whl/imgtool-${IMGTOOL_VERSION}-py3-none-any.whl" | sha256sum -c - \
 && /opt/venv/bin/pip install --no-cache-dir /tmp/whl/imgtool-${IMGTOOL_VERSION}-py3-none-any.whl \
 && rm -rf /tmp/whl \
 && dpkg-query -W -f '${Package} ${Version}\n' qemu-system-arm python3 > /opt/board-versions.txt \
 && /opt/venv/bin/pip freeze >> /opt/board-versions.txt
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1

WORKDIR /work
