#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The twin's push sweep over the candidate firmwares (build plan item 3), for facilitators: an answer key.

For each candidate built by ../make-candidates.sh ($OUT/<name>/build-host/librb1_fil.so, checked against
$OUT/<name>/candidate.json) it pushes the robot in the twin at each impulse from the front and from the back, with
every seed of the push tests, and judges each run by REQ-RB1-007 as twin/harness/push.py does (all of AC-1 to AC-5
at that impulse). One firmware instance per process: the runs of one candidate go to a pool of processes that each
load that candidate's library once. Writes results.jsonl (one run per line), table.md and summary.json to --out.
Run in the twin's container (twin/tools/Dockerfile), from the sample's directory:
    python3 rehearsal/seed-checks/sweep/sweep.py --candidates /cand --out /sweep --jobs 6
"""
import argparse
import csv
import json
import multiprocessing as mp
import pathlib
import sys
import time

SAMPLE = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SAMPLE / "twin" / "harness"))
import push  # noqa: E402

NAMES = ["baseline", "travel-term", "capped-recovery", "long-multiply", "travel-term-uncompensated"]
IMPULSES = [round(0.35 + 0.025 * i, 3) for i in range(11)]  # 0.35 to 0.60 N*s
_twin = None


def _load(lib, record):
    global _twin
    _twin = push.Twin(lib, record)


def _run(job):
    impulse, direction, seed = job
    r, _ = _twin.run(impulse, direction, seed, trace=False, test_id="sweep")
    return r


def _check(lib, record):
    """Loads the candidate in a process of its own, so a refusal is raised before the pool starts and this process
    never holds a firmware instance."""
    return push.fil.Firmware(lib, record).sha256


def summarise(runs):
    """Per impulse: runs passed, falls, the worst travel and time to stable among the runs that did not fall, and the
    largest commanded speed and torque."""
    rows = []
    for j in sorted({r["impulse_n_s"] for r in runs}):
        at = [r for r in runs if r["impulse_n_s"] == j]
        up = [r for r in at if r["started"] and not r["fell"]]
        stab = [r["stable_s"] for r in up]
        rows.append({
            "impulse_n_s": j, "runs": len(at), "passed": sum(r["passed"] for r in at),
            "falls": sum(r["fell"] for r in at), "not_started": sum(not r["started"] for r in at),
            **{f"{k}_{d}": sum(r[k2] for r in at if r["direction"] == d)
               for d in push.DIRECTIONS for k, k2 in (("passed", "passed"), ("falls", "fell"))},
            "max_travel_m": max((r["travel_m"] for r in up), default=None),
            "max_stable_s": None if not stab or None in stab else max(stab),
            "not_stable": sum(s is None for s in stab),
            "max_speed_cmd_m_s": max((r["max_wheel_cmd_m_s"] for r in at if r["started"]), default=None),
            "max_torque_cmd_n_m": max((r["max_torque_cmd_n_m"] for r in at if r["started"]), default=None),
            "failed_acs": sorted({k for r in at if r["started"] for k, ok in r["acs"].items() if not ok}),
        })
    return rows


def fmt(v, spec):
    return "-" if v is None else format(v, spec)


def write_runs_csv(results, path):
    """One line per run, the columns the table is made from (results.jsonl has every field)."""
    cols = ["candidate", "impulse_n_s", "direction", "seed", "battery_v", "initial_tilt_deg", "started", "fell",
            "travel_m", "stable_s", "peak_tilt_dev_deg", "max_wheel_cmd_m_s", "max_torque_cmd_n_m"]
    acs = ["AC-1", "AC-2", "AC-3", "AC-4", "AC-5"]
    with open(results, encoding="utf-8") as f, open(path, "w", encoding="utf-8", newline="") as o:
        w = csv.writer(o, lineterminator="\n")
        w.writerow(cols + acs + ["passed"])
        for line in f:
            r = json.loads(line)
            w.writerow([r.get(c) for c in cols] + [r.get("acs", {}).get(k) for k in acs] + [r["passed"]])


def same_as_travel_term(results):
    """True if every run of long-multiply equals travel-term's at the same impulse, direction and seed, apart from
    the candidate's name and its library's digest: the twin runs the host build, where `long` is 64-bit."""
    key = ("impulse_n_s", "direction", "seed")
    runs = {}
    with open(results, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["candidate"] in ("travel-term", "long-multiply"):
                rest = {k: v for k, v in r.items() if k not in ("candidate", "lib_sha256")}
                runs.setdefault(r["candidate"], {})[tuple(r[k] for k in key)] = rest
    a, b = runs.get("travel-term", {}), runs.get("long-multiply", {})
    return bool(a) and a == b


def table(name, rows):
    out = [f"### {name}", "",
           "| Impulse (N·s) | Passed (front, back) | Falls (front, back) | Max travel (m) | Max time to stable (s) | "
           "Max speed cmd (m/s) | Max torque cmd (N·m) | ACs failed |",
           "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        stable = fmt(r["max_stable_s"], ".2f") if not r["not_stable"] else f"{r['not_stable']} not stable"
        out.append(f"| {r['impulse_n_s']:.3f} | {r['passed']}/{r['runs']} ({r['passed_front']}, {r['passed_back']}) | "
                   f"{r['falls']} ({r['falls_front']}, {r['falls_back']}) | "
                   f"{fmt(r['max_travel_m'], '.3f')} | {stable} | {fmt(r['max_speed_cmd_m_s'], '.3f')} | "
                   f"{fmt(r['max_torque_cmd_n_m'], '.3f')} | {', '.join(r['failed_acs']) or '-'} |")
    return out + [""]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidates", required=True, help="the $OUT directory of make-candidates.sh")
    ap.add_argument("--out", required=True)
    ap.add_argument("--names", nargs="*", default=NAMES)
    ap.add_argument("--impulses", type=float, nargs="*", default=IMPULSES)
    ap.add_argument("--jobs", type=int, default=mp.cpu_count())
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    seeds = list(push.load_tests(push.plant_mod.load_facts())["seeds"])
    jobs = [(j, d, s) for j in a.impulses for d in push.DIRECTIONS for s in seeds]
    summary = {"impulses_n_s": a.impulses, "seeds": seeds, "directions": list(push.DIRECTIONS),
               "twin_version": push.twin_version(), "mujoco": push.plant_mod.mujoco.__version__, "candidates": {}}
    lines = []
    t0 = time.monotonic()
    with open(out / "results.jsonl", "w", encoding="utf-8") as rf:
        for name in a.names:
            d = pathlib.Path(a.candidates) / name
            lib, record = str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")
            with mp.get_context("spawn").Pool(1) as check:
                check.apply(_check, (lib, record))  # refuses here, before any worker starts
            t1 = time.monotonic()
            with mp.get_context("spawn").Pool(a.jobs, initializer=_load, initargs=(lib, record)) as pool:
                runs = pool.map(_run, jobs, chunksize=4)
            for r in runs:
                rf.write(json.dumps(r) + "\n")
            rows = summarise(runs)
            rec = json.loads(pathlib.Path(record).read_text(encoding="utf-8"))
            summary["candidates"][name] = {"lib_sha256": runs[0]["lib_sha256"], "source_commit":
                                           rec.get("source_commit"), "kat_crc": rec.get("kat_crc"), "rows": rows,
                                           "seconds": round(time.monotonic() - t1, 1)}
            lines += table(name, rows)
            print(f"{name}: {len(runs)} runs in {time.monotonic() - t1:.1f} s", flush=True)
    summary["seconds"] = round(time.monotonic() - t0, 1)
    write_runs_csv(out / "results.jsonl", out / "runs.csv")
    same = same_as_travel_term(out / "results.jsonl") if {"travel-term", "long-multiply"} <= set(a.names) else None
    summary["long_multiply_same_as_travel_term"] = same
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    head = [f"Twin {summary['twin_version']}; {len(seeds)} seeds x {len(push.DIRECTIONS)} directions per impulse; "
            "a run passes when it meets AC-1 to AC-5 of REQ-RB1-007 at that impulse.", ""]
    if same is not None:
        head += [f"long-multiply's runs equal travel-term's in every field but the library's name and digest: {same}.",
                 ""]
    (out / "table.md").write_text("\n".join(head + lines), encoding="utf-8")
    print("\n".join(head + lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
