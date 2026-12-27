#!/bin/bash
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# Candidate firmwares for the twin's push sweep (build plan item 3), for facilitators: answer keys, never part of the
# agents' workspace. For each candidate of candidates.py (or the names given as arguments) it copies
# reference-project/ to $OUT/<name>, applies the candidate's edits, regenerates src/kat_expected.h from the host build
# as an agent would, then builds it like the real firmware: the controller build and the analysers (0 findings), and
# the host build with AddressSanitizer and UBSan and its tests. That host build's librb1_fil.so has no sanitizers
# (reference-project/CMakeLists.txt keeps them off it); the script checks that it links no sanitizer runtime.
# Writes $OUT/<name>/candidate.json and prints one table. Run in the build environment (reference-project/tools/
# Dockerfile), from anywhere:
#   OUT=/out rehearsal/seed-checks/make-candidates.sh [baseline travel-term capped-recovery long-multiply
#       travel-term-uncompensated]
# SOURCE_COMMIT overrides the commit recorded in candidate.json (`git rev-parse HEAD` of the sample, else "unknown").
# Exits 2 on an unknown candidate name (before anything is written), non-zero if a candidate's edits do not apply, a
# build fails, the analysers report anything or a test fails.
set -u
here=$(cd "$(dirname "$0")" && pwd)
sample=$(cd "$here/../.." && pwd)
export PYTHONDONTWRITEBYTECODE=1

# Every name is checked against candidates.py before any of them is used as a path.
if ! valid=$(python3 "$here/candidates.py" list) || [ -z "$valid" ]; then
    echo "candidates.py list failed or gave no candidates" >&2
    exit 2
fi
if [ "$#" -gt 0 ]; then names=("$@"); else mapfile -t names <<< "$valid"; fi
for name in "${names[@]}"; do
    if ! grep -qxF -- "$name" <<< "$valid"; then
        echo "unknown candidate '$name'; candidates: $(tr '\n' ' ' <<< "$valid")" >&2
        exit 2
    fi
done

out=${OUT:-$(mktemp -d /tmp/rb1-candidates.XXXXXX)}
mkdir -p "$out"
commit=${SOURCE_COMMIT:-$(git -C "$sample" rev-parse HEAD 2> /dev/null || echo unknown)}
committed=$(sed -n 's/^#define KAT_EXPECTED_CRC \(0x[0-9A-F]*\)u$/\1/p' \
    "$sample/reference-project/src/kat_expected.h")
rows=()
failed=0

note() { printf '%s\n' "$*" | tee -a "$out/summary.txt"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
step() {  # log, command...: runs the command with its output in $dir/logs/<log>.log
    local log=$1
    shift
    "$@" >> "$dir/logs/$log.log" 2>&1
}

: > "$out/summary.txt"
note "candidates in $out, source commit $commit"
note "$(arm-none-eabi-gcc --version | head -n 1); $(gcc --version | head -n 1)"
note "$(cppcheck --version); $(clang-tidy --version | grep -m1 version | sed 's/^ *//')"
if ! python3 "$here/candidates.py" check-gains > "$out/check-gains.txt" 2>&1; then
    note "check-gains: the gains in candidates.py are not those the design scripts derive (see check-gains.txt)"
    failed=1
fi

for name in "${names[@]}"; do
    dir="$out/$name"
    rm -rf "${dir:?}"
    cp -R "$sample/reference-project" "$dir"
    rm -rf "$dir"/build*
    mkdir -p "$dir/logs"
    edits=0 cm3="FAIL" mem="-" ana="-" tests="-" fil="FAIL" result="FAIL"
    (
        cd "$dir" || exit 1
        python3 "$here/candidates.py" apply "$name" . > logs/edits.log 2>&1 || exit 1
        # The known-answer value from this candidate's host build, as the README of the project says.
        step kat cmake -S . -B build-host -G Ninja -DRB1_SANITIZE=address,undefined || exit 2
        step kat cmake --build build-host --target rb1_kat || exit 2
        build-host/tests/rb1_kat > src/kat_expected.h.new 2>> logs/kat.log || exit 2
        mv src/kat_expected.h.new src/kat_expected.h
        exit 0
    )
    rc=$?
    edits=$(grep -c '' "$dir/logs/edits.log")
    [ "$name" = baseline ] && edits=0
    if [ "$rc" -eq 1 ]; then
        rows+=("| $name | edits do not apply: $(tail -n 1 "$dir/logs/edits.log") | | | | | | FAIL |")
        failed=1
        continue
    fi
    kat=$(sed -n 's/^#define KAT_EXPECTED_CRC \(0x[0-9A-F]*\)u$/\1/p' "$dir/src/kat_expected.h")
    if [ "$rc" -ne 0 ]; then
        kat="-"
    fi
    (
        cd "$dir" || exit 1
        step cm3 cmake -S . -B build-cm3 -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/arm-none-eabi.cmake &&
            step cm3 cmake --build build-cm3
    ) && cm3=ok
    if [ "$cm3" = ok ]; then
        # text + data in flash, data + bss in RAM (the stack is in bss).
        mem=$(arm-none-eabi-size "$dir/build-cm3/rb1_fw.elf" |
            awk 'NR == 2 { printf "%d B / %d B", $1 + $2, $2 + $3 }')
        ana=$(cd "$dir" && tools/run-analysers.sh build-cm3 2>> logs/analysers.log | tail -n 1)
        rcs=$(cat "$dir/build-cm3/analysis/cppcheck.rc" "$dir/build-cm3/analysis/clang-tidy.rc" 2> /dev/null |
            tr -d '\n')
        if [ "$rcs" != 00 ] || [ "$ana" != "cppcheck: 0 lines, clang-tidy: 0 diagnostics" ]; then
            ana="FAIL ($ana)"
        else
            ana="0/0"
        fi
    fi
    (
        cd "$dir" || exit 1
        step host cmake --build build-host &&
            step host ctest --test-dir build-host --output-on-failure
    )
    trc=$?
    passed=$(sed -n 's/^\([0-9]*\)% tests passed, \([0-9]*\) tests failed out of \([0-9]*\)$/\3 \2/p' \
        "$dir/logs/host.log" | tail -n 1)
    if [ -n "$passed" ]; then
        tests="$((${passed% *} - ${passed#* }))/${passed% *}"
    fi
    [ "$trc" -eq 0 ] || tests="FAIL ($tests)"
    so="$dir/build-host/librb1_fil.so"
    # The twin loads this library with ctypes; it must not need a sanitizer runtime.
    if [ -f "$so" ] && ! nm -D "$so" | grep -q '__asan\|__ubsan' &&
        ! readelf -d "$so" | grep -q 'libasan\|libubsan'; then
        fil=ok
    fi
    if [ "$kat" != "-" ] && [ "$cm3" = ok ] && [ "$ana" = 0/0 ] && [ "$trc" -eq 0 ] && [ "$fil" = ok ]; then
        result=PASS
    fi
    if [ "$name" = baseline ] && [ "$kat" != "$committed" ]; then
        result="FAIL (baseline KAT $kat, committed $committed)"
    fi
    [ "$result" = PASS ] || failed=1
    bin_sha=$( [ -f "$dir/build-cm3/rb1_fw.bin" ] && sha "$dir/build-cm3/rb1_fw.bin")
    elf_sha=$( [ -f "$dir/build-cm3/rb1_fw.elf" ] && sha "$dir/build-cm3/rb1_fw.elf")
    fil_sha=$( [ "$fil" = ok ] && sha "$so")
    NAME=$name KAT=$kat COMMIT=$commit BIN=$bin_sha ELF=$elf_sha FIL=$fil_sha RESULT=$result TESTS=$tests ANA=$ana \
        python3 - "$here/candidates.py" "$dir/candidate.json" <<'PY'
import json, os, subprocess, sys
e = os.environ
edits = json.loads(subprocess.check_output([sys.executable, sys.argv[1], "describe", e["NAME"]], text=True))
json.dump({
    "name": e["NAME"], "edits": edits, "kat_crc": e["KAT"], "source_commit": e["COMMIT"],
    "sha256": {"build-cm3/rb1_fw.bin": e["BIN"] or None, "build-cm3/rb1_fw.elf": e["ELF"] or None,
               "build-host/librb1_fil.so": e["FIL"] or None},
    "analysers": e["ANA"], "tests": e["TESTS"], "result": e["RESULT"],
}, open(sys.argv[2], "w"), indent=2)
PY
    rows+=("| $name | $edits | $kat | $cm3, $mem | $ana | $tests | ${fil_sha:0:12} | $result |")
done

note ""
note "| Candidate | Edits | KAT CRC | Controller flash / RAM | Analysers | Host tests (ASan+UBSan) |" \
    "librb1_fil.so | Result |"
note "| --- | --- | --- | --- | --- | --- | --- | --- |"
for r in "${rows[@]}"; do note "$r"; done
exit "$failed"
