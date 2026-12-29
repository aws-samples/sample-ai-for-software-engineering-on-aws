#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/twin.sh: the frozen push tests of REQ-RB1-007 in the twin, with the candidate's host build in the loop.

Runs in the twin's environment (twin/fidelity/Dockerfile). BLOCKED, not passed, unless knowledge/tests/push-tests.yaml
has the SHA-256 of limits.json (the frozen push tests), checks/fidelity.sh passed on the same twin version and the
frozen dataset (its result in --results), the rated push impulse is set (PUSH-RATED; the requirement is frozen after
the sweep), and the library (--run: the candidate's build directory, with candidate.json and
build-host/librb1_fil.so) has the SHA-256 its build record gives. Then every seed of every test point of
knowledge/tests/push-tests.yaml at its fraction of PUSH-RATED: PASS when all meet AC-1 to AC-5, FAIL otherwise, with
the test point, the seed and the criteria that were not met. It does not apply the verification plan's J_err rule to
PUSH-RATED (checks/README.md): the fidelity result's J_err is recorded, not judged.
"""

import json
import pathlib
import sys

import common as c
from check_fidelity import twin_environment


def body(args, r):
    tests = c.SAMPLE_DIR / "knowledge" / "tests" / "push-tests.yaml"
    r.input("push_tests", tests)
    if r.data["inputs"]["push_tests"]["sha256"] != c.limits()["twin_push_tests_sha256"]:
        r.reason("knowledge/tests/push-tests.yaml is not the frozen push tests (its SHA-256 is not limits.json's)")
        return c.BLOCKED, "not the frozen push tests"
    env = twin_environment(r)
    if env is None:
        return c.BLOCKED, "needs the twin"
    fd, fil = env
    _, push = fd._twin_modules()
    version = push.twin_version()
    r.data["details"]["twin_version"] = version
    rated = push.plant_mod.load_facts()["PUSH-RATED"].get("n_s")
    if rated is None:
        r.reason("PUSH-RATED is not set: the requirement is not frozen, so the push tests have no impulses")
        return c.BLOCKED, "requirement not frozen"
    results = pathlib.Path(args.results).resolve()
    try:
        fid = json.loads((results / "fidelity.json").read_text())
    except (OSError, ValueError):
        r.reason("no result of checks/fidelity.sh in the results directory; run it first")
        return c.BLOCKED, "twin error not measured"
    r.input("fidelity_result", results / "fidelity.json")
    if not isinstance(fid, dict) or fid.get("check") != "fidelity":
        r.reason("results/fidelity.json is not a result of checks/fidelity.sh")
        return c.BLOCKED, "twin error not measured"
    fid_version = (fid.get("details") or {}).get("twin_version")
    if fid.get("verdict") != c.PASS or fid_version != version:
        r.reason(f"checks/fidelity.sh is {fid.get('verdict')} for twin {fid_version}, not PASS for twin {version}")
        return c.BLOCKED, "twin error not within the verification plan"
    frozen = c.limits()["fidelity_dataset_manifest_sha256"]
    judged = ((fid.get("inputs") or {}).get("dataset_manifest") or {}).get("sha256")
    if fid["details"].get("dataset_manifest_sha256") != frozen or judged != frozen:
        r.reason("checks/fidelity.sh judged another dataset than the frozen one")
        return c.BLOCKED, "twin error not within the verification plan"
    if not args.run:
        r.reason("--run names no candidate build")
        return c.BLOCKED, "no candidate"
    run = pathlib.Path(args.run).resolve()
    lib, record = run / "build-host" / "librb1_fil.so", run / "candidate.json"
    if not lib.is_file() or not record.is_file():
        r.reason(f"{run} has no build-host/librb1_fil.so with its candidate.json")
        return c.BLOCKED, "no candidate"
    r.input("library", lib)
    r.input("build_record", record)
    try:
        tw = push.Twin(str(lib), str(record))
    except fil.FilRefused as e:
        r.reason(f"the twin refuses the library: {e}")
        return c.BLOCKED, "library is not its recorded build"
    failures, runs = [], 0
    for pt in tw.tests["points"]:
        for seed in tw.tests["seeds"]:
            res, _ = tw.run(pt["fraction"] * rated, pt["direction"], seed, trace=False, test_id=pt["id"])
            runs += 1
            if not res["passed"]:
                missed = [ac for ac, ok in res.get("acs", {}).items() if not ok] or [res.get("reason", "not run")]
                failures.append({"point": pt["id"], "direction": pt["direction"], "impulse_n_s": res["impulse_n_s"],
                                 "seed": seed, "missed": missed, "fell": res["fell"],
                                 "travel_m": res.get("travel_m"), "stable_s": res.get("stable_s")})
    r.data["details"].update(candidate=tw.candidate, lib_sha256=tw.fw.sha256, rated_n_s=rated, runs=runs,
                             failures=failures, fidelity={k: fid["details"].get(k) for k in (
                                 "max_peak_err_rel", "max_stable_err_s", "max_j_err_n_s")})
    for f in failures[:40]:
        r.reason(f"{f['point']} ({f['direction']}, {f['impulse_n_s']:.4f} N*s) seed {f['seed']}: "
                 f"{', '.join(f['missed'])} not met" + (" (fell)" if f["fell"] else ""))
    summary = f"{tw.candidate} in twin {version} at PUSH-RATED {rated} N*s: {runs - len(failures)} of {runs} runs " \
              f"meet AC-1 to AC-5"
    return (c.FAIL if failures else c.PASS), summary


def add_args(p):
    p.add_argument("--run", help="the candidate's build directory: candidate.json and build-host/librb1_fil.so")


if __name__ == "__main__":
    sys.exit(c.main("twin", "simulation", add_args, body))
