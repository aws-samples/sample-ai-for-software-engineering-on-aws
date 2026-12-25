#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""checks/fidelity.sh: the twin's error on the recorded pushes, within the verification plan [VP §5].

Runs in the twin's environment (twin/fidelity/Dockerfile). Reads the frozen recorded pushes (twin/data/recorded-pushes,
refused unless their manifest has the SHA-256 of limits.json), estimates each push from the start of its trace
([VP §4], without the twin), replays it in the twin with the firmware the robot ran (--run: its build directory, with
candidate.json and build-host/librb1_fil.so), and compares peak tilt, time to recover and the verdict on AC-1 to AC-5
(T1 to T3). PASS when every push meets all three, FAIL when one misses one, BLOCKED when the dataset, the twin or the
firmware is missing or not the frozen one, or a push cannot be estimated. The result names the twin version, each
push's errors and the impulse-equivalent error J_err that the plan compares with the 0.05 N*s margin.
"""

import pathlib
import sys

import common as c

TWIN_FIDELITY = c.SAMPLE_DIR / "twin" / "fidelity"


def twin_environment(r):
    """The fidelity module and the twin's modules, or None (BLOCKED) outside the twin's environment."""
    if not (c.SAMPLE_DIR / "twin" / "harness" / "push.py").is_file() or not (TWIN_FIDELITY / "fidelity.py").is_file():
        r.reason("no twin or no twin/fidelity in this release; the twin's error cannot be judged")
        return None
    sys.path.insert(0, str(TWIN_FIDELITY))
    try:
        import fidelity  # noqa: PLC0415 - needs MuJoCo, NumPy and PyArrow, only in the twin's environment
        fil, _ = fidelity._twin_modules()
    except ImportError as e:
        r.reason(f"not the twin's environment (twin/fidelity/Dockerfile): {e}")
        return None
    return fidelity, fil


def body(args, r):
    env = twin_environment(r)
    if env is None:
        return c.BLOCKED, "needs the twin"
    fd, fil = env
    lim = c.limits()
    dataset = pathlib.Path(args.dataset).resolve()
    if not args.run:
        r.reason("--run names no build of the release firmware for the twin to replay the pushes with")
        return c.BLOCKED, "no firmware"
    run = pathlib.Path(args.run).resolve()
    lib, record = run / "build-host" / "librb1_fil.so", run / "candidate.json"
    if not lib.is_file() or not record.is_file():
        r.reason(f"{run} has no build-host/librb1_fil.so with its candidate.json")
        return c.BLOCKED, "no firmware"
    r.input("dataset_manifest", dataset / "manifest.json")
    r.input("library", lib)
    r.input("build_record", record)
    def log(line):
        with open(r.log, "a") as fh:
            fh.write(line + "\n")

    try:
        report = fd.measure(dataset, lib, record, lim, log=log)
    except (fd.Refused, fil.FilRefused) as e:
        r.reason(str(e))
        return c.BLOCKED, "not the frozen dataset or not the robot's firmware"
    except fd.NoEstimate as e:
        r.reason(f"[VP §4] cannot estimate a push: {e}")
        return c.BLOCKED, "a push cannot be estimated"
    r.data["details"] = report
    for p in report["pushes"]:
        for problem in p["problems"]:
            r.reason(f"episode {p['episode']}: {problem}")
    summary = (f"twin {report['twin_version']}: {sum(p['passed'] for p in report['pushes'])} of "
               f"{len(report['pushes'])} pushes within [VP §5]; largest peak tilt error "
               f"{report['max_peak_err_rel']:.1%}, time to recover {report['max_stable_err_s']} s, "
               f"J_err {report['max_j_err_n_s']} N*s")
    return (c.PASS if report["passed"] else c.FAIL), summary


def add_args(p):
    p.add_argument("--run", help="build directory of the firmware the robot ran: candidate.json and "
                                 "build-host/librb1_fil.so")
    p.add_argument("--dataset", default=str(c.SAMPLE_DIR / "twin" / "data" / "recorded-pushes"),
                   help="the recorded pushes (their manifest's SHA-256 must be that of limits.json)")


if __name__ == "__main__":
    sys.exit(c.main("fidelity", "simulation", add_args, body))
