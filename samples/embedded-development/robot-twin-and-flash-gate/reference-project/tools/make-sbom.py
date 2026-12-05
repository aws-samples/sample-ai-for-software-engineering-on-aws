#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Writes the SPDX 2.3 software bill of materials of one image from dependencies.yaml.

The image file is described by its SHA-256, and each component the dependency list gives for that image is a
package it contains, with its version, licence and source. checks/sbom.sh judges the result against the dependency
list and against what the link map says was linked. Example:
    tools/make-sbom.py --image controller --file build-cm3/rb1_fw.bin --dependencies dependencies.yaml \\
        --commit "$(git rev-parse HEAD)" --out rb1_fw.spdx.json
"""
import argparse
import datetime
import hashlib
import json
import re
import sys
import uuid

import yaml

NAMESPACE = uuid.UUID("6f1a52c4-8c0e-4f43-9b5e-2f0b7a3d1e90")  # this sample's own namespace for document IDs


def spdx_id(text):
    return re.sub(r"[^A-Za-z0-9.-]", "-", text)


def digests(path):
    with open(path, "rb") as f:
        data = f.read()
    return hashlib.sha256(data).hexdigest(), hashlib.sha1(data).hexdigest()


def document(image, path, deps, commit, created):
    components = deps["images"][image]["components"]
    digest, sha1 = digests(path)
    doc = {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"rb1-{image}-image",
        "documentNamespace": f"https://spdx.org/spdxdocs/rb1-{image}-{uuid.uuid5(NAMESPACE, digest + commit)}",
        "creationInfo": {"created": created, "creators": ["Tool: rb1 tools/make-sbom.py"],
                         "comment": f"Built from source commit {commit}"},
        "files": [{"fileName": f"./{path.split('/')[-1]}", "SPDXID": "SPDXRef-File-image",
                   "checksums": [{"algorithm": "SHA256", "checksumValue": digest},
                                 {"algorithm": "SHA1", "checksumValue": sha1}]}],
        "packages": [],
        "relationships": [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                           "relatedSpdxElement": "SPDXRef-File-image"}],
    }
    refs = set()
    for comp in components:
        pid = f"SPDXRef-Package-{spdx_id(comp['name'])}"
        doc["packages"].append({
            "name": comp["name"], "SPDXID": pid, "versionInfo": str(comp["version"]),
            "downloadLocation": "NOASSERTION", "filesAnalyzed": False,
            "licenseConcluded": comp["licence"], "licenseDeclared": comp["licence"],
            "comment": "; ".join(str(comp[k]) for k in ("source", "note") if comp.get(k)),
        })
        doc["relationships"].append({"spdxElementId": "SPDXRef-File-image", "relationshipType": "CONTAINS",
                                     "relatedSpdxElement": pid})
        refs.update(re.findall(r"LicenseRef-[A-Za-z0-9.-]+", comp["licence"]))
    texts = deps.get("licence_refs", {})
    missing = sorted(ref for ref in refs if ref not in texts)
    if missing:
        raise SystemExit(f"dependencies.yaml licence_refs has no text for {', '.join(missing)}")
    if refs:
        doc["hasExtractedLicensingInfos"] = [
            {"licenseId": ref, "name": ref, "extractedText": " ".join(texts[ref].split())} for ref in sorted(refs)]
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--dependencies", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.dependencies) as f:
        deps = yaml.safe_load(f)
    if a.image not in deps.get("images", {}) or not deps["images"][a.image].get("components"):
        ap.error(f"dependencies.yaml lists no components for the {a.image} image")
    created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(a.out, "w") as f:
        json.dump(document(a.image, a.file, deps, a.commit, created), f, indent=2)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
