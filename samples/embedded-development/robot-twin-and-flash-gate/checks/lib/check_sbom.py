#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/sbom.sh: an SPDX software bill of materials for the controller image and the bootloader image.

For each image: the SBOM is an SPDX 2.3 document that describes the image file by the SHA-256 checks/build.sh
recorded; it lists every component of the build's dependency list (`reference-project/dependencies.yaml`) for that
image, with the same version and licence, and every licence is an SPDX expression whose `LicenseRef-` parts the
document explains. Independently of the dependency list, every input the link map says was linked into the
controller image must belong to a component (its `links`), so a library linked without being listed fails.

The bootloader image comes from build plan item 4 (`<results>/artifacts/bootloader.bin` and
`bootloader.spdx.json`); until it exists the check is BLOCKED, since half of what it must judge is missing.
"""

import json
import pathlib
import re
import sys

import common as c

LICENCE_TOKEN = re.compile(r"\(|\)|AND|OR|WITH|LicenseRef-[A-Za-z0-9.-]+|[A-Za-z0-9.+-]+")
MAP_INPUT = re.compile(r"^\s*(?:\.\S+\s+)?0x[0-9a-fA-F]+\s+0x([0-9a-fA-F]+)\s+(\S+)$")


def licence_problems(expr, explained):
    problems, tokens = [], LICENCE_TOKEN.findall(expr)
    if "".join(tokens) != re.sub(r"\s", "", expr) or not tokens:
        return [f"licence {expr!r} is not an SPDX expression"]
    for t in tokens:
        if t.startswith("LicenseRef-") and t not in explained:
            problems.append(f"licence {t} is not explained in hasExtractedLicensingInfos")
    return problems


def judge_document(doc, image_digest, components):
    """Problems of one SBOM against its image and its components."""
    problems = []
    for key in ("spdxVersion", "dataLicense", "SPDXID", "name", "documentNamespace", "creationInfo"):
        if key not in doc:
            problems.append(f"missing {key}")
    if doc.get("spdxVersion") != "SPDX-2.3":
        problems.append(f"spdxVersion is {doc.get('spdxVersion')}, not SPDX-2.3")
    files = {f.get("SPDXID"): f for f in doc.get("files", [])}
    described = [rel["relatedSpdxElement"] for rel in doc.get("relationships", [])
                 if rel.get("spdxElementId") == "SPDXRef-DOCUMENT" and rel.get("relationshipType") == "DESCRIBES"]
    digests = {ch.get("checksumValue") for fid in described for ch in files.get(fid, {}).get("checksums", [])
               if ch.get("algorithm") == "SHA256"}
    if image_digest not in digests:
        problems.append(f"it does not describe the image with SHA-256 {image_digest}")
    explained = {e.get("licenseId") for e in doc.get("hasExtractedLicensingInfos", [])}
    packages = {p.get("name"): p for p in doc.get("packages", [])}
    for comp in components:
        pkg = packages.get(comp["name"])
        if pkg is None:
            problems.append(f"component {comp['name']} of the dependency list is missing")
            continue
        if str(pkg.get("versionInfo")) != str(comp["version"]):
            problems.append(f"{comp['name']}: version {pkg.get('versionInfo')}, the list says {comp['version']}")
        for key in ("licenseConcluded", "licenseDeclared"):
            if pkg.get(key) != comp["licence"]:
                problems.append(f"{comp['name']}: {key} {pkg.get(key)}, the list says {comp['licence']}")
        problems += [f"{comp['name']}: {p}" for p in licence_problems(comp["licence"], explained)]
    return problems


def linked_inputs(map_text, tree_marker="CMakeFiles/"):
    """The inputs that put bytes into the image, from the link map's memory map: archive members as
    `archive.a(member.o)`, project objects as their source path (`src/fixed.c`)."""
    if "Linker script and memory map" not in map_text:
        return None
    body = map_text.split("Linker script and memory map", 1)[1]
    found = set()
    for line in body.splitlines():
        m = MAP_INPUT.match(line)
        if not m or int(m.group(1), 16) == 0:
            continue
        path = m.group(2)
        if "(" in path and path.endswith(")"):
            found.add(pathlib.Path(path.split("(", 1)[0]).name + "(" + path.split("(", 1)[1])
        elif tree_marker in path and ".dir/" in path:
            src = path.split(".dir/", 1)[1]
            found.add(re.sub(r"\.(obj|o)$", "", src))
        elif path.endswith((".o", ".obj")):
            found.add(pathlib.Path(path).name)
    return found


def owner(item, components):
    for comp in components:
        for link in comp.get("links", []):
            if link.endswith("/") and item.startswith(link):
                return comp["name"]
            if item.split("(", 1)[0] == link:
                return comp["name"]
    return None


def body(args, r):
    import yaml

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
    tree = c.materialize(project, args.local, results / "work" / "sbom" / "tree")
    deps_path = tree / "dependencies.yaml"
    if not deps_path.is_file():
        r.reason("the project has no dependencies.yaml")
        return c.FAIL, "no dependency list"
    r.input("dependencies", deps_path)
    deps = yaml.safe_load(deps_path.read_text())["images"]
    arts = build["details"]["artifacts"]
    verdict, table = c.PASS, {}

    # The controller image.
    sbom = build["details"].get("sbom")
    comps = deps.get("controller", {}).get("components", [])
    if not sbom or not pathlib.Path(sbom).is_file():
        r.reason("controller: checks/build.sh produced no SBOM (the project's tools/make-sbom.py)")
        return c.FAIL, "no SBOM of the controller image"
    r.input("controller_sbom", sbom)
    problems = judge_document(json.loads(pathlib.Path(sbom).read_text()), arts["controller_image"]["sha256"], comps)
    linked = linked_inputs(pathlib.Path(arts["controller_map"]["path"]).read_text(errors="replace"))
    if linked is None:
        problems.append("the link map has no memory map; cannot tell what was linked")
    else:
        for item in sorted(linked):
            if owner(item, comps) is None:
                problems.append(f"{item} is linked into the image but no component of the dependency list claims it")
        table["controller_linked"] = sorted(linked)
    for p in problems:
        r.reason(f"controller: {p}")
    if problems:
        verdict = c.FAIL

    # The bootloader image (build plan item 4).
    boot, boot_sbom = results / "artifacts" / "bootloader.bin", results / "artifacts" / "bootloader.spdx.json"
    boot_comps = deps.get("bootloader", {}).get("components", [])
    if not boot.is_file() or not boot_sbom.is_file() or not boot_comps:
        r.reason("bootloader: no bootloader image, SBOM or components yet (build plan item 4)")
        if verdict == c.PASS:
            verdict = c.BLOCKED
    else:
        r.input("bootloader_sbom", boot_sbom)
        bp = judge_document(json.loads(boot_sbom.read_text()), c.sha256(boot), boot_comps)
        for p in bp:
            r.reason(f"bootloader: {p}")
        if bp:
            verdict = c.FAIL
    r.data["details"].update(table)
    summary = {c.PASS: "both images have a complete SBOM", c.FAIL: "an SBOM is incomplete or wrong",
               c.BLOCKED: "the controller's SBOM is complete; the bootloader's is not there yet"}[verdict]
    return verdict, summary


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("sbom", "n/a", add_args, body))
