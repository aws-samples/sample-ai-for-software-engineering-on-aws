# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# Run environment of the RB-1 twin (build plan item 3), separate from the firmware's build environment
# (reference-project/tools/Dockerfile): Python 3.12 of Ubuntu 24.04 with MuJoCo's headless core bindings, NumPy and
# PyYAML, each pinned in requirements.txt. No compiler: the twin loads the librb1_fil.so that the build produced and
# checks it against that build's record; it never builds the firmware itself. Builds on arm64 and x86_64.
#   docker build -t rb1-twin twin/tools/
#   docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v <run dir>:/run-out -w /sample rb1-twin ...
FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /opt/rb1-twin/requirements.txt
RUN python3 -m venv /opt/rb1-twin/venv \
 && /opt/rb1-twin/venv/bin/pip install --no-cache-dir --only-binary=:all: -r /opt/rb1-twin/requirements.txt

ENV PATH=/opt/rb1-twin/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    MUJOCO_GL=disable
WORKDIR /sample
