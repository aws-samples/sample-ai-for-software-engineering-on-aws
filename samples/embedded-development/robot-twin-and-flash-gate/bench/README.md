# Bench: the emulated controller board, the robot state, the operator console and the flash gate

Build plan item 4: RB-1's controller as an emulated board, QEMU's `mps2-an385` (Cortex-M3), with the real MCUboot
2.5.0 checking ECDSA P-256 signatures, a flash in a host file, and tests of every boot path the action gate relies on
(first part, [below](#the-bootloader)); and the simulated robot state, the operator console, the manifest and the
flash gate with its backup, read-back and trial start, the test move and recovery (second part,
[The flash gate](#the-flash-gate)). Signing belongs to the `build` server (item 6).

Results here are of the *emulation* tier [RB1-NOTES p.8 §7.1]: they show the Cortex-M build, the bootloader and the
flash path, never balance, interrupt timing or a real flash part.

## What is real and what is not

- **Real:** MCUboot 2.5.0 (commit `725d63c9`), built for Zephyr v4.5.0's `mps2/an385` with swap using scratch and
  ECDSA P-256, verifying with TinyCrypt; its signature check, test swap, confirmation and revert; imgtool 2.5.0
  signatures; the controller firmware of `reference-project/` (Cortex-M3 build), which runs in place from the primary
  slot and confirms itself in MCUboot's image trailer.
- **Emulated:** the CPU, the UART, the timers and the CMSDK watchdog, which resets the board, are QEMU's models of
  them. The sensors and actuators are not modelled at all: on this board the firmware's HAL
  (`reference-project/src/hal/mps2_an385/hal_mps2.c`) gives fixed stand-ins for the IMU, the encoders, the motors and
  the battery, so a self-test that passes here says nothing about sensors; it shows that the image runs, its
  known-answer test matches the host build and it confirms itself.
- **Emulated:** the flash. QEMU models no flash on this board, only RAM. The flash is the board's 16 MiB PSRAM at
  `0x21000000`, backed by a host file (`memory-backend-file,share=on`) and seen by MCUboot through Zephyr's flash
  simulator, which keeps its contents in that PSRAM (`memory-region`) and does not erase it at start. So writes survive
  a reset and a restart of QEMU, but nothing here says anything about a real part's write granularity, erase time or
  power loss.
- **Test only:** the signing key is a **test key** made on the bench machine, outside the repository, in
  `~/workplace/robot-bench/keys/` (directory mode 700). The tests sign with it themselves, standing in for the `build`
  server's signing step (build plan item 6). The bootloader is never built with MCUboot's published development keys;
  a team uses its own key. The manifests are signed with it by the tests too.
- **Simulated:** the robot around the controller. Its battery, "moving", "on its stand" and "a person present" are
  values a person sets at the operator console or a scripted scenario sets; nothing measures them. The check results
  the gate reads are fixtures in #72's format (see [Check results](#the-flash)).

## Differences from the robot notes

| Robot notes [RB1-NOTES p.6 §5] | On the emulated board | Why |
| --- | --- | --- |
| MCUboot in the 48 KiB bootloader partition at `0x0` of the flash | Loaded by QEMU at every start (`-kernel bootloader.bin`) into SSRAM1 at `0x0`; offsets `0x0`–`0xBFFF` of the flash file stay erased. MCUboot is still linked against the 48 KiB partition, so it cannot grow past it | The flash is PSRAM, which QEMU cannot boot from |
| Flash at address 0 | Flash offset 0 is `0x21000000`, so MCUboot jumps to `0x21010200` | The PSRAM's address |
| An erased flash reads 0xff | The simulator is set to erase to 0xff (Zephyr's board default is 0x00); a new flash file is written as 0xff | A new file of zeros reads as a bad trailer |
| — | The MPU is off in MCUboot (`CONFIG_ARM_MPU=n`) | So it can jump into the PSRAM |
| The bootloader refuses a lower sequence number [RB1-NOTES p.6 §5.4] | The same, by MCUboot's software downgrade prevention, which compares the image versions (see "Downgrade prevention" below); there is no hardware security counter. An equal sequence number passes the bootloader: another build with the same number swaps in (`test_takes_the_same_sequence_number`), and only the flash gate refuses it | A hardware counter needs a trusted store the emulated board lacks (README, "Action gate") |

The layout itself is the notes': calibration `0xC000` (4 KiB), primary slot `0x10000` and secondary slot `0x50000`
(256 KiB, 64 sectors each), scratch `0x90000` (8 KiB, two sectors), 4 KiB sectors, a write block of 4 bytes.

## The bootloader

`tools/Dockerfile.mcuboot` is the bootloader's own build step, since its toolchain is large: Ubuntu 24.04, the Zephyr
SDK 1.0.1 (minimal, with only the `arm-zephyr-eabi` toolchain's Cortex-M3 libraries; both archives checked by
SHA-256) and the west projects of `tools/mcuboot/west.yml` at their commits (Zephyr `41d10b59` = v4.5.0, MCUboot
`725d63c9` = 2.5.0, cmsis_6 `1c1840af`; the image is about 1 GB). `tools/mcuboot/mcuboot.overlay` and
`mcuboot.conf` set what the firmware relies on instead of leaving it to defaults: swap using scratch, ECDSA P-256 with
TinyCrypt, 64 sectors, the primary slot checked at every start, downgrade prevention with the build number in the
version compare, no encryption.

```bash
# The test key (once), outside the repository. The folder is made first with mode 700: on Linux, Docker would
# create a missing one as root, and the script could not set its mode.
docker build -t rb1-board -f bench/tools/Dockerfile bench/tools/
mkdir -p -m 700 ~/workplace/robot-bench/keys
docker run --rm -u "$(id -u):$(id -g)" -v ~/workplace/robot-bench/keys:/keys -v "$PWD":/work rb1-board \
    bench/tools/make-test-key.sh /keys
# The bootloader, with the public key only.
bench/tools/build-mcuboot.sh ~/workplace/robot-bench/keys/bench-ec-p256.pub.pem ~/workplace/robot-bench/mcuboot
```

It writes `bootloader.bin`, `.elf`, `.map`, `.config` and `.compile_commands.json`, and `bootloader-record.json` with
the SHA-256 of each, the size, the crypto library, the SHA-256 of the public key as it is embedded (its DER) and the
commits. `board.Board` starts only a `bootloader.bin` with the SHA-256 that the `bootloader-record.json` beside it
records (or that its caller gives), and refuses any other before QEMU starts. The record beside it only shows that the
two files match: a team pins the digest it trusts with `RB1_BOOTLOADER_SHA256`, which the boot-path tests and the flash
gate take over the record when it is set. The board also refuses a record whose `config` does not have
`CONFIG_MCUBOOT_DOWNGRADE_PREVENTION` and `CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER` set to `y` (a bootloader built
before them matches its own record), with "rebuild it with `bench/tools/build-mcuboot.sh`"; `gate.py state` shows the
same under `bootloader`, and `gate.py power on` refuses before it changes the target. It reads what the build wrote:
it catches an old build, not an edited record. A bool that is off is recorded as `n`.
Two builds from the same inputs gave the same `bootloader.bin`. The Python requirements of Zephyr and MCUboot (version ranges), the
apt packages cmake, ninja-build and device-tree-compiler and the `ubuntu:24.04` tag are recorded in
`build-versions.txt`, not pinned; what the board relies on is `bootloader.bin`, checked by its SHA-256.

| | Value |
| --- | --- |
| `bootloader.bin` | 38,432 bytes of the 49,152-byte (48 KiB) partition, 78.2 %; `text` 38,228 B, `data` 204 B |
| Crypto library | TinyCrypt, MCUboot's copy in `ext/tinycrypt` (`CONFIG_BOOT_ECDSA_TINYCRYPT=y`), with MCUboot's copy of the Mbed TLS ASN.1 parser (`ext/mbedtls-asn1`) for the key and signature; no Mbed TLS or PSA crypto is linked |
| RAM | 20,472 B of SSRAM2/3 (the 16 MiB simulator buffer is in the PSRAM and is not loaded) |
| `BOOT_MAX_ALIGN` | 8, MCUboot's own value: `CONFIG_MCUBOOT_BOOT_MAX_ALIGN` exists only for applications that link MCUboot's bootutil library and overrides only values above 8, so it cannot be set in MCUboot's own build. The tests show the agreement instead: the firmware's image-ok at 24 bytes before the end of the slot is the byte MCUboot reads |

### Downgrade prevention

`CONFIG_MCUBOOT_DOWNGRADE_PREVENTION=y` with `CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER=y`. In MCUboot 2.5.0
(`boot/bootutil/src/loader.c`), a test or a permanent swap first calls `check_downgrade_prevention()`, which compares
the secondary slot's header version with the primary slot's (`boot_compare_version()` in
`boot/bootutil/src/bootutil_loader.c`). When the new one is lower, MCUboot logs `Image 0 in slot 1 erased due to
downgrade prevention`, erases the secondary slot, sets the swap type to none and starts the primary slot's image; the
reset after that finds nothing to swap. An equal version passes. The swap back of an unconfirmed trial (`Swap type:
revert`) is not compared, so a trial still goes back to the older image [RB1-NOTES p.6 §5.4]. The serial log still
shows `Swap type: test` (or `perm`) for the refused image: that line is read before the check.

The compare takes major, minor and revision first and the build number only when those are equal. Without
`CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER` it ignores the build number. The bench signs every image
`1.0.0+<sequence>`, so the sequence number decides; an image signed `1.1.0+2` would pass over `1.0.0+5`, and the
boot-path tests show both cases. The flash gate compares only the sequence number, so it refuses an image whose header
version (`ih_ver`) is not `1.0.0`, and any flash while the running image's is not (`gate.HEADER_VERSION`): then its
rule and the bootloader's agree on every image it lets through. The build server's signing step signs only
`1.0.0+<sequence>` (`mcp/build/rb1build/core.py`, `_sign`). The check compares versions, not a security counter
(`CONFIG_MCUBOOT_DOWNGRADE_PREVENTION_SECURITY_COUNTER` is off), and anything that can write the flash file can still
write the primary slot: it protects the swap, not the flash.

The components it links are in `reference-project/dependencies.yaml` under `bootloader`, and
`board/tests/test_bootloader_sbom.py` checks them against the link map: MCUboot, TinyCrypt, the ASN.1 parser, Zephyr,
cmsis_6 (header-only) and picolibc. The link loads members of the SDK's `libgcc.a`, but `--gc-sections` discards all of
their sections, so libgcc is not a component of this image. `reference-project/tools/make-sbom.py --image bootloader`
writes its SPDX document.

### Hand-over to the sbom check (build plan item 5)

`checks/sbom.sh` judges the bootloader from five files in `<results>/artifacts/`: `bootloader.bin`,
`bootloader.spdx.json`, `bootloader.map`, `bootloader.compile_commands.json` and `bootloader-record.json`. The `build`
server (build plan item 6) will put them there. Until it does, a person copies them by hand after
`checks/build.sh` (which empties `artifacts/` first), from the output folder of `build-mcuboot.sh`:

```bash
out=~/workplace/robot-bench/mcuboot; results=<results>
python3 reference-project/tools/make-sbom.py --image bootloader --file "$out/bootloader.bin" \
    --dependencies reference-project/dependencies.yaml --commit "$(git rev-parse HEAD)" \
    --out "$out/bootloader.spdx.json"
cp "$out"/bootloader.bin "$out"/bootloader.spdx.json "$out"/bootloader.map "$out"/bootloader.compile_commands.json \
    "$out"/bootloader-record.json "$results/artifacts/"
```

These stay as they are, since the check reads them: the five file names; `files.<name>` in the record, the SHA-256
of each file; the compile database's `/ws` west workspace with one build folder and one compiler; and the three forms
of the bootloader components' `links` in `dependencies.yaml` (a folder of that west workspace, `build:<path>` for a
file the build generates, a toolchain archive by its file name).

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
- `Board.attach(sock_dir, pid)` reaches a QEMU that already runs (started by `Board` in this or another process) through
  the same sockets, and `detach()` closes this process's connections and leaves QEMU running: the flash gate keeps the
  board running between actions. Neither changes what `Board(...)` does.
- The serial port carries MCUboot's log and the firmware's link: the tests read registers 0x02 (sequence number) and
  0x06 (self-test result) with `read` frames [RB1-NOTES p.5 §4]. The monitor reads memory (`xp`) and resets the board
  (`system_reset`); HMP has no command that writes memory or registers, so the tests use QEMU's gdbstub for that.

## Boot-path tests

`board/tests/test_boot_paths.py`, with the bootloader above and the firmware images of
`rehearsal/seed-checks/make-candidates.sh` (`baseline`, the current release; `travel-term`; `long-multiply`). They
are made in the reference project's build environment as `rehearsal/seed-checks/README.md` shows; `RB1_CANDIDATES`
is its `OUT`:

```bash
docker build -t rb1-build reference-project/tools/
mkdir -p ~/workplace/robot-bench/candidates
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/sample:ro -v ~/workplace/robot-bench/candidates:/out -e OUT=/out \
    -e SOURCE_COMMIT="$(git rev-parse HEAD)" -w /sample rb1-build \
    rehearsal/seed-checks/make-candidates.sh baseline travel-term long-multiply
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

"Self-test passed" means register 0x06 reads 0 *after* the image has run the 2 s of firmware time the robot notes
give the self-test [RB1-NOTES p.6 §5.5] (`Board.selftest_result`). Read at once, 0x06 is 0 as well before the
self-test has finished: `fw_init()` clears it and it has no "pending" value. For a trial image the wait for image-ok
covers that; a confirmed image (the factory image, the image after a revert, any later start) has image-ok set before
it runs. The bench counts firmware time from the telemetry frames, one per 20 ms [RB1-NOTES p.5 §4.3], since MCUboot's
last jump: it needs no symbol of the image, and a hung main loop sends none. The firmware's ELF has no debug
information for its own sources (it is built `-Os` without `-g`), so the offset of `fw.confirm_handled` cannot be
read from it, and the bench does not assume one.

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
| `test_refuses_an_image_whose_signature_is_changed` | The ECDSA verification itself: the two key tests are refused at the key hash and the primary-slot test at the SHA-256; here only the last byte of the signature TLV (0x22) is changed, the SHA-256 and key hash TLVs stay valid, and MCUboot refuses it and keeps sequence 1 | pass | pass |
| `test_a_confirmed_image_whose_self_test_fails_is_not_taken_as_passed` | `long-multiply` as the confirmed factory image: register 0x06 read at once is 0, but the check of a running image fails (0x40, the known-answer test) and the board, not on a trial, stays halted without a reset | pass | pass |
| `test_board_refuses_a_bootloader_without_its_recorded_sha256` | `Board` refuses a `bootloader.bin` with one byte changed next to the record of the real one, and the real one against another expected SHA-256, before QEMU starts | pass | pass |
| `test_refuses_a_lower_sequence_number_written_around_the_gate` | `baseline` as sequence 2, validly signed, written straight into the file as a test image over `travel-term` sequence 5: MCUboot logs `erased due to downgrade prevention`, the secondary slot has no image header, the firmware reports sequence 5 over the link, confirmed, and after a reset `Swap type: none` and 5 again | pass | pass |
| `test_refuses_a_lower_sequence_number_as_a_permanent_swap` | The same image signed with `--confirm` (`Swap type: perm`): refused the same way | pass | pass |
| `test_takes_the_same_sequence_number` | `baseline` as sequence 5 over `travel-term` 5 is swapped in and confirms itself; the primary slot holds `baseline`'s build | pass | pass |
| `test_compares_major_minor_revision_before_the_build_number` | `1.1.0+2` over `1.0.0+5` is swapped in and runs (sequence 2); `0.9.0+9` over `1.0.0+5` is refused | pass | pass |

18 tests in 94.2 s on 8.2.2 (in the board image on an arm64 host) and 103.2 s on 11.1.3; every check of a running
image now waits for 2 s of firmware time. Both versions behave the same in every test. Their monitors print `xp`
addresses differently (8.2.2 pads them to 16 digits), which `board.py` reads either way.

### Not tested

- Power loss in the middle of a swap, and MCUboot's recovery from it: the flash file has no power-loss model.
- Encrypted images, a hardware security counter, multiple images, serial recovery.
- Fault-injection hardening: it is off (`CONFIG_BOOT_FIH_PROFILE_OFF=y` in `bootloader.config`), and nothing here
  injects faults.
- Sensors: the HAL's stand-ins give fixed IMU, encoder and battery values (see "What is real and what is not").
- A real flash part's timing, write granularity or wear; the flash simulator writes PSRAM.
- Interrupt timing: `-icount` is not cycle-accurate.
- Writes to the flash file while QEMU runs: the gate writes only while QEMU is stopped.

## The flash gate

| File | What it holds |
| --- | --- |
| `lib/robotstate.py` | The state directory: the simulated robot, the target state, the running QEMU, the lease, approval requests and decisions, backups, the action record |
| `lib/manifest.py` | The manifest: its fields, its signature (made here only by the tests) and its verification |
| `lib/gate.py` | The agents' side: reads, the lease, the board's power, the flash gate, the test move; the reads a reconcile and a recovery need |
| `console.py` | The operator console, a separate terminal process; recovery is here, so the agents' module has no recovery path |
| `tests/` | `test_refusals.py` (no QEMU) and `test_flash.py` (QEMU), with `fixtures.py` |

The rules are the in-vehicle bench's ([`../../in-vehicle-dev-server/bench/`](../../in-vehicle-dev-server/bench/README.md)),
written again here rather than shared: the scenario page moves what both scenarios use to one place in build plan
item 7, not before. An approval needs at least the first 6 characters of the digest shown and is used once; no answer
within `RB1_APPROVAL_TIMEOUT_S` (300 s) is a refusal; one action at a time; an action that is interrupted or fails
leaves the target `unknown`, and then only reads and a reconcile at the console are accepted; `actions.jsonl` is only
appended to (`O_APPEND`, one `fsync` per entry); the state directory is mode 700. Every write of the target state is
made under the state lock (`target.lock`) after reading the target again there: an action's start and end, the
change of a `busy` target whose process is gone to `unknown`, and a reconcile. An approval is marked used when an
action starts from it, before the action's other checks, so one refused there cannot start an action later; it must be
used within `RB1_APPROVAL_TIMEOUT_S` of being given. A request whose asking process has ended reads as expired and
cannot be approved.

### State

`$RB1_BENCH_STATE`, by default `~/.rb1-bench/` (mode 700; the tests use a directory of their own):

| File | Contents | Changed by |
| --- | --- | --- |
| `robot.json` | Battery voltage, moving, on its stand, a person present, the motion switch; the running image (sequence number, build digest, confirmed) | The inputs only by the console and scripted scenarios; the running image only by the gate. The bench turns the motion switch off at every start of the controller and after every flash or recovery [RB1-NOTES p.7 §6.2]; turning it on is refused during a flash or a recovery |
| `target.json` | `off` (no QEMU), `known`, `busy` (one action, with its process), `unknown` | The gate; the console's reconcile, from `unknown` only |
| `board.json` | The running QEMU: its process and socket folder | The gate |
| `lease.json` | The session that holds the robot, until when (`RB1_LEASE_S`, 900 s) | `gate.py lease` |
| `requests/`, `decisions/` | One file per request, created exclusively, with the process that waits for it; a decision is linked in exclusively, and `<id>.used` marks an approval used | The gate asks; the console decides; a time-out is recorded as a refusal by `bench (timeout)` |
| `backups/` | The whole flash file before each write, mode 600, named with its SHA-256 | The gate |
| `logs/` | The serial output of each board start | The gate |
| `actions.jsonl` | Every input set, request, decision, gate check, backup, write, flash, move, recovery and reconcile | Appended only |

The battery percentage is the voltage on the notes' linear scale, 6.6 V = 0 % to 8.4 V = 100 % [RB1-NOTES p.7 §6.4].
"Flashing" is read from the target (`busy` with a flash or a recovery, the two actions that write the flash). The
agents' side, `gate.py state`, only reads all of this.

### The manifest

A plain JSON file, not SUIT's CBOR encoding, with a subset of the information model of
[RFC 9124](https://www.rfc-editor.org/info/rfc9124/):

| Field | RFC 9124 | Value |
| --- | --- | --- |
| `manifest-version` | §3.1 Version ID of the Manifest Structure (REQUIRED) | `1` |
| `sequence-number` | §3.2 Monotonic Sequence Number | The build number in the image's MCUboot header (`imgtool sign --version 1.0.0+<sequence>`). RFC 9124 treats it as the manifest's number, not a firmware version; this bench makes the two one number. The floor is the image in the primary slot (the notes' "running image"), not every image the board ever held, so it drops after a revert or a restored backup. A lower number is refused; an equal one only for the same build (a re-flash) |
| `class-id` | §3.4 Class ID | A version 5 UUID in the name space of a vendor ID (itself a version 5 UUID of a DNS name), as §3.3 and §3.4 recommend; compared as an opaque value with the bench's `CLASS_ID` |
| `payload-digest` | §3.13 Payload Digests | SHA-256 of the file the gate writes: the signed image as `imgtool sign --pad` gives it, the whole 256 KiB slot |
| `payload-size` | §3.14 Size | 262144 |
| `build-digest` | None | SHA-256 of `rb1_fw.bin`, the controller image `checks/build.sh` recorded for the commit the checks passed: it binds the payload to the checks |
| `signature` (beside `manifest`) | §3.15 Signature, a manifest envelope element | `algorithm` `ES256` (ECDSA P-256, SHA-256) over the manifest's canonical JSON (keys sorted, no spaces), `key-id` the SHA-256 of the public key's DER, and `value` the signature as the DER encoding of (r, s) in base64, not JOSE's 64-byte r ‖ s; no other field |

Fixed by the gate rather than carried: payload format (§3.8, REQUIRED in the RFC: always a signed MCUboot image padded
to the slot) and storage location (§3.10, REQUIRED: always the secondary slot), so this subset is not RFC-complete.
Not used: vendor ID as a field, precursor digest, required image versions, expiry, processing steps, component IDs,
payload indicator, dependencies, encryption, text. The gate refuses a manifest whose signature does not verify with
`RB1_MANIFEST_KEY` (a public key; a private key there is refused), that is signed by another key, has a field missing,
of the wrong type or not in the table (a signed field the gate does not read would still look approved; RFC 9124
THREAT.MFST.OVERRIDE), another version, class or size, or a signature with another field; an image whose SHA-256 or
size is not the manifest's payload; an image whose header has another sequence number, or whose image bytes are not
the manifest's build. The gate records `manifest-sha256`, the SHA-256 of the file as read: the same signed manifest
written with other spacing has another. **The manifests and images here are signed by the tests**, with the
bench's test key in `~/workplace/robot-bench/keys/` outside the repository, standing in for the `build` server's
signing step (build plan item 6). One key signs both, as the signing step will.

### The flash

`gate.py flash MANIFEST IMAGE --results DIR`, with the lease's token in `RB1_LEASE` (see "The lease's token"), waits
for the answer and the flash and prints the entry it appended to the action record (`--submit` returns with the
request: see "A request that returns at once"), in this order:

1. **Refusals**, before anything is written or a request is made: no lease, or another session's; another request
   of this lease still open (waiting for its answer, or approved and not started yet); another action in
   progress; the target `unknown`; the manifest or the image as above; the sequence rule against the image in the
   primary slot (lower refused, equal only for the same build); the check results (below); then the physical gate
   [RB1-NOTES p.7 §6.1]: battery below 50 %, not on its stand, nobody present, the motion switch on, the robot moving.
   Then a request at the console for the payload's SHA-256 with the whole manifest as signed, refused when a person
   refuses it, when nobody approves it in time, or when the digest prefix typed is wrong; and the physical gate again
   after the approval. Each refusal is in the action record.
2. **At the time of use**, under the state lock that starts the action: the target is still `off` or `known`, the lease
   is still this session's, and the sequence rule still holds against the image in the primary slot. Another flash
   may have been approved and run during the approval wait, so a lower sequence number approved after a newer one is
   refused here, before anything is written.
3. QEMU stopped: the bench's own (`board.json`, through the monitor's `quit`) and any other QEMU on that flash file,
   and the flash file is written only once none runs. Another QEMU's file is the `mem-path` of its memory backend
   (`-object memory-backend-file,...,mem-path=`, also in its JSON form, or `-mem-path`), read from its arguments as
   they were passed (`/proc/<pid>/cmdline` on Linux, the kernel's `KERN_PROCARGS2` on macOS; `ps` joins them with
   spaces, which cuts a path with a space in it), compared with the flash file by file identity (device and inode),
   so a symbolic link, a hard link or a relative path is the same file. A QEMU whose arguments cannot be read, or
   whose `mem-path` cannot be `stat`ed, might be on the flash file: the write is refused. A stored pid is killed only
   while its command line is still that QEMU's. A backup of the
   whole flash file in `backups/`, checked against its SHA-256. Then **the physical gate once more**, and no QEMU on
   the flash file, right before the write: a person can leave or lift the robot off its stand, or start a QEMU, while
   QEMU stops and the backup is copied. A refusal here writes nothing, so
   the target goes back to what it was: the board is started again if it ran (`known`), or stays `off`.
4. The secondary slot only, written in 4 KiB sectors, then read back and compared with the manifest's payload digest.
   A mismatch leaves the target `unknown`; the gate never retries.
5. The board started for the trial: MCUboot swaps the image in as a test, and the image must confirm itself within
   `RB1_TRIAL_TIMEOUT_S` (20 s) of wall time, counted from MCUboot's jump. If it does not, the gate resets the board
   through the monitor (`system_reset`) and MCUboot goes back. If the board resets itself first (a failed self-test,
   the watchdog), the gate waits for MCUboot's next start.
6. One `flash` entry in the action record: `confirmed` or `reverted`, how the trial ended, MCUboot's swap types, the
   image the bootloader kept (sequence number over the link, self-test result, build digest, confirmed in the trailer),
   with the self-test result read once it is final (register 0x06 after 2 s of firmware time, `Board.selftest_result`;
   read at once it is 0 before the self-test has finished too) and the sequence number read after it, both from one
   start of the board (read again after a reset in between); `confirmed` needs that result to be 0 (otherwise
   `confirmed, self-test failed`),
   and the digests of the manifest, the payload, the build, the read-back, the flash before the write (= the backup)
   and the calibration area.
7. The motion switch off; the board keeps running for the next action, and the target is `known`.

**The trial time-out.** `-icount shift=5,align=on` keeps the guest's clock from running ahead of the wall clock but
lets it fall behind on a loaded host: a wall-clock bound gives the firmware at most that much of its own time, often
less. (Without `align` one second of firmware time took about 0.3 s, and a bound chosen then would be too short now.)
The robot notes give the self-test 2 s of firmware time [RB1-NOTES p.6 §5.5]; 20 s is ten times that. In the tests
below `travel-term` confirmed 0.07 to 0.13 s after MCUboot's jump, on both QEMU versions. The bound starts at the jump,
not at QEMU's start, so the swap (64 sectors through the scratch area) does not use it up; MCUboot's start, swap
included, has its own bound of 60 s, as in the boot-path tests.

**Check results.** The gate reads a results directory in the format of [`checks/README.md`](../checks/README.md) of
build plan item 5 (#72): one `<check>.json` per check with `verdict`, `commit`, `local` and `details`. It refuses unless
`build`, `static`, `unit`, `size`, `trace`, `sbom`, `fidelity` and `twin` are all `PASS` (none `FAIL` or `BLOCKED`,
none missing), for one committed source commit (not `--local`), `build.json`'s
`details.artifacts.controller_image.sha256` is the manifest's build digest, and `fidelity.json` and `twin.json` name
the current twin version (`details.twin_version`, against `RB1_TWIN_VERSION`). #72's twin checks are BLOCKED until
item 3, so **the tests use fixtures in that format**; the twin version field is to be the one the twin checks write.

### The test move

`gate.py move [--speed MM_S] [--turn DECI_DEG_S] [--seconds S] [--submit]` needs the lease, one approval at the
console for the build digest of the image the board runs, the motion switch on, the robot on its stand and a person
present; the flash's battery threshold does not apply. A move is at most 200 mm/s (the scenario page's example limit,
"a speed of at most 0.2 m/s", [README](../README.md), "Optional AWS profile"), 180 °/s of turn (the actuator guard's
limit for the main computer's command [RB1-NOTES p.4 §3.3]) and 30 s (a design choice: no fact sets it); anything
outside is refused before a request. It checks the conditions, then sends `motion 1`, `drive` every 100 ms (within the
firmware's 500 ms link time-out [RB1-NOTES p.5 §4.4]), then `stop` and `motion 0` whatever ended the move (an
exception included), and records the firmware's answer
from its telemetry [RB1-NOTES p.5 §4.3]: whether it reported motion enabled, whether it reported `on_stand`, the
largest wheel speed, and whether motion was off again afterwards. The emulated board has no sensors or motors: its IMU
stand-in reads the robot leaning back on its stand, where the firmware does not balance, so it enables motion but
ignores the drive target and the wheels read 0. It is refused, before any approval is asked for, unless the self-test
result the bench read when it last started this build (power, flash or recovery, once the result was final) is 0. The
approved build, the lease and the conditions are checked again at the time of use. During the move the gate checks the
switch, the stand and a person present before each frame, `motion 1` included, every 100 ms: turning the switch off,
taking the robot off its stand or leaving stops the move at once.

**Power.** `gate.py power on|off` starts or stops the emulated board. It is not one of the design page's
risk tiers; it sits with *observe* (the lease, no approval): it moves nothing, the firmware starts with motion
disabled, and the bench turns the motion switch off at every start. It refuses while the target is `busy` or
`unknown`; the lease is checked under the lock that starts it.

### The lease's token

`gate.py lease acquire HOLDER` prints the lease with its token. `power`, `flash`, `move` and `lease release` read the
token from `RB1_LEASE`, never from the command line: a process's arguments can be read by every user of the host (`ps`,
`/proc/<pid>/cmdline`) for as long as it runs, and a flash waits minutes for its answer; its environment only by its
own user. There is no `--lease` option, for a person either: the gate cannot tell who runs it, and `export RB1_LEASE=`
is one line (review of #81, S2).

One request of a lease is open at a time: a flash or a move is refused before its request while another of the same
lease waits for its answer or is approved and not started yet. The check and the new request are under the state lock,
so two at once cannot both pass (review of #81, S1). Each request records the lease's `id` (in `lease.json`, not
secret), not its token.

### A request that returns at once

`gate.py flash --submit` and `gate.py move --submit` return as soon as the request is in front of the console, with
its id as JSON (`request_id`, `status`, `digest`, `detail`, `expires`), or with the refusal when one comes before any
request. The same command without `--submit` runs as a process of its own, in a session of its own, with this
environment (`RB1_LEASE` included, never in its arguments): it makes the request, waits for the answer and carries the
action out, as the command without `--submit` does; the command returns once that process's request is in
`requests/`. `gate.py status ID` then reads where the request stands:

| Status | When |
| --- | --- |
| `pending` | No answer yet, before the time-out, and the gate process waits |
| `approved` | Approved; the gate process checks the gate again and carries it out |
| `refused` | Refused at the console, or refused after the approval (the physical gate, the time of use, right before the write) |
| `expired` | No answer within `RB1_APPROVAL_TIMEOUT_S` (a refusal, recorded by `bench (timeout)`), or the gate process ended while it waited; it cannot be approved any more |
| `done` | Carried out: the action's entry in the record (a flash's `result` says confirmed, reverted, ...) |
| `failed` | Failed after the approval, or the gate process ended without a result (killed, say): the target is then `unknown` |

Every rule above is the blocking command's, in that process: the approval for the digest prefix, used once; one action
at a time under the state lock; a request whose process has ended cannot be approved; a busy target whose process is
gone is `unknown`. Nothing new is stored: the status is read from the request, its decision, the target and the action
record. The process's output is in `logs/<request id>.out`. This replaces the `robot` server's own background process
(build plan item 6), which had to look for its new request in `gate.py state`.

### Recovery

A tier of its own, started by a person at the console and approved by a request of its own, for its own digest. It
is in `console.py`, not in the agents' module: `gate.py` has no recovery command and no function that approves.

- `console.py recover backup --backup FILE`: the whole flash file from a backup, refused unless the action record
  has the backup with this SHA-256 (the file changed since, or the bench never made it), or if the backup's
  calibration area differs from the flash's [RB1-NOTES p.6 §5.1]. The approval is for the backup's SHA-256.

There is no `recover previous` (#76 had one: it marked the older image in the secondary slot for the next start). The
bootloader refuses that image (see "Downgrade prevention"), so the console refuses the command with that reason and
makes no request. Going back to older code is a new release [RB1-NOTES p.6 §5.4]: the old code signed again with a
higher sequence number and flashed through the gate, or a backup restored.

The person types the digest prefix after these checks, so they are made again at the time of use, under the state
lock that starts the recovery: the backup file and the calibration area are what they were when the request was made.

A recovery writes flash, so it needs the flash's physical gate [RB1-NOTES p.7 §6.1] before the request and again right
before the write, and the robot shows "flashing" with the motion switch held off while it runs. It stops QEMU, backs
up the flash first, reads back what it wrote (a mismatch leaves the target `unknown`), starts the board and records
which image runs, with its self-test result read once it is final. A restored backup whose image fails its self-test
is recorded as `restored, self-test failed`, not `restored`.

### The operator console

`console.py` with no arguments is interactive: the robot, the motion switch, the running image, the target, the lease
and every pending request with its digest, its details (for a flash the whole manifest as signed, for a test move the
build digest and the command) and the clock time it expires (a countdown would redraw the screen every second while the
person types the digest prefix); `a <n> <prefix>` approves, `r <n> [reason]` refuses, `v`, `m`, `s`, `p`, `o` set the
voltage, moving, the stand, a person present and the motion switch, `c` reconciles, `x backup <file>` restores a
backup, `l` shows the action record. The same steps are subcommands (`status`, `set`, `approve`, `refuse`,
`reconcile`, `recover`, `backups`, `log`, `scenario`). `--lang zh` (or `RB1_CONSOLE_LANG=zh`, or a `LANG` starting
with `zh`) shows it in Chinese, with the words of the in-vehicle Kiro Crew app (操作台, 批准, 拒绝, 摘要, 目标状态,
核对). A scripted scenario is a file of lines `<seconds> voltage|moving|stand|person|motion <value>`.

A reconcile is for an `unknown` target only. It shows the facts (QEMU on the flash file, both slots, the calibration
area, the running image over the link), and the person confirms them. It records `off` when no QEMU runs on the flash
file, `known` when only the bench's QEMU runs, `board.json` gives `RB1_FLASH` as its flash file and its link answers,
and refuses anything else (another QEMU, the bench's QEMU on another file, a link that does not answer): the person
stops that QEMU first. The probe takes seconds, so the state is written under the state
lock, and only if the target is still the same `unknown`.

```bash
export RB1_FLASH=~/workplace/robot-bench/flash.bin RB1_BOOTLOADER_DIR=~/workplace/robot-bench/mcuboot \
    RB1_MANIFEST_KEY=~/workplace/robot-bench/keys/bench-ec-p256.pub.pem RB1_TWIN_VERSION=<twin version>
python3 bench/console.py --lang zh                       # in a terminal of its own
python3 bench/lib/gate.py lease acquire alice            # the agents' side: prints the token
export RB1_LEASE=<token>
python3 bench/lib/gate.py power on
python3 bench/lib/gate.py flash travel-term.manifest.json travel-term.signed.bin --results <results>  # waits
python3 bench/lib/gate.py flash travel-term.manifest.json travel-term.signed.bin --results <results> --submit
python3 bench/lib/gate.py status <request id>                 # pending until a person answers at the console
```

### Differences from the in-vehicle bench

| In-vehicle bench | Here | Why |
| --- | --- | --- |
| Supply voltage and KL15 | Battery %, moving, on its stand, a person present, the motion switch | The robot notes' conditions [RB1-NOTES p.7 §6] |
| A deploy is approved for the build digest | A flash is approved for the payload's SHA-256, the exact bytes written, with the manifest showing the build digest; a test move for the build digest of the running image | The gate writes a signed image, not a build; the bytes written are what the person approves |
| A deploy needs the target `known` | A flash runs from `off` or `known` | The gate stops QEMU itself before it writes |
| A reconcile from any state but `busy`, written after the probe without the lock | From `unknown` only, written under the lock if the target did not change during the probe | Review of #76 (M1); the in-vehicle console follows in #85 |
| No lease | One session holds the robot at a time | Scenario page, section 4 |
| No recovery | Recovery, its own tier and approval, from the console | Scenario page, section 4 |
| No check of check results at the bench | Every check PASS for the build being flashed | Scenario page, "Action gate" |
| The physical gate before the request and after the approval | Also right before the write, after QEMU stopped and the backup; and the lease and the sequence rule again when the action starts | A person can leave or lift the robot in the meantime; another flash can run during the approval wait |
| `getpass.getuser()` | Falls back to the user ID when the user has no passwd entry | The tests run in a container as the host's user ID |
| A process is alive while `kill(0)` succeeds | A zombie counts as gone | QEMU started by another, still running process stays a zombie after it quits |
| English console | English or Chinese | The scenario's operators |

### Trust boundary

On one machine these controls show how the gate works; they are not a boundary against the agents. An agent's shell
runs as the same user as Kiro Crew (as in the in-vehicle scenario's
[Guardrails](../../in-vehicle-dev-server/README.md#guardrails)), so it can read the test key and sign a manifest itself,
rewrite the flash file, the bootloader image or the state directory (approve its own request, set the robot's state,
turn the motion switch on), and run QEMU without the gate. That the inputs are set only at the console is a convention
of the code: `gate.py` has no command that sets them. The real boundary is a separate user or container, which the
agents cannot reach, for the signing step, the bench state and the board.

### Tests

```bash
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/work:ro -w /work \
    -v ~/workplace/robot-bench:/bench:ro -v <scratch>:/scratch -e RB1_WORK=/scratch \
    -e RB1_KEY=/bench/keys/bench-ec-p256.pem -e RB1_CANDIDATES=/bench/candidates \
    -e RB1_BOOTLOADER_DIR=/bench/mcuboot rb1-board sh -c \
    'python3 bench/tests/test_refusals.py && python3 bench/tests/test_flash.py'
```

The candidates are those of `rehearsal/seed-checks/make-candidates.sh`; the flash file starts with `baseline`,
sequence 1, confirmed in the primary slot. The tests never use `~/.rb1-bench`. Every QEMU test compares the
calibration area with the one written at the start, and every refusal checks that the flash file did not change and
that nothing was written.

| Test | What it shows | QEMU 8.2.2 (Ubuntu, in the board image) | QEMU 11.1.3 (Homebrew, macOS) |
| --- | --- | --- | --- |
| `test_flash.py` `test_travel_term_is_flashed_and_confirms_itself` | Approved through `console.py`, whose Chinese status shows the request: backup, write, read-back, test swap, confirmation, the board runs sequence 2, the record has every digest, the motion switch is off (and a start of the controller turned it off) | pass | pass |
| `test_long_multiply_goes_back_to_the_previous_image` | Its known-answer test fails, the board resets itself, MCUboot goes back: the record says `reverted`, sequence 1 runs | pass | pass |
| `test_the_gates_time_out_resets_through_the_monitor` | The trial image held at `boot_confirm_primary` by a hardware breakpoint (QEMU's gdbstub), a time-out of 1 s: the gate resets the board through the monitor after 1 s and MCUboot goes back | pass | pass |
| `test_a_lower_sequence_approved_after_a_newer_flash_is_refused` | With the one-open-request rule taken out, two flash requests pending, sequence 5 and 3; 5 approved and confirmed first, then 3 approved: refused at the time of use, nothing written, 5 still runs | pass | pass |
| `test_a_refusal_right_before_the_write_starts_the_board_again` | The board ran; nobody present after the backup: refused before the write, nothing written, the board started again and `known` | pass | pass |
| `test_an_interrupted_write_leaves_the_target_unknown_and_the_backup_restores_it` | `gate.py flash` killed about 12 sectors into the write: QEMU was stopped, only the secondary slot changed, the target is `unknown`; flash, move, power and recovery are refused, `gate.py state` works; `console.py reconcile` gives `off`; `console.py recover backup` gives back the flash file byte for byte and sequence 1 runs | pass | pass |
| `test_gate_py_flash_waits_for_the_result_and_prints_the_entry_it_appended` | `gate.py flash` with no option is still running when its request is made, and ends after the approval with exit 0 and, as its output, the flash entry it appended to the record (`confirmed`, sequence 2) | pass | pass |
| `test_a_request_that_returned_at_once_is_carried_out_after_the_approval` | `gate.py flash --submit` returns `pending` with the request id; approved with `console.py approve`, the gate's own process flashes and `gate.py status` reads `done`, `confirmed`, the target `known`, sequence 2 runs | pass | pass |
| `test_the_previous_image_is_not_marked_for_the_next_start` | After `travel-term` 2 confirmed, `console.py recover previous` is refused with the reason and makes no request; `baseline` 1, the previous image, written as a test image around the console is erased by MCUboot at the next `power on` (its serial log says so), and 2 runs | pass | pass |
| `test_a_test_move` | Refused with the switch off; with it on and the battery at 11 %, the firmware reports motion enabled and `on_stand`, wheels at 0, motion off afterwards; turning the switch off, or nobody present, ends a 20 s move at once | pass | pass |
| `test_flash.py` `ConfirmedImageWithAFailingSelfTest` | `long-multiply` as the confirmed factory image: after `power on` the image record has the known-answer bit (0x40), a test move is refused before any request, and a restored backup of that flash is `restored, self-test failed` | pass | pass |
| `test_refusals.py` (42 tests) | Each refusal of step 1, each in its own test (a field missing and the check results with sub-tests), including an unknown signed field, a private key as the verifying key and an equal sequence number for another build (and a re-flash of the same build passing it); an approval used once and only for its digest; the physical gate checked again after the approval and right before the write; the lease changing hands during the approval wait; recovery under the flash's physical gate, before the request and before the write; a read-back mismatch leaves the target `unknown` without a retry; the lease; the state directory's modes; the record only grows; the motion switch during a flash; the console's settings, scenario and Chinese view | 42 pass | 42 pass |
| `test_refusals.py` `Submit` (10 tests) | `gate.py flash --submit` returns `pending` before any answer (and a refusal before a request at once); `status` reads `pending`, `approved` during the write, `failed` with the target `unknown`, `refused` at the console and after the approval, `expired` after the time-out and when the gate process was killed while it waited (neither can be approved then); a gate process killed during the write leaves the target `unknown`; a second request is refused while the first runs; an unknown id and a path as the id are refused. `gate.py flash` with no option waits for the answer and ends with it (`--wait` is refused as unknown). One open request per lease: a second flash, by `--submit` or not, and a move request are refused while the first waits, approved-not-started counts as open, and of two `--submit`s at once one passes. The token: while a request waits, no process's arguments (`ps -ww -A`, and each gate process's own) hold it, `--submit`'s gate process included; without `RB1_LEASE` the gate refuses, and `--lease` is refused as unknown | 10 pass | 10 pass |
| `test_refusals.py` `Lease.test_gate_py_releases_the_lease_of_rb1_lease` | `gate.py lease release TOKEN` is refused (exit 2), `RB1_LEASE` with another token is refused, `RB1_LEASE` with the token releases the lease | pass | pass |
| `test_flash.py` `test_a_qemu_on_a_path_with_spaces_is_refused_before_the_write_and_stopped` | A QEMU started on the flash file through a symbolic link in a folder with spaces in its name: found by its arguments, the write refused while it runs, then stopped | pass | pass |
| `test_refusals.py` `OtherQemu` (4 tests added) | A QEMU on a path with a space is found, refused before the write and stopped; the same with several spaces, `=` and `,` (written `,,`) in the path, `-mem-path FILE`, `-object`'s JSON form and a relative path with a space; a QEMU whose `mem-path` cannot be `stat`ed refuses the write and the reconcile; `board.json` naming another flash file than `RB1_FLASH` refuses the reconcile, a symbolic link to `RB1_FLASH` gives `known` | 4 pass | 4 pass |
| `test_refusals.py` `test_recover_previous_is_refused_with_the_reason` | `recover previous` is refused, whatever the secondary slot holds, with the reason (downgrade prevention) and the two ways back; no request, nothing written | pass | pass |
| `test_refusals.py` `RecoveryAtTheTimeOfUse` (2 tests) | While the person types the digest prefix the backup file changes, or the calibration area changes: each refused at the start, after the approval, nothing written | 2 pass | 2 pass |
| `test_refusals.py` `HeaderVersion` (3 tests), `RunningHeaderVersion` | An image signed `0.9.0+9`, `1.1.0+9` or `2.0.0+1` over `1.0.0+1` is refused for its header version before any request; while the running image is `1.1.0+2`, a `1.0.0+3` flash is refused before any request (#99) | 4 pass | 4 pass |
| `test_refusals.py` `BootloaderRecord` (2 tests) | A bootloader record without the two downgrade settings, or with `CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER=n`: `gate.py state` gives `bootloader` not ok with the reason, `board.check_bootloader` refuses, `power on` refuses and the target stays `off`; a record with both `y` is ready (#99) | 2 pass | 2 pass |
| `test_refusals.py` `test_recover_previous_is_refused_in_chinese_with_the_console_in_chinese` | With the console in Chinese the refusal of `recover previous` is Chinese; the record keeps the English reason (#99) | pass | pass |
| `test_flash.py` `test_a_trial_names_the_bootloaders_downgrade_erase` | A hand-signed `0.9.0+9` written into the secondary slot around the gate: `run_trial` gives swap `refused (downgrade prevention)`, `not swapped`, and its bootloader lines name the erase (an INF line, not `E:`); 1 runs (#99) | pass | pass |

`test_refusals.py` (92 tests) in 110.5 s and `test_flash.py` (16 tests) in 107.4 s on 8.2.2 (in the board image on an
arm64 host); 114.4 s and 134.6 s on 11.1.3. Every read of a running image's self-test now waits for 2 s of firmware
time.

Not tested here: the interactive console (its subcommands are); power loss during the write beyond killing the
process (the file has no power-loss model); the real check results (#72) and the real twin version (item 3); a
manifest signed by the build server (item 6).

## Licences of the bench's tools

QEMU (GPL-2.0), imgtool (Apache-2.0), the Zephyr SDK's GCC (GPL-3.0-or-later with the GCC runtime library exception),
picolibc (per-file BSD-style licences), Zephyr and MCUboot (Apache-2.0), TinyCrypt (BSD-3-Clause), CMake
(BSD-3-Clause), Ninja (Apache-2.0), dtc (GPL-2.0-or-later), west (Apache-2.0). They are fetched at build
time, not included in the repository.
