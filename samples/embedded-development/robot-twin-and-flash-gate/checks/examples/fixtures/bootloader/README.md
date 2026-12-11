# Bootloader fixtures

Excerpts of the bootloader build of build plan item 4 (PR #75 at `378fed5`: MCUboot 2.5.0 on Zephyr v4.5.0, built by
`bench/tools/build-mcuboot.sh` on x86_64), for the bootloader half of `checks/sbom.sh`. `run_examples.py` and
`test/test_checks.py` use them; they are not a build.

| File | What it is |
| --- | --- |
| `bootloader.map` | Lines of that build's `bootloader.map` (GNU ld): the archive-member and discarded-section lines of libgcc (loaded, then discarded by `--gc-sections`, so not in the image), and from the memory map the output-section lines and at most two input-section lines of each of 13 inputs, one or more per component: MCUboot (with the generated `autogen-pubkey.c`), the four TinyCrypt objects, the ASN.1 parser, Zephyr (with the generated `isr_tables.c` and `configs.c`, and `offsets.c` named with `./`), picolibc's `memcpy` |
| `bootloader.compile_commands.json` | The entries of that build's compile database for those objects, and two of other targets with the same file names (`arch/common/init.c` and `isr_tables.c`, which an archive member must not be confused with), each `command` shortened to the compiler, `-o` and `-c` |
| `dependencies-bootloader.yaml` | The bootloader entry of `reference-project/dependencies.yaml` and its licence text, as PR #75 writes them |

The image, its record and its SBOM are made when the example runs: the image is a few stand-in bytes (the check only
compares digests), the record gives the digests of the image, map and compile database, and the SBOM is written by
the reference project's `tools/make-sbom.py`.

These are outputs of our own build (paths, section and symbol names, sizes and addresses), not third-party source
code; the dependency entry is this sample's text under MIT-0.
