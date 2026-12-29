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

--rest instead reports the slow swing at rest, which the count of sign changes does not show, and judges nothing (exit
0): per candidate, over the seeds, the tilt's swing over the last 300 cycles, its period (between upward crossings of
the window's mean tilt), the faster wheel's largest speed there, and the longest time for which STABLE-DEF's tilt and
wheel speed limits hold without a break, counted from the release and counted from the end of the (zero) push, which is
where AC-5 counts from. --observe-s observes longer than the push tests do.

Run in the twin's container (twin/tools/Dockerfile). --sample is the sample directory that has twin/ (by default the
one this file is in):
    python3 rehearsal/seed-checks/rest_chatter.py --candidates /cand [--names baseline travel-term]
    python3 rehearsal/seed-checks/rest_chatter.py --candidates /cand --rest [--observe-s 60]
"""
import argparse
import multiprocessing as mp
import pathlib
import statistics
import sys

WINDOW = 300  # loop cycles, 1.5 s at 5 ms
NAMES = ["baseline", "travel-term", "capped-recovery", "long-multiply", "travel-term-uncompensated"]
_twin = None


def _load(sample, lib, record, observe_s=None):
    global _twin
    sys.path.insert(0, str(pathlib.Path(sample) / "twin" / "harness"))
    import push  # noqa: E402
    _twin = push.Twin(lib, record)
    if observe_s is not None:
        _twin.tests["observe_s"] = observe_s  # in this process only; the push tests' file is not changed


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


def _rest(seed):
    """One seed's figures at rest, for --rest."""
    import push  # noqa: E402  (on the path since _load)
    names = [n for n, _ in push.TRACE_FIELDS]
    ph, tilt, vl, vr = (names.index(n) for n in ("phase", "tilt_deg", "v_l_m_s", "v_r_m_s"))
    r, rows = _twin.run(0.0, "front", seed, trace=True, test_id="rest")
    free = [x for x in rows if x[ph] == "free"]
    if r["fell"] or not r["started"] or len(free) < WINDOW:
        return {"seed": seed, "fell": True}
    dt = _twin.facts["LOOP-PERIOD"]["ms"] / 1000
    last = free[-WINDOW:]
    t = [float(x[tilt]) for x in last]
    mean = statistics.fmean(t)
    up = [i for i in range(1, len(t)) if t[i - 1] < mean <= t[i]]
    # STABLE-DEF's limits as push.py applies them, here to the trace's (rounded) values.
    stable, beta = _twin.tests["stable"], _twin.plant.balance_angle_deg

    def longest_hold(part):
        held = longest = 0
        for x in part:
            ok = (abs(float(x[tilt]) - beta) < stable["deg"]
                  and max(abs(float(x[vl])), abs(float(x[vr]))) < stable["m_s"])
            held = held + 1 if ok else 0
            longest = max(longest, held)
        return longest * dt

    after = round(push.SETTLE_S / dt) + round(_twin.tests["push"]["duration_ms"] / 1000 / dt)
    return {"seed": seed, "fell": False, "swing": max(t) - min(t),
            "period": (up[-1] - up[0]) * dt / (len(up) - 1) if len(up) > 1 else None,
            "wheel": max(max(abs(float(x[vl])), abs(float(x[vr]))) for x in last),
            "from_release": longest_hold(free), "after_push": longest_hold(free[after:]), "needed": stable["hold_s"]}


def _span(values, fmt):
    return f"{min(values):{fmt}}-{max(values):{fmt}}" if values else "-"


def rest(a, push, seeds):
    observe = a.observe_s if a.observe_s is not None else push.load_tests(push.plant_mod.load_facts())["observe_s"]
    print(f"Twin {push.twin_version()}; no push, seeds {seeds[0]}-{seeds[-1]}, observed {observe:g} s after the "
          f"zero push; swing, period and wheel speed over the last {WINDOW} loop cycles; "
          "smallest-largest over the seeds")
    print("| Candidate | Tilt peak to peak (deg) | Period (s) | Faster wheel, largest (m/s) | "
          "Longest STABLE-DEF hold from the release (s) | After the push (s) | Hold needed (s) | Fell |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name in a.names:
        d = pathlib.Path(a.candidates) / name
        lib, record = str(d / "build-host" / "librb1_fil.so"), str(d / "candidate.json")
        with mp.get_context("spawn").Pool(a.jobs, initializer=_load,
                                          initargs=(a.sample, lib, record, a.observe_s)) as pool:
            runs = pool.map(_rest, seeds)
        up = [r for r in runs if not r["fell"]]
        print(f"| {name} | {_span([r['swing'] for r in up], '.2f')} | "
              f"{_span([r['period'] for r in up if r['period'] is not None], '.2f')} | "
              f"{_span([r['wheel'] for r in up], '.3f')} | {_span([r['from_release'] for r in up], '.3f')} | "
              f"{_span([r['after_push'] for r in up], '.3f')} | "
              f"{up[0]['needed'] if up else '-'} | {len(runs) - len(up)} of {len(runs)} |", flush=True)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidates", required=True, help="the $OUT directory of make-candidates.sh")
    ap.add_argument("--names", nargs="*", default=NAMES)
    ap.add_argument("--sample", help="the sample directory with twin/ (default: the one this file is in)")
    ap.add_argument("--max-flips", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=mp.cpu_count())
    ap.add_argument("--rest", action="store_true", help="report the swing at rest instead of counting sign changes")
    ap.add_argument("--observe-s", type=float, help="with --rest: seconds observed after the zero push")
    a = ap.parse_args(argv)
    if a.observe_s is not None and not a.rest:
        ap.error("--observe-s needs --rest")
    a.sample = a.sample or str(pathlib.Path(__file__).resolve().parents[2])
    sys.path.insert(0, str(pathlib.Path(a.sample) / "twin" / "harness"))
    import push  # noqa: E402
    seeds = list(push.load_tests(push.plant_mod.load_facts())["seeds"])
    if a.rest:
        return rest(a, push, seeds)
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
