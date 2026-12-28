#!/bin/sh
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# Builds MCUboot for the emulated board inside the image of Dockerfile.mcuboot (build-mcuboot.sh runs it). Inputs:
# the public half of the bench's test key at /key/bench-ec-p256.pub.pem (only the public key: the bootloader embeds
# it, and the private key never enters this build). Writes to /out: bootloader.bin, .elf, .map, .config and
# .compile_commands.json (the map and the compile database say what was linked, for the SBOM),
# bootloader-record.json (the SHA-256 of each, the size against the 48 KiB bootloader partition, the crypto library
# and the versions) and build-versions.txt. Also copies MCUboot's published development key, root-ec-p256.pem, to
# /out/mcuboot-dev-keys/ for the test that the bootloader refuses images signed with it; it is a private key that
# anybody can download, so it stays outside the repository too.
set -eu
key=/key/bench-ec-p256.pub.pem
here=/opt/mcuboot-bench
out=/out
build=/tmp/mcuboot-build
[ -f "$key" ] || { echo "no public key at $key" >&2; exit 2; }
if grep -q "PRIVATE KEY" "$key"; then
    echo "$key is a private key; give the bootloader build the public key only" >&2
    exit 2
fi

west build -p always -b mps2/an385 -d "$build" /ws/bootloader/mcuboot/boot/zephyr -- \
    -DEXTRA_DTC_OVERLAY_FILE="$here/mcuboot.overlay" -DEXTRA_CONF_FILE="$here/mcuboot.conf" \
    -DCONFIG_BOOT_SIGNATURE_KEY_FILE=\""$key"\" -DUSER_CACHE_DIR=/tmp/zephyr-cache > /tmp/west-build.log 2>&1 || {
    tail -n 60 /tmp/west-build.log >&2
    exit 1
}

mkdir -p "$out/mcuboot-dev-keys"
z=$build/zephyr
cp "$z/zephyr.bin" "$out/bootloader.bin"
cp "$z/zephyr.elf" "$out/bootloader.elf"
cp "$z/zephyr.map" "$out/bootloader.map"
cp "$z/.config" "$out/bootloader.config"
cp "$build/compile_commands.json" "$out/bootloader.compile_commands.json"
cp /tmp/west-build.log "$out/west-build.log"
cp /opt/mcuboot-build-versions.txt "$out/build-versions.txt"
cp /ws/bootloader/mcuboot/root-ec-p256.pem "$out/mcuboot-dev-keys/root-ec-p256.pem"

python3 - "$out" "$key" <<'PY'
import base64, hashlib, json, os, re, subprocess, sys

out, key = sys.argv[1], sys.argv[2]
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
dotconfig = open(f"{out}/bootloader.config").read()
config = dict(re.findall(r"^(CONFIG_\w+)=(.*)$", dotconfig, re.M))
# Kconfig writes a bool that is off as "# CONFIG_X is not set": recorded as n, so the record tells off from absent.
config.update((k, "n") for k in re.findall(r"^# (CONFIG_\w+) is not set$", dotconfig, re.M))
size = subprocess.check_output(["/opt/zephyr-sdk/gnu/arm-zephyr-eabi/bin/arm-zephyr-eabi-size",
                                f"{out}/bootloader.elf"], text=True).splitlines()[1].split()
log = open(f"{out}/west-build.log").read()
regions = [ln.strip() for ln in log.splitlines() if re.match(r"\s*(FLASH|RAM|IDT_LIST):", ln)]
crypto = [k for k in ("CONFIG_BOOT_ECDSA_TINYCRYPT", "CONFIG_BOOT_ECDSA_MBEDTLS", "CONFIG_BOOT_ECDSA_PSA",
                      "CONFIG_BOOT_USE_TINYCRYPT", "CONFIG_BOOT_USE_MBEDTLS", "CONFIG_MBEDTLS") if config.get(k) == "y"]
versions = {}
for ln in open(f"{out}/build-versions.txt"):
    p = ln.split()
    if len(p) == 3 and re.fullmatch(r"[0-9a-f]{40}", p[2]):
        versions[p[0]] = p[2]
picolibc = re.search(r'__PICOLIBC_VERSION__ "([^"]+)"', open(
    "/opt/zephyr-sdk/gnu/arm-zephyr-eabi/arm-zephyr-eabi/include/picolibc.h").read()).group(1)
bin_size = os.path.getsize(f"{out}/bootloader.bin")
record = {
    "files": {n: sha(f"{out}/{n}") for n in
              ("bootloader.bin", "bootloader.elf", "bootloader.map", "bootloader.config",
               "bootloader.compile_commands.json")},
    # The key as the bootloader embeds it: the DER of the PEM's base64 body.
    "embedded_public_key_sha256": hashlib.sha256(base64.b64decode("".join(
        ln for ln in open(key).read().splitlines() if ln and not ln.startswith("-----")))).hexdigest(),
    "size": {"bootloader.bin_bytes": bin_size, "partition_bytes": 48 * 1024, "fits": bin_size <= 48 * 1024,
             "text": int(size[0]), "data": int(size[1]), "bss": int(size[2]), "link_regions": regions},
    "config": {k: config.get(k) for k in (
        "CONFIG_BOOT_SWAP_USING_SCRATCH", "CONFIG_BOOT_SIGNATURE_TYPE_ECDSA_P256", "CONFIG_BOOT_ECDSA_TINYCRYPT",
        "CONFIG_BOOT_ECDSA_MBEDTLS", "CONFIG_BOOT_MAX_IMG_SECTORS", "CONFIG_BOOT_VALIDATE_SLOT0",
        "CONFIG_BOOT_UPGRADE_ONLY", "CONFIG_BOOT_ENCRYPT_IMAGE", "CONFIG_FLASH_SIMULATOR", "CONFIG_ARM_MPU",
        "CONFIG_BOOT_SIGNATURE_KEY_FILE", "CONFIG_PICOLIBC", "CONFIG_MCUBOOT_DOWNGRADE_PREVENTION",
        "CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER", "CONFIG_MCUBOOT_DOWNGRADE_PREVENTION_SECURITY_COUNTER",
        "CONFIG_MCUBOOT_HW_DOWNGRADE_PREVENTION")},
    "crypto": crypto,
    "commits": versions,
    "toolchain": {"zephyr-sdk": open("/opt/zephyr-sdk/sdk_version").read().strip(), "picolibc": picolibc,
                  "gcc": subprocess.check_output(["/opt/zephyr-sdk/gnu/arm-zephyr-eabi/bin/arm-zephyr-eabi-gcc",
                                                  "-dumpversion"], text=True).strip()},
}
json.dump(record, open(f"{out}/bootloader-record.json", "w"), indent=2)
print(json.dumps(record["size"], indent=2))
print("crypto:", ", ".join(crypto))
PY
