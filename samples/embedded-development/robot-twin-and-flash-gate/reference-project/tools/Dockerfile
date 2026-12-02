# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# Build environment of the RB-1 controller firmware (Ubuntu 24.04): the Arm GNU toolchain with newlib-nano for the
# controller build, GCC for the host build, CMake, Ninja, Unity for the unit tests, and the static analysers of the
# team rules [TR §2.4]. git is there for the checks, which judge committed trees.
#   docker build -t rb1-build tools/
#   docker run --rm -it -v "$PWD":/work rb1-build
FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      gcc-arm-none-eabi libnewlib-arm-none-eabi binutils-arm-none-eabi \
      gcc libc6-dev cmake ninja-build \
      cppcheck clang-tidy-18 clang-18 \
      python3 python3-numpy python3-scipy python3-yaml ca-certificates curl git \
 && rm -rf /var/lib/apt/lists/* \
 && ln -sf /usr/bin/clang-tidy-18 /usr/local/bin/clang-tidy

# Unity 2.6.1 (ThrowTheSwitch, MIT), checked against its SHA-256; only the test build uses it.
ARG UNITY_VERSION=2.6.1
ARG UNITY_SHA256=b41a66d45a6b99758fb3202ace6178177014d52fc524bf1f72687d93e9867292
RUN curl -fsSL -o /tmp/unity.tgz "https://github.com/ThrowTheSwitch/Unity/archive/refs/tags/v${UNITY_VERSION}.tar.gz" \
 && echo "${UNITY_SHA256}  /tmp/unity.tgz" | sha256sum -c - \
 && mkdir -p /opt/unity \
 && tar xzf /tmp/unity.tgz -C /opt/unity --strip-components=1 \
 && rm /tmp/unity.tgz

WORKDIR /work
