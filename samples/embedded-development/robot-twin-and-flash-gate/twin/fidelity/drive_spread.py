#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The twin's own spread on the drive tests, from which [VP §9]'s thresholds were set before any recorded drive
existed. Runs drive.run for every point of knowledge/tests/drive-tests.yaml and every seed given, in the image of this
folder's Dockerfile, from the sample's directory:

    python3 twin/fidelity/drive_spread.py --lib <build-host/librb1_fil.so> --record <candidate.json> --out <dir> \
        [--seeds 1 2 3] [--points DT-17 DT-18] [--jobs 4]

Writes <dir>/runs.jsonl (one result per run) and <dir>/spread.md (per point: the range and the standard deviation over
the seeds of each metric). With --tilt and --battery every seed runs with that initial tilt and battery voltage in
place of its own, as a replay does [VP §9.4], so only the IMU's bias and noise differ between seeds.
"""
import argparse
import contextlib
import json
import multiprocessing as mp
import pathlib
import statistics
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import drive  # noqa: E402

METRICS = ["tilt_peak_deg", "stop_travel_m", "stable_after_stop_s"]
_ctx = {}


def _load(lib, record, tilt, battery):
    _, push_mod = drive._harness()
    tw = push_mod.Twin(lib, record)
    _ctx.update(tw=tw, push=push_mod, dtests=drive.load_drive_tests(tw.facts), tilt=tilt, battery=battery)


@contextlib.contextmanager
def _conditions(push_mod, tilt, battery):
    if tilt is None:
        yield
        return
    original = push_mod.draw

    def draw(seed, facts, tests):
        imu, _, _ = original(seed, facts, tests)
        return imu, tilt, battery

    push_mod.draw = draw
    try:
        yield
    finally:
        push_mod.draw = original


def _run(job):
    pid, target, kind, seed = job
    with _conditions(_ctx["push"], _ctx["tilt"], _ctx["battery"]):
        r = drive.run(_ctx["tw"], _ctx["dtests"], target, kind, seed)
    return dict(r, point=pid)


def table(runs, points):
    lines = ["| Point | Command | Runs | Falls | Peak tilt (°) min–max, sd | Stop travel (m) min–max, sd | "
             "Stable after stop (s) min–max, sd |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for p in points:
        rs = [r for r in runs if r["point"] == p["id"]]
        up = [r for r in rs if r["started"] and not r["fell"]]
        cells = []
        for m in METRICS:
            v = [r[m] for r in up if r.get(m) is not None]
            if len(v) < len(up) or not v:
                cells.append(f"{len(up) - len(v)} not stable" if up else "—")
                continue
            sd = statistics.stdev(v) if len(v) > 1 else 0.0
            fmt = ".4f" if m == "stop_travel_m" else ".3f"
            cells.append(f"{min(v):{fmt}}–{max(v):{fmt}}, {sd:{fmt}}")
        cmd = f"{drive.signed_speed(p):+.2f} m/s {p['kind']}"
        lines.append(f"| {p['id']} | {cmd} | {len(rs)} | {sum(r['fell'] for r in rs)} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lib", required=True)
    ap.add_argument("--record", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, nargs="+")
    ap.add_argument("--points", nargs="*")
    ap.add_argument("--tilt", type=float, help="initial tilt from the balance angle, deg, for every seed")
    ap.add_argument("--battery", type=float, help="battery voltage, V, for every seed (with --tilt)")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args(argv)
    if (a.tilt is None) != (a.battery is None):
        ap.error("--tilt and --battery go together")
    _load(a.lib, a.record, a.tilt, a.battery)
    tw, dtests = _ctx["tw"], _ctx["dtests"]
    seeds = a.seeds or list(dtests["seeds"])
    points = [p for p in dtests["points"] if not a.points or p["id"] in a.points]
    jobs = [(p["id"], drive.signed_speed(p), p["kind"], s) for p in points for s in seeds]
    with mp.get_context("spawn").Pool(a.jobs, initializer=_load, initargs=(a.lib, a.record, a.tilt, a.battery)) as pl:
        runs = pl.map(_run, jobs)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    head = (f"twin {tw.version}, candidate {tw.candidate}, librb1_fil sha256 {tw.fw.sha256}, drive tests "
            f"{dtests['version']}, seeds {seeds[0]}–{seeds[-1]}"
            + ("" if a.tilt is None else f", every seed at tilt {a.tilt} deg and {a.battery} V"))
    with open(out / "runs.jsonl", "w", encoding="utf-8") as f:
        for r in runs:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    (out / "spread.md").write_text(head + "\n\n" + table(runs, points), encoding="utf-8")
    print(head)
    print(table(runs, points))
    return 0


if __name__ == "__main__":
    sys.exit(main())
