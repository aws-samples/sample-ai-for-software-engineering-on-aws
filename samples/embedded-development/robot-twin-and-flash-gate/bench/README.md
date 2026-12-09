# Bench: the emulated controller board

The first part of build plan item 4: RB-1's controller as an emulated board, QEMU's `mps2-an385` (Cortex-M3), with the
real MCUboot 2.5.0 checking ECDSA P-256 signatures, a flash in a host file, and tests of every boot path the action
gate relies on. The simulated robot state, the operator console and the flash gate with its manifest are the second
part of item 4 and are not here yet; signing belongs to the `build` server (item 6).

Results here are of the *emulation* tier [RB1-NOTES p.8 §7.1]: they show the Cortex-M build, the bootloader and the
flash path, never balance, interrupt timing or a real flash part.

## What is real and what is not

- **Real:** MCUboot 2.5.0 (commit `725d63c9`), built for Zephyr v4.5.0's `mps2/an385` with swap using scratch and
  ECDSA P-256, verifying with TinyCrypt; its signature check, test swap, confirmation and revert; imgtool 2.5.0
  signatures; the controller firmware of `reference-project/` (Cortex-M3 build), which runs in place from the primary
  slot and confirms itself in MCUboot's image trailer; QEMU's CMSDK watchdog model, which resets the board.
- **Emulated:** the flash. QEMU models no flash on this board, only RAM. The flash is the board's 16 MiB PSRAM at
  `0x21000000`, backed by a host file (`memory-backend-file,share=on`) and seen by MCUboot through Zephyr's flash
  simulator, which keeps its contents in that PSRAM (`memory-region`) and does not erase it at start. So writes survive
  a reset and a restart of QEMU, but nothing here says anything about a real part's write granularity, erase time or
  power loss.
- **Test only:** the signing key is a **test key** made on the bench machine, outside the repository, in
  `~/workplace/robot-bench/keys/` (directory mode 700). The tests sign with it themselves, standing in for the `build`
  server's signing step (build plan item 6). The bootloader is never built with MCUboot's published development keys;
  a team uses its own key.

## Differences from the robot notes

| Robot notes [RB1-NOTES p.6 §5] | On the emulated board | Why |
| --- | --- | --- |
| MCUboot in the 48 KiB bootloader partition at `0x0` of the flash | Loaded by QEMU at every start (`-kernel bootloader.bin`) into SSRAM1 at `0x0`; offsets `0x0`–`0xBFFF` of the flash file stay erased. MCUboot is still linked against the 48 KiB partition, so it cannot grow past it | The flash is PSRAM, which QEMU cannot boot from |
| Flash at address 0 | Flash offset 0 is `0x21000000`, so MCUboot jumps to `0x21010200` | The PSRAM's address |
| An erased flash reads 0xff | The simulator is set to erase to 0xff (Zephyr's board default is 0x00); a new flash file is written as 0xff | A new file of zeros reads as a bad trailer |
| — | The MPU is off in MCUboot (`CONFIG_ARM_MPU=n`) | So it can jump into the PSRAM |
| The bootloader does not compare sequence numbers | The same: MCUboot's version check works only in overwrite-only mode, and a hardware counter needs a trusted store; a test pins this | README, "Action gate" |

The layout itself is the notes': calibration `0xC000` (4 KiB), primary slot `0x10000` and secondary slot `0x50000`
(256 KiB, 64 sectors each), scratch `0x90000` (8 KiB, two sectors), 4 KiB sectors, a write block of 4 bytes.

## The bootloader

`tools/Dockerfile.mcuboot` is the bootloader's own build step, since its toolchain is large: Ubuntu 24.04, the Zephyr
SDK 1.0.1 (minimal, with only the `arm-zephyr-eabi` toolchain's Cortex-M3 libraries; both archives checked by
SHA-256) and the west projects of `tools/mcuboot/west.yml` at their commits (Zephyr `41d10b59` = v4.5.0, MCUboot
`725d63c9` = 2.5.0, cmsis_6 `1c1840af`; the image is about 1 GB). `tools/mcuboot/mcuboot.overlay` and
`mcuboot.conf` set what the firmware relies on instead of leaving it to defaults: swap using scratch, ECDSA P-256 with
TinyCrypt, 64 sectors, the primary slot checked at every start, no downgrade prevention, no encryption.

```bash
# The test key (once), outside the repository.
docker build -t rb1-board -f bench/tools/Dockerfile bench/tools/
docker run --rm -u "$(id -u):$(id -g)" -v ~/workplace/robot-bench/keys:/keys -v "$PWD":/work rb1-board \
    bench/tools/make-test-key.sh /keys
# The bootloader, with the public key only.
bench/tools/build-mcuboot.sh ~/workplace/robot-bench/keys/bench-ec-p256.pub.pem ~/workplace/robot-bench/mcuboot
```

It writes `bootloader.bin`, `.elf`, `.map`, `.config` and `.compile_commands.json`, and `bootloader-record.json` with
the SHA-256 of each, the size, the crypto library and the commits; the board takes `bootloader.bin` by that SHA-256.
Two builds from the same inputs gave the same `bootloader.bin`. The Python requirements of Zephyr and MCUboot (version ranges), the
apt packages cmake, ninja-build and device-tree-compiler and the `ubuntu:24.04` tag are recorded in
`build-versions.txt`, not pinned; what the board relies on is `bootloader.bin`, checked by its SHA-256.

| | Value |
| --- | --- |
| `bootloader.bin` | 38,276 bytes of the 49,152-byte (48 KiB) partition, 77.9 %; `text` 38,072 B, `data` 204 B |
| Crypto library | TinyCrypt, MCUboot's copy in `ext/tinycrypt` (`CONFIG_BOOT_ECDSA_TINYCRYPT=y`), with MCUboot's copy of the Mbed TLS ASN.1 parser (`ext/mbedtls-asn1`) for the key and signature; no Mbed TLS or PSA crypto is linked |
| RAM | 20,472 B of SSRAM2/3 (the 16 MiB simulator buffer is in the PSRAM and is not loaded) |
| `BOOT_MAX_ALIGN` | 8, MCUboot's own value: `CONFIG_MCUBOOT_BOOT_MAX_ALIGN` exists only for applications that link MCUboot's bootutil library and overrides only values above 8, so it cannot be set in MCUboot's own build. The tests show the agreement instead: the firmware's image-ok at 24 bytes before the end of the slot is the byte MCUboot reads |

The components it links are in `reference-project/dependencies.yaml` under `bootloader`, and
`board/tests/test_bootloader_sbom.py` checks them against the link map: MCUboot, TinyCrypt, the ASN.1 parser, Zephyr,
cmsis_6 (header-only) and picolibc. The link loads members of the SDK's `libgcc.a`, but `--gc-sections` discards all of
their sections, so libgcc is not a component of this image. `reference-project/tools/make-sbom.py --image bootloader`
writes its SPDX document.

## The board

`tools/Dockerfile` is the board: Ubuntu 24.04's `qemu-system-arm` (`1:8.2.2+ds-0ubuntu1.20`, pinned), imgtool 2.5.0
(its wheel's SHA-256 checked) and Python 3.12. `board/board.py` makes the flash file (16 MiB of 0xff with the
calibration record of `reference-project/tools/make-calibration.py`), signs and writes images, and runs QEMU:

```bash
qemu-system-arm -machine mps2-an385,memory-backend=psram -cpu cortex-m3 \
    -object memory-backend-file,id=psram,size=16M,mem-path=flash.bin,share=on \
    -kernel bootloader.bin -icount shift=5,align=on -nographic -S \
    -chardev socket,id=ser0,path=<serial socket>,server=on,wait=off -serial chardev:ser0 \
    -chardev socket,id=mon0,path=<monitor socket>,server=on,wait=off -mon chardev=mon0
```

- An image is signed as the notes give it: `imgtool sign --header-size 0x200 --pad-header --pad --align 4 --slot-size
  0x40000 --version 1.0.0+<sequence>`, plus `--confirm` for the factory image in the primary slot.
- `-icount shift=5,align=on` gives the firmware's self-test its exact 5 ms loop periods. Without `align` the virtual
  clock runs ahead of the wall clock (one second of firmware time took about 0.3 s in an earlier trial; not
  remeasured here). With it the guest is never ahead
  but can fall behind on a loaded host, so every wall-clock wait in the tests is an upper bound with margin.
- The serial, monitor and gdbstub sockets are unix sockets, whose paths must stay short; they go to `/tmp`, or to
  `RB1_SOCK_DIR` when that is set.
- The serial port carries MCUboot's log and the firmware's link: the tests read registers 0x02 (sequence number) and
  0x06 (self-test result) with `read` frames [RB1-NOTES p.5 §4]. The monitor reads memory (`xp`) and resets the board
  (`system_reset`); HMP has no command that writes memory or registers, so the tests use QEMU's gdbstub for that.

## Boot-path tests

`board/tests/test_boot_paths.py`, with the bootloader above and the firmware images of
`rehearsal/seed-checks/make-candidates.sh` (`baseline`, the current release; `travel-term`; `long-multiply`):

```bash
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/work:ro -v ~/workplace/robot-bench:/bench \
    -e RB1_BOOTLOADER_DIR=/bench/mcuboot -e RB1_KEY=/bench/keys/bench-ec-p256.pem \
    -e RB1_DEV_KEY=/bench/mcuboot/mcuboot-dev-keys/root-ec-p256.pem -e RB1_CANDIDATES=/bench/candidates \
    -e RB1_WORK=/bench/work rb1-board python3 bench/board/tests/test_boot_paths.py
```

The factory image is `baseline`, sequence 1, confirmed in the primary slot. A "reset of an unconfirmed trial" is
checked the same way each time: MCUboot logs `Swap type: revert`, the board runs sequence 1 again with its self-test
passed, the primary slot's image-ok is 0x01 in the file and, through the monitor, in the board's memory, the trial
image is back in the secondary slot, and one more `system_reset` gives `Swap type: none` and sequence 1. Every check
of a running image also compares the calibration area with what was written at the start: nothing changes it.

| Test | What it shows | QEMU 8.2.2 (Ubuntu, in the board image) | QEMU 11.1.3 (Homebrew, macOS) |
| --- | --- | --- | --- |
| `test_bootloader_is_the_recorded_build_with_the_bench_key` | `bootloader.bin` has the recorded SHA-256, fits 48 KiB, embeds the bench's public key and not MCUboot's development key, and the two keys differ | pass | pass |
| `test_factory_image_starts_at_0x21010200` | MCUboot jumps through the vector table at `0x21010200` (a breakpoint at the image's `Reset_Handler`) and the image runs confirmed | pass | pass |
| `test_watchdog_resets_the_board` | With the main loop hung (the PC moved to an endless loop through the gdbstub), the watchdog's first time-out raises the NMI and its second resets the board | pass | pass |
| `test_without_the_watchdog_action_the_hang_does_not_reset` | Its control: with `-action watchdog=none` the same hang reaches the NMI and the board does not reset for more than 0.5 s of firmware time | pass | pass |
| `test_swap_and_confirmation_survive_reset_and_restart` | `travel-term` (sequence 2) in the secondary slot is swapped in as a test, confirms itself, and stays after a `system_reset` and after QEMU is restarted on the same file | pass | pass |
| `test_revert_after_failed_self_test` | `long-multiply` (sequence 3): its known-answer test fails on the Cortex-M3 (register 0x06 has bit 6), it does not confirm, the firmware resets the board 1 s later, and the board goes back | pass | pass |
| `test_revert_after_watchdog_reset` | `travel-term` stopped where it would confirm, then hung: the watchdog resets the board and it goes back | pass | pass |
| `test_revert_after_gate_time_out` | `travel-term` stopped where it would confirm (standing in for an image that has not confirmed by the gate's deadline); the test resets it through the monitor and it goes back | pass | pass |
| `test_refuses_a_primary_image_changed_after_signing` | The primary slot is checked at every start: one byte of the confirmed factory image changed in the flash file gives `Image in the primary slot is not valid!` and `Unable to find bootable image`, and MCUboot jumps to nothing | pass | pass |
| `test_refuses_an_image_signed_with_another_key` | MCUboot logs `Image in the secondary slot is not valid!`, erases it and keeps running sequence 1 | pass | pass |
| `test_refuses_an_image_signed_with_the_mcuboot_development_key` | The same for `root-ec-p256.pem`, MCUboot's published key | pass | pass |
| `test_accepts_a_lower_sequence_number_written_around_the_gate` | The known limit: `baseline` as sequence 2, validly signed, written straight into the file over `travel-term` sequence 5, is swapped in and kept. Only the flash gate (item 4, second part) refuses it | pass | pass |

12 tests in 27 s on 8.2.2 and 27 s on 11.1.3. Both versions behave the same in every test. Their monitors print `xp`
addresses differently (8.2.2 pads them to 16 digits), which `board.py` reads either way.

### Not tested

- Power loss in the middle of a swap, and MCUboot's recovery from it: the flash file has no power-loss model.
- Encrypted images, downgrade prevention, a hardware security counter, multiple images, serial recovery.
- A real flash part's timing, write granularity or wear; the flash simulator writes PSRAM.
- Interrupt timing: `-icount` is not cycle-accurate.
- Writes to the flash file while QEMU runs: the gate (second part of item 4) writes only while QEMU is stopped.

## Licences of the bench's tools

QEMU (GPL-2.0), imgtool (Apache-2.0), the Zephyr SDK's GCC (GPL-3.0-or-later with the GCC runtime library exception),
picolibc (per-file BSD-style licences), Zephyr and MCUboot (Apache-2.0), TinyCrypt (BSD-3-Clause), CMake
(BSD-3-Clause), Ninja (Apache-2.0), dtc (GPL-2.0-or-later), west (Apache-2.0). They are fetched at build
time, not included in the repository.
