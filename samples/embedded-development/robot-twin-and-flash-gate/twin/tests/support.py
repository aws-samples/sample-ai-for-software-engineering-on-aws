# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Shared set-up of the twin's tests: the harness on the path, and the candidate builds of
rehearsal/seed-checks/make-candidates.sh, whose $OUT directory RB1_CANDIDATES names."""
import multiprocessing
import os
import pathlib
import sys

HARNESS = pathlib.Path(__file__).resolve().parents[1] / "harness"
sys.path.insert(0, str(HARNESS))


def candidate(name):
    """(library, build record) of a candidate. The tests need real builds; without them they fail, not skip."""
    root = os.environ.get("RB1_CANDIDATES")
    if not root:
        raise RuntimeError("set RB1_CANDIDATES to the $OUT directory of rehearsal/seed-checks/make-candidates.sh")
    d = pathlib.Path(root) / name
    return str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")


_twin = None


def _load(name):
    global _twin
    import push
    _twin = push.Twin(*candidate(name))


def _run(job):
    return _twin.run(*job, trace=False)[0]


def runs_elsewhere(name, jobs, processes=2):
    """Results of twin.run(impulse, direction, seed) for each job, in other processes that load this candidate: one
    firmware instance per process, so a candidate other than the test process's own runs there."""
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(processes, initializer=_load, initargs=(name,)) as pool:
        return pool.map(_run, jobs)
