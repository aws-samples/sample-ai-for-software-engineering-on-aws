#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/size.sh: flash and RAM of the controller image within the limits of [TR §3.1].

Judges the ELF and the image that checks/build.sh produced for the same commit (their digests must still match). Reads
the ELF's loadable segments: flash is every byte stored in the image (the file size of each segment, and at least the
size of the `.bin` that is flashed), RAM every byte that lives in RAM at run time (the memory size of each writable
segment, of each copied to RAM, and of each only reserved, stack included). Both must stay within 90 % of the notes'
184 KiB and 64 KiB [RB1-NOTES p.4 §3.5].
"""

import pathlib
import re
import sys

import common as c

LOAD = re.compile(r"^\s*LOAD\s+0x[0-9a-f]+\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+"
                  r"([RWE ]+?)\s+0x", re.I)


def usage(readelf_segments):
    """(flash bytes, RAM bytes, segments parsed) from `readelf -lW` output."""
    flash = ram = n = 0
    for line in readelf_segments.splitlines():
        m = LOAD.match(line)
        if not m:
            continue
        n += 1
        vaddr, paddr, filesz, memsz = (int(x, 16) for x in m.groups()[:4])
        flash += filesz
        if "W" in m.group(5) or vaddr != paddr or filesz == 0:
            ram += memsz
    return flash, ram, n


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_project(project, args.local)
    if why:
        r.reason(why)
        return c.BLOCKED, "cannot judge the tree"
    r.data["commit"], r.data["local"] = commit, args.local
    results = pathlib.Path(args.results).resolve()
    build, why = c.build_result(results, commit)
    if why:
        r.reason(why)
        return c.BLOCKED, "no passing build of this commit"
    r.input("build_result", results / "build.json")
    elf = pathlib.Path(build["details"]["artifacts"]["controller_elf"]["path"])
    r.input("controller_elf", elf)
    rc, out = c.tool_output(["arm-none-eabi-readelf", "-lW", elf], r.log)
    flash, ram, n = usage(out) if rc == 0 else (0, 0, 0)
    if n == 0:
        r.reason("arm-none-eabi-readelf listed no loadable segment of the image")
        return c.BLOCKED, "cannot read the image"
    image = pathlib.Path(build["details"]["artifacts"]["controller_image"]["path"])
    r.input("controller_image", image)
    flash = max(flash, image.stat().st_size)
    share = lim["size_share_percent"]
    flash_max, ram_max = lim["flash_bytes"] * share // 100, lim["ram_bytes"] * share // 100
    r.data["details"].update({"flash_bytes": flash, "flash_max": flash_max, "ram_bytes": ram, "ram_max": ram_max})
    if flash > flash_max:
        r.reason(f"flash {flash} B is over {share} % of {lim['flash_bytes']} B ({flash_max} B) [TR §3.1]")
    if ram > ram_max:
        r.reason(f"RAM {ram} B, stack included, is over {share} % of {lim['ram_bytes']} B ({ram_max} B) [TR §3.1]")
    if r.data["reasons"]:
        return c.FAIL, "over the size limits"
    return c.PASS, f"flash {flash} B of {flash_max} B, RAM {ram} B of {ram_max} B"


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("size", "n/a", add_args, body))
