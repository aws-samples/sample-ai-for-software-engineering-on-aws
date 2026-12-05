#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/sbom.sh: an SPDX software bill of materials for the controller image and the bootloader image.

For each image: the SBOM is an SPDX 2.3 document with its required fields, which describes the image file by the
SHA-256 (and SHA-1) checks/build.sh recorded; it lists every component of the build's dependency list
(`reference-project/dependencies.yaml`) for that image, with the same version and licence, and every licence is an
SPDX expression whose `LicenseRef-` parts the document explains with the list's own text. Independently of the list,
every input the controller's link map shows in the image must belong to a component: a project object through the
source compile_commands.json gives for it, a toolchain archive member by the archive's name and the toolchain's own
folder, so a library linked without being listed fails.

The bootloader image comes from build plan item 4 (`<results>/artifacts/bootloader.bin` and
`bootloader.spdx.json`); until it exists the check is BLOCKED, since half of what it must judge is missing. Until
item 4 ties those files to a recorded build, only the controller's half is checked against its link map.
"""

import hashlib
import json
import pathlib
import re
import sys

import common as c

LICENCE_TOKEN = re.compile(r"\(|\)|\bAND\b|\bOR\b|\bWITH\b|LicenseRef-[A-Za-z0-9.-]+|[A-Za-z0-9][A-Za-z0-9.+-]*")
SPDX_ID = re.compile(r"^SPDXRef-[A-Za-z0-9.-]+$")


def licence_problems(expr, explained):
    tokens = LICENCE_TOKEN.findall(expr)
    if not tokens or "".join(tokens) != re.sub(r"\s", "", expr):
        return [f"licence {expr!r} is not an SPDX expression"]
    operands = [t for t in tokens if t not in ("(", ")", "AND", "OR", "WITH")]
    if not operands or tokens[0] in ("AND", "OR", "WITH") or tokens[-1] in ("AND", "OR", "WITH"):
        return [f"licence {expr!r} is not an SPDX expression"]
    return [f"licence {t} is not explained in hasExtractedLicensingInfos" for t in operands
            if t.startswith("LicenseRef-") and t not in explained]


def judge_document(doc, image_path, components, licence_refs):
    """Problems of one SBOM against its image file and its components."""
    problems = []
    for key in ("spdxVersion", "dataLicense", "SPDXID", "name", "documentNamespace", "creationInfo"):
        if key not in doc:
            problems.append(f"missing {key}")
    if doc.get("spdxVersion") != "SPDX-2.3":
        problems.append(f"spdxVersion is {doc.get('spdxVersion')}, not SPDX-2.3")
    info = doc.get("creationInfo") or {}
    if not info.get("created") or not info.get("creators"):
        problems.append("creationInfo has no created or creators")
    elements = [doc] + doc.get("files", []) + doc.get("packages", [])
    for e in elements:
        if not SPDX_ID.match(str(e.get("SPDXID", ""))):
            problems.append(f"SPDXID {e.get('SPDXID')!r} is not of the form SPDXRef-<id>")
    for p in doc.get("packages", []):
        if not p.get("downloadLocation"):
            problems.append(f"package {p.get('name')} has no downloadLocation")
    files = {f.get("SPDXID"): f for f in doc.get("files", [])}
    for f in files.values():
        if not f.get("fileName"):
            problems.append(f"file {f.get('SPDXID')} has no fileName")
    data = pathlib.Path(image_path).read_bytes()
    want = {"SHA256": hashlib.sha256(data).hexdigest(), "SHA1": hashlib.sha1(data).hexdigest()}
    described = [rel.get("relatedSpdxElement") for rel in doc.get("relationships", [])
                 if rel.get("spdxElementId") == "SPDXRef-DOCUMENT" and rel.get("relationshipType") == "DESCRIBES"]
    sums = {(ch.get("algorithm"), ch.get("checksumValue")) for fid in described
            for ch in files.get(fid, {}).get("checksums", [])}
    for alg, value in want.items():
        if (alg, value) not in sums:
            problems.append(f"it does not describe the image by its {alg} {value}")
    explained = {}
    for e in doc.get("hasExtractedLicensingInfos", []):
        explained[e.get("licenseId")] = e.get("extractedText")
    for ref, text in explained.items():
        if ref in licence_refs and " ".join(str(text).split()) != " ".join(licence_refs[ref].split()):
            problems.append(f"{ref}: its text is not the one of dependencies.yaml licence_refs")
        if ref not in licence_refs:
            problems.append(f"{ref}: dependencies.yaml licence_refs has no text for it")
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


def owners(inputs, components, entries, build_dir, tree, toolchain_dirs):
    """(input -> component, inputs no component claims). A project object belongs to the component whose `links`
    folder holds its source; a toolchain archive member to the component that names the archive."""
    by_output = {}
    for e in entries:
        if e.get("output"):
            src = (pathlib.Path(e.get("directory", build_dir)) / e["file"]).resolve()
            by_output[str((pathlib.Path(e.get("directory", build_dir)) / e["output"]).resolve())] = src
    claimed, unclaimed = {}, []
    for item in sorted(inputs):
        owner = None
        if item.endswith(")") and "(" in item:
            archive = (pathlib.Path(build_dir) / item.split("(", 1)[0]).resolve()
            if str(archive.parent) in toolchain_dirs:
                owner = next((comp["name"] for comp in components if archive.name in comp.get("links", [])), None)
        else:
            src = by_output.get(str((pathlib.Path(build_dir) / item).resolve()))
            if src is not None and src.is_relative_to(tree):
                rel = str(src.relative_to(tree))
                owner = next((comp["name"] for comp in components for link in comp.get("links", [])
                              if link.endswith("/") and rel.startswith(link)), None)
        if owner is None:
            unclaimed.append(item)
        else:
            claimed[item] = owner
    return claimed, unclaimed


def body(args, r):
    import yaml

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
    details = build["details"]
    tree = pathlib.Path(results / "work" / "build" / "tree")
    deps_path = tree / "dependencies.yaml"
    if not deps_path.is_file():
        r.reason("the project has no dependencies.yaml")
        return c.FAIL, "no dependency list"
    r.input("dependencies", deps_path)
    deps = yaml.safe_load(deps_path.read_text())
    images, refs = deps.get("images", {}), deps.get("licence_refs", {})
    arts = details["artifacts"]
    verdict = c.PASS

    # The controller image.
    sbom = details.get("sbom")
    comps = images.get("controller", {}).get("components", [])
    if not sbom or not pathlib.Path(sbom).is_file():
        r.reason("controller: checks/build.sh produced no SBOM (the project's tools/make-sbom.py)")
        return c.FAIL, "no SBOM of the controller image"
    r.input("controller_sbom", sbom)
    problems = judge_document(json.loads(pathlib.Path(sbom).read_text()), arts["controller_image"]["path"], comps,
                              refs)
    inputs = c.map_inputs(pathlib.Path(arts["controller_map"]["path"]).read_text(errors="replace"))
    db = pathlib.Path(details.get("controller_compile_commands", ""))
    if not inputs or not db.is_file():
        problems.append("the link map or compile_commands.json of the build is missing; cannot tell what was linked")
    else:
        claimed, unclaimed = owners(inputs, comps, json.loads(db.read_text()), db.parent, tree,
                                    set(details.get("toolchain_archive_dirs", [])))
        problems += [f"{x} is in the image but no component of the dependency list claims it" for x in unclaimed]
        r.data["details"]["controller_linked"] = claimed
    for p in problems:
        r.reason(f"controller: {p}")
    if problems:
        verdict = c.FAIL

    # The bootloader image (build plan item 4).
    boot, boot_sbom = results / "artifacts" / "bootloader.bin", results / "artifacts" / "bootloader.spdx.json"
    boot_comps = images.get("bootloader", {}).get("components", [])
    if not boot.is_file() or not boot_sbom.is_file() or not boot_comps:
        r.reason("bootloader: no bootloader image, SBOM or components yet (build plan item 4)")
        if verdict == c.PASS:
            verdict = c.BLOCKED
    else:
        r.input("bootloader_sbom", boot_sbom)
        bp = judge_document(json.loads(boot_sbom.read_text()), boot, boot_comps, refs)
        for p in bp:
            r.reason(f"bootloader: {p}")
        if bp:
            verdict = c.FAIL
    summary = {c.PASS: "both images have a complete SBOM", c.FAIL: "an SBOM is incomplete or wrong",
               c.BLOCKED: "the controller's SBOM is complete; the bootloader's is not there yet"}[verdict]
    return verdict, summary


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("sbom", "n/a", add_args, body))
