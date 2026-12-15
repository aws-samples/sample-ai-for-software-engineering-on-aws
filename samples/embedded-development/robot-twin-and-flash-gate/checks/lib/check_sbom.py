#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/sbom.sh: an SPDX software bill of materials for the controller image and the bootloader image.

For each image: the SBOM is an SPDX 2.3 document with its required fields, which describes the image file by the
SHA-256 (and SHA-1) checks/build.sh recorded; it lists every component of the build's dependency list
(`reference-project/dependencies.yaml`) for that image, with the same version and licence, and every licence is an
SPDX expression whose `LicenseRef-` parts the document explains with the list's own text. Independently of the list,
every input an image's link map shows in it must belong to a component, so a library linked without being listed
fails. For the controller: a project object through the source compile_commands.json gives for it, a toolchain
archive member by the archive's name and the toolchain's own folder.

The bootloader image comes from build plan item 4 (`<results>/artifacts/bootloader.bin`, `bootloader.spdx.json`,
and its build's `bootloader.map`, `bootloader.compile_commands.json` and `bootloader-record.json`); until they are
there the check is BLOCKED, since half of what it must judge is missing. The bootloader is judged by the same rule as
the controller, against its own link map: the record must give the digests of the image, map and compile database
that are there, and every input of the map must belong to exactly one bootloader component. Its `links` are in the
notation of its build (bench/tools/Dockerfile.mcuboot): a folder of the west workspace (WEST_WORKSPACE), a file or
folder the build generates (`build:<path>`, under the compile database's build folder), or a toolchain archive by
its file name (an archive under the folder of the compiler that compiled every source). An input whose source the
compile database does not give exactly once, or that lies outside those roots, is a FAIL, not a guess.
"""

import hashlib
import json
import pathlib
import posixpath
import re
import sys

import common as c

LICENCE_TOKEN = re.compile(r"\(|\)|\bAND\b|\bOR\b|\bWITH\b|LicenseRef-[A-Za-z0-9.-]+|[A-Za-z0-9][A-Za-z0-9.+-]*")
SPDX_ID = re.compile(r"^SPDXRef-[A-Za-z0-9.-]+$")
# The bootloader's evidence in <results>/artifacts/, as build plan item 4's bench/tools/build-mcuboot.sh names it.
BOOT = {"image": "bootloader.bin", "sbom": "bootloader.spdx.json", "map": "bootloader.map",
        "compile_commands": "bootloader.compile_commands.json", "record": "bootloader-record.json"}
# The root of the bootloader components' folder `links`: the west workspace of bench/tools/Dockerfile.mcuboot.
WEST_WORKSPACE = "/ws"
ARCHIVE_NAME = re.compile(r"^lib[A-Za-z0-9_.+-]+\.a$")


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


def boot_link_problems(components):
    """Problems of the bootloader components' `links` notation: each is a west-workspace folder (`<path>/`), a
    generated file or folder (`build:<path>`) or a toolchain archive's file name (`lib<name>.a`)."""
    problems = []
    for comp in components:
        for link in comp.get("links", []):
            path = str(link)[len("build:"):] if str(link).startswith("build:") else str(link)
            parts = path.rstrip("/").split("/")
            if (not path or path.startswith("/") or "\\" in path or any(p in ("", ".", "..") for p in parts)
                    or not (str(link).startswith("build:") or path.endswith("/") or ARCHIVE_NAME.match(path))):
                problems.append(f"{comp['name']}: links entry {link!r} is none of <west workspace folder>/, "
                                f"build:<generated path> or lib<name>.a; cannot tell what it claims")
    return problems


def boot_roots(entries):
    """({"build", "workspace", "toolchain"} folders, None) of the bootloader's compile database, or (None, why not):
    one build folder, one compiler <toolchain>/bin/<gcc>, and no folder inside another."""
    dirs = {e.get("directory") for e in entries}
    if len(dirs) != 1 or not str(next(iter(dirs))).startswith("/"):
        return None, f"the compile database has {len(dirs)} build folders ({', '.join(sorted(map(str, dirs)))})"
    build = posixpath.normpath(next(iter(dirs)))
    compilers = set()
    for e in entries:
        words = e.get("arguments") or str(e.get("command", "")).split()
        compilers.add(words[0] if words else "")
    if len(compilers) != 1 or posixpath.basename(posixpath.dirname(next(iter(compilers)))) != "bin":
        return None, f"the compile database names {len(compilers)} compilers, not one <toolchain>/bin/<gcc>"
    toolchain = posixpath.dirname(posixpath.dirname(posixpath.normpath(next(iter(compilers)))))
    roots = {"build": build, "workspace": WEST_WORKSPACE, "toolchain": toolchain}
    for a in roots:
        for b in roots:
            if a != b and (roots[a] + "/").startswith(roots[b] + "/"):
                return None, f"the {a} folder {roots[a]} is inside the {b} folder {roots[b]}; cannot tell them apart"
    return roots, None


def boot_where(item, entries, roots):
    """What a bootloader map input is in the `links` notation (a west-workspace path, `build:<path>` or a toolchain
    archive's name), or (None, why not)."""
    build, toolchain = roots["build"], roots["toolchain"]

    def under(path, root):
        return path.startswith(root + "/")

    def source(found):
        files = sorted({posixpath.normpath(posixpath.join(build, e["file"])) for e in found})
        if len(files) != 1:
            return None, (f"the compile database gives {len(files)} sources for it"
                          + (f" ({', '.join(files)})" if files else ""))
        f = files[0]
        if under(f, build):
            return "build:" + f[len(build) + 1:], None
        if under(f, WEST_WORKSPACE):
            return f[len(WEST_WORKSPACE) + 1:], None
        return None, f"its source {f} is in neither the west workspace {WEST_WORKSPACE}/ nor the build folder {build}/"

    outputs = [(posixpath.normpath(posixpath.join(build, e.get("output", ""))), e) for e in entries if e.get("output")]
    if item.endswith(")") and "(" in item:
        archive, member = item[:-1].split("(", 1)
        archive = posixpath.normpath(posixpath.join(build, archive))
        name = posixpath.basename(archive)
        if under(archive, toolchain):
            return name, None
        if not under(archive, build) or not ARCHIVE_NAME.match(name):
            return None, f"the archive {archive} is neither the toolchain's ({toolchain}/) nor the build's ({build}/)"
        target = name[3:-2] + ".dir"
        found = []
        for out, e in outputs:
            parts = out[len(build) + 1:].split("/") if under(out, build) else []
            at = parts.index("CMakeFiles") if "CMakeFiles" in parts else -1
            if at >= 0 and parts[at + 1:at + 2] == [target] and parts[-1] == member:
                found.append(e)
        return source(found)
    path = posixpath.normpath(posixpath.join(build, item))
    return source([e for out, e in outputs if out == path])


def boot_owners(inputs, components, entries):
    """(input -> component, problems): every bootloader map input must belong to exactly one component."""
    roots, why = boot_roots(entries)
    if why:
        return {}, [f"{why}; cannot tell what was linked"]
    claimed, problems, claimers, untraced = {}, [], set(), False
    for item in sorted(inputs):
        path, why = boot_where(item, entries, roots)
        if path is None:
            problems.append(f"{item}: {why}; cannot tell what was linked")
            untraced = True
            continue
        got = [comp["name"] for comp in components
               if any(path == str(link) or str(link).endswith("/") and path.startswith(str(link))
                      for link in comp.get("links", []))]
        claimers.update(got)
        if not got:
            problems.append(f"{item} ({path}) is in the image but no component of the dependency list claims it")
        elif len(got) > 1:
            problems.append(f"{item} ({path}) is claimed by {' and '.join(got)}; it must belong to one component")
        else:
            claimed[item] = got[0]
    if not untraced:  # with an input not traced, a component could claim it unseen
        problems += [f"component {comp['name']} has links but claims no input of the link map; a stale entry?"
                     for comp in components if comp.get("links") and comp["name"] not in claimers]
    return claimed, problems


def judge_bootloader(arts, components, refs, r):
    """(verdict, problems) of the bootloader's half: BLOCKED while its build's evidence is not all there."""
    files = {k: arts / v for k, v in BOOT.items()}
    if not files["image"].is_file() or not files["sbom"].is_file() or not components:
        return c.BLOCKED, ["no bootloader image, SBOM or components yet (build plan item 4)"]
    r.input("bootloader_sbom", files["sbom"])
    problems = judge_document(json.loads(files["sbom"].read_text()), files["image"], components, refs)
    problems += boot_link_problems(components)
    missing = [BOOT[k] for k in ("map", "compile_commands", "record") if not files[k].is_file()]
    if missing:
        why = (f"no {', '.join(missing)} next to the image; cannot tell what was linked (build plan item 4 puts its "
               f"build's link map, compile database and record in <results>/artifacts/)")
        return (c.FAIL, problems + [why]) if problems else (c.BLOCKED, [why])
    for k in ("map", "compile_commands", "record"):
        r.input(f"bootloader_{k}", files[k])
    try:
        recorded = json.loads(files["record"].read_text()).get("files", {})
        entries = json.loads(files["compile_commands"].read_text())
    except (ValueError, AttributeError) as e:
        return c.FAIL, problems + [f"{BOOT['record']} or {BOOT['compile_commands']} is not readable JSON ({e})"]
    for k in ("image", "map", "compile_commands"):
        if recorded.get(BOOT[k]) != c.sha256(files[k]):
            problems.append(f"{BOOT[k]} is not the file {BOOT['record']} recorded for this build")
    inputs = c.map_inputs(files["map"].read_text(errors="replace"))
    if not inputs or not isinstance(entries, list) or not entries:
        problems.append("the link map has no memory map or the compile database is empty; cannot tell what was linked")
    else:
        claimed, bp = boot_owners(inputs, components, entries)
        problems += bp
        r.data["details"]["bootloader_linked"] = claimed
    return (c.FAIL if problems else c.PASS), problems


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

    # The bootloader image (build plan item 4), against its own build's link map.
    boot_verdict, bp = judge_bootloader(results / "artifacts", images.get("bootloader", {}).get("components", []),
                                        refs, r)
    for p in bp:
        r.reason(f"bootloader: {p}")
    if boot_verdict == c.FAIL or (boot_verdict == c.BLOCKED and verdict == c.PASS):
        verdict = boot_verdict
    summary = {c.PASS: "both images have a complete SBOM", c.FAIL: "an SBOM is incomplete or wrong",
               c.BLOCKED: "the controller's SBOM is complete; the bootloader's or its link evidence is not there "
                          "yet"}[verdict]
    return verdict, summary


def add_args(p):
    p.add_argument("--project", default=".", help="the reference project (a git work tree)")
    p.add_argument("--local", action="store_true", help="judge a dirty tree; the release gate rejects the result")


if __name__ == "__main__":
    sys.exit(c.main("sbom", "n/a", add_args, body))
