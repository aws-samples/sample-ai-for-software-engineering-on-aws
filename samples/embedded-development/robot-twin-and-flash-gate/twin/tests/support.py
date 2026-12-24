# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Shared set-up of the twin's tests: the harness on the path, and one build of reference-project/ as released, whose
directory RB1_BUILD names: build-host/librb1_fil.so and the build's record, candidate.json, with its SHA-256."""
import multiprocessing
import os
import pathlib
import sys

HARNESS = pathlib.Path(__file__).resolve().parents[1] / "harness"
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS.parent / "identify"))


def build():
    """(library, build record) of the release build. The tests need a real build; without it they fail, not skip."""
    root = os.environ.get("RB1_BUILD")
    if not root:
        raise RuntimeError("set RB1_BUILD to a directory with build-host/librb1_fil.so and candidate.json of a build "
                           "of reference-project/ as released")
    d = pathlib.Path(root)
    return str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")


_twin = None


def _load():
    global _twin
    import push
    _twin = push.Twin(*build())


def _run(job):
    return _twin.run(*job, trace=False)[0]


def runs_elsewhere(jobs, processes=2):
    """Results of twin.run(impulse, direction, seed) for each job, in other processes that each load the build."""
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(processes, initializer=_load) as pool:
        return pool.map(_run, jobs)
