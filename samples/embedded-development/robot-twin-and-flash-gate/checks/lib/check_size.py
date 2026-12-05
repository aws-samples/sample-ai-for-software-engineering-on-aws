#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/size.sh: flash and RAM of the controller image within the limits of [TR §3.1].

Judges the ELF that checks/build.sh produced for the same commit (its digest must still match). Reads its loadable
segments: flash is every byte stored in the image (the file size of each segment), RAM every byte that lives in RAM
at run time (the memory size of each segment that is copied there or only reserved, stack included). Both must stay
within 90 % of the notes' 184 KiB and 64 KiB [RB1-NOTES p.4 §3.5].
"""

import pathlib
import re
import sys

import common as c

LOAD = re.compile(r"^\s*LOAD\s+0x[0-9a-f]+\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)", re.I)


def usage(readelf_segments):
    """(flash bytes, RAM bytes) from `readelf -lW` output."""
    flash = ram = 0
    for line in readelf_segments.splitlines():
        m = LOAD.match(line)
        if not m:
            continue
        vaddr, paddr, filesz, memsz = (int(x, 16) for x in m.groups())
        flash += filesz
        if vaddr != paddr or filesz == 0:
            ram += memsz
    return flash, ram


def body(args, r):
    lim = c.limits()
    project = pathlib.Path(args.project).resolve()
    commit, why = c.judged_commit(project, args.local)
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
    if rc != 0 or "LOAD" not in out:
        r.reason("arm-none-eabi-readelf could not list the image's segments")
        return c.BLOCKED, "cannot read the image"
    flash, ram = usage(out)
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
