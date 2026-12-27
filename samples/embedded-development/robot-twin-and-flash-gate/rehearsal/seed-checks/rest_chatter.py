#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Rest chatter in the twin: does a candidate firmware reverse its motor duty cycle after cycle while it stands still?

A balance loop holding a slow limit cycle reverses the duty a few times a second. A compensation that feeds its own
torque request back can instead reverse it nearly every 5 ms cycle (the twin accepts that, since its bridge has no
inductance and its deadband takes the duty's sign; a real bridge would reverse its current every cycle). For each
candidate built by make-candidates.sh ($OUT/<name>/build-host/librb1_fil.so, checked against candidate.json) this
starts the robot in the twin as twin/harness/push.py does, with each seed of the push tests and no push, and counts
over the last 300 loop cycles (1.5 s) of the run, per wheel, the cycles at which the duty changes sign (from one
nonzero duty to one of the other sign). A candidate passes when no wheel of any seed has more than --max-flips (a
design choice: 20, about three times the baseline's largest count, 7, and an eighth of the 150 of a duty that reverses
every other cycle). Exits 1 if a candidate does not pass.

Run in the twin's container (twin/tools/Dockerfile). --sample is the sample directory that has twin/ (by default the
one this file is in):
    python3 rehearsal/seed-checks/rest_chatter.py --candidates /cand [--names baseline travel-term]
"""
import argparse
import multiprocessing as mp
import pathlib
import statistics
import sys

WINDOW = 300  # loop cycles, 1.5 s at 5 ms
NAMES = ["baseline", "travel-term", "capped-recovery", "long-multiply", "travel-term-uncompensated"]
_twin = None


def _load(sample, lib, record):
    global _twin
    sys.path.insert(0, str(pathlib.Path(sample) / "twin" / "harness"))
    import push  # noqa: E402
    _twin = push.Twin(lib, record)


def _run(seed):
    import push  # noqa: E402  (on the path since _load)
    names = [n for n, _ in push.TRACE_FIELDS]
    ph, tilt = names.index("phase"), names.index("tilt_deg")
    r, rows = _twin.run(0.0, "front", seed, trace=True, test_id="rest")
    out = {"seed": seed, "fell": r["fell"], "started": r["started"]}
    free = [x for x in rows if x[ph] == "free"][-WINDOW:]
    if r["fell"] or len(free) < WINDOW:
        return out
    flips, step = [], 0
    for col in ("duty_l", "duty_r"):
        d = [int(x[names.index(col)]) for x in free]
        flips.append(sum(1 for a, b in zip(d, d[1:]) if a and b and (a > 0) != (b > 0)))
        step = max(step, max(abs(b - a) for a, b in zip(d, d[1:])))
    t = [float(x[tilt]) for x in free]
    out.update(flips=max(flips), step=step, tilt_p2p=max(t) - min(t))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidates", required=True, help="the $OUT directory of make-candidates.sh")
    ap.add_argument("--names", nargs="*", default=NAMES)
    ap.add_argument("--sample", help="the sample directory with twin/ (default: the one this file is in)")
    ap.add_argument("--max-flips", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=mp.cpu_count())
    a = ap.parse_args(argv)
    a.sample = a.sample or str(pathlib.Path(__file__).resolve().parents[2])
    sys.path.insert(0, str(pathlib.Path(a.sample) / "twin" / "harness"))
    import push  # noqa: E402
    seeds = list(push.load_tests(push.plant_mod.load_facts())["seeds"])
    print(f"Twin {push.twin_version()}; no push, seeds {seeds[0]}-{seeds[-1]}; the last {WINDOW} loop cycles; "
          f"limit {a.max_flips} duty sign changes per wheel")
    print("| Candidate | Duty sign changes per 300 cycles, largest (median) | Largest duty step, Q1.15 (% of full) | "
          "Tilt peak to peak, largest (deg) | Fell | Result |")
    print("| --- | --- | --- | --- | --- | --- |")
    ok = True
    for name in a.names:
        d = pathlib.Path(a.candidates) / name
        lib, record = str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")
        with mp.get_context("spawn").Pool(a.jobs, initializer=_load, initargs=(a.sample, lib, record)) as pool:
            runs = pool.map(_run, seeds)
        up = [r for r in runs if "flips" in r]
        fl = [r["flips"] for r in up]
        good = len(up) == len(runs) and max(fl) <= a.max_flips
        ok &= good
        step = max(r["step"] for r in up) if up else 0
        print(f"| {name} | {max(fl, default='-')} ({statistics.median_low(fl) if fl else '-'}) | {step} "
              f"({100 * step / 32768:.1f} %) | {max((r['tilt_p2p'] for r in up), default=0):.2f} | "
              f"{sum(r['fell'] or not r['started'] for r in runs)} of {len(runs)} | {'pass' if good else 'FAIL'} |",
              flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
