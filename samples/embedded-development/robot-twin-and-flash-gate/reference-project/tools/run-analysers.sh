#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# Runs cppcheck and clang-tidy with the settings of the team rules [TR §2.4] on the controller build's
# compile_commands.json. Run from the project directory, in the build environment:
#   tools/run-analysers.sh build-cm3
# Writes build-cm3/analysis/cppcheck.txt and clang-tidy.txt, and each tool's exit status in cppcheck.rc and
# clang-tidy.rc. clang-tidy parses the Cortex-M3 sources as clang does for the arm-none-eabi target, with newlib's
# headers.
set -eu
build=${1:-build-cm3}
out="$build/analysis"
mkdir -p "$out"
cppcheck --version > "$out/versions.txt"
clang-tidy --version | grep -m1 version >> "$out/versions.txt"

cppcheck --std=c11 --enable=warning,style,performance,portability --inline-suppr \
  --project="$build/compile_commands.json" --quiet -j "$(nproc)" \
  --template='{file}:{line}:{column}: {severity}: {id}: {message}' 2> "$out/cppcheck.txt" && rc=0 || rc=$?
echo "$rc" > "$out/cppcheck.rc"

# The cross compiler's own include directories (newlib and GCC's), so clang finds the same headers.
includes=$(arm-none-eabi-gcc -xc -E -Wp,-v - < /dev/null 2>&1 | sed -n 's/^ \(\/.*\)/--extra-arg=-isystem\1/p')
files=$(python3 -c 'import json,sys; print("\n".join(sorted({e["file"] for e in json.load(open(sys.argv[1]))})))' \
  "$build/compile_commands.json")
# shellcheck disable=SC2086
clang-tidy -p "$build" --quiet --extra-arg=--target=arm-none-eabi --extra-arg=-nostdinc $includes $files \
  > "$out/clang-tidy.txt" 2> "$out/clang-tidy.err" && rc=0 || rc=$?
echo "$rc" > "$out/clang-tidy.rc"
tidy=$(grep -c ': warning: \|: error: ' "$out/clang-tidy.txt" || true)
echo "cppcheck: $(grep -c '' "$out/cppcheck.txt") lines, clang-tidy: $tidy diagnostics"
