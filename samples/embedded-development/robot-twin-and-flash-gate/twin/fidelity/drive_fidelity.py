#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The twin's error on the recorded drives, as twin/verification-plan.md [VP] §9 defines it.

- fidelity.read_dataset on twin/data/recorded-drives: refused unless every file has the SHA-256 its manifest gives and
  the manifest has the SHA-256 of checks/limits.json (drive_dataset_manifest_sha256, which its owner adds);
- recorded_metrics: peak tilt, stop travel and time to stable after the stop, from the trace and the stop command's
  time in the main computer's log [VP §9.2];
- replayable: every drive command was sent 1.0 s after the release, or the check is BLOCKED [VP §9.4];
- replay: drive.run with the recorded command and the recording's initial tilt and battery voltage, seeds 1 to 5
  [VP §9.4];
- compare: D1 to D4, with the guard band listed and not counted [VP §9.3];
- spread_summary and use: S_err, S⁺, T_max, L, the proposals (a) to (c), A⁺ and Q⁺ [VP §9.7].

Runs in the image of this folder's Dockerfile, from the sample's directory, with the release firmware's build:

    python3 twin/fidelity/drive_fidelity.py --run <baseline build dir> --results <dir>

It writes <dir>/drive-fidelity.json and .log as checks/fidelity.sh writes fidelity.json (checks/lib/common.py), and
exits 0 PASS, 1 FAIL, 3 BLOCKED. It runs once, on twin rb1-twin-14bae3fe2eb7 [VP §9.7].
"""
import json
import math
import pathlib
import statistics
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import drive  # noqa: E402
import fidelity as fd  # noqa: E402

DATASET = fd.SAMPLE / "twin" / "data" / "recorded-drives"
SPREAD = HERE / "drive-spread" / "all-draws"   # [VP §9.7] T_max and the largest stop travel by speed
LIMIT_KEY = "drive_dataset_manifest_sha256"     # the key of checks/limits.json its owner adds [VP §9.5]
TWIN_VERSION = "rb1-twin-14bae3fe2eb7"          # [VP §9.7]: the comparison runs with this twin, or not at all
PEAK_TILT_REL = 0.10                            # D1 [VP §9.3]
STOP_TRAVEL_M = 0.05                            # D2 [VP §9.3], and E on a FAIL [VP §9.7]
STABLE_S = 0.25                                 # D3 [VP §9.3]
# "Within X" in [VP §9.3] holds at exactly X: compare() rounds each difference (and each bound it computes) to 9
# decimals first, so float subtraction (1.07 - 0.82 = 0.25000000000000006) does not put an exact hit outside.
REPLAY_SEEDS = [1, 2, 3, 4, 5]                  # [VP §9.4]
COMMAND_S = drive.DRIVE_AFTER_S                 # [VP §9.4]: the drive command 1.0 s after the release
ACS = drive.ACS
COLUMNS = ["rb1/drive/test", "rb1/drive/target_m_s", "rb1/drive/kind", "rb1/drive/command_s", "rb1/drive/stop_s"]
METRICS = ["tilt_peak_deg", "stop_travel_m", "stable_after_stop_s"]


def recorded_metrics(ep, beta_deg, f):
    """[VP §9.2] from the trace: the peak tilt from the balance angle over the frames after the release (as drive.run
    and the robot's verdict take it), the largest distance of the axle from where it was at the stop command, and the
    time from the stop command to the start of the first STABLE-DEF hold (None if none starts). Stop travel and time
    to stable are None when the recording ends before the stop command (the robot fell)."""
    dt = f["LOOP-PERIOD"]["ms"] / 1000
    st = f["STABLE-DEF"]
    dev = abs(ep["tilt_deg"] - beta_deg)
    out = {"tilt_peak_deg": round(float(dev[1:].max()), 4), "stop_travel_m": None, "stable_after_stop_s": None}
    k = round(float(ep["rb1/drive/stop_s"]) / dt)
    if k >= len(ep["t"]) - 1:
        return out
    if abs(float(ep["t"][k]) - k * dt) > dt / 2:
        raise fd.Refused(f"episode {ep['index']}: frame {k} is not at the stop command's time")
    x = ep["axle_x_m"]
    out["stop_travel_m"] = round(float(abs(x[k + 1:] - x[k]).max()), 5)
    ok = (dev < st["deg"]) & (np.maximum(abs(ep["wheel_l_m_s"]), abs(ep["wheel_r_m_s"])) < st["m_s"])
    need, run = round(st["hold_s"] / dt), 0
    for i in range(k + 1, len(ep["t"])):
        run = run + 1 if ok[i] else 0
        if run >= need:
            out["stable_after_stop_s"] = round((i - need + 1 - k) * dt, 3)
            break
    return out


def replayable(episodes):
    """[VP §9.4]: a recording whose drive command was not sent 1.0 s after the release is not replayed."""
    for ep in episodes:
        if not math.isclose(float(ep["rb1/drive/command_s"]), COMMAND_S, abs_tol=1e-6):
            raise fd.Refused(f"episode {ep['index']}: the drive command was sent {ep['rb1/drive/command_s']} s after "
                             f"the release, not {COMMAND_S} s; [VP §9.4] does not replay it")


def replay(tw, dtests, target_m_s, kind, tilt0_deg, battery_v, seeds):
    """drive.run with the recorded command and the recording's initial tilt and battery voltage; each seed draws the
    IMU's bias and noise only (fidelity.recording_conditions)."""
    _, push_mod = fd._twin_modules()
    with fd.recording_conditions(push_mod, tilt0_deg, battery_v):
        return [drive.run(tw, dtests, target_m_s, kind, s) for s in seeds]


def _mean(runs, metric):
    v = [r.get(metric) for r in runs]
    return None if any(x is None for x in v) else statistics.fmean(v)


def compare(rec, verdict, runs, f):
    """D1 to D4 for one drive: rec the recorded metrics, verdict the recording's, runs the twin's replays."""
    if not runs or not all(r["started"] for r in runs):
        return {"passed": False, "problems": ["the twin's replay did not start balancing"], "guard_band": [],
                "verdicts_checked": 0}
    problems, guarded, out = [], [], {}
    fell = [r["seed"] for r in runs if r["fell"]]

    peak = _mean(runs, "tilt_peak_deg")
    if peak is None:
        problems.append(f"D1 peak tilt: the twin fell with seeds {fell}")
    else:
        err = rec["tilt_peak_deg"] - peak
        out.update(peak_twin_deg=round(peak, 4), a_err_rel=round(err / peak, 4))
        if round(abs(err), 9) > round(PEAK_TILT_REL * rec["tilt_peak_deg"], 9):
            problems.append(f"D1 peak tilt: twin {peak:.2f} deg, recorded {rec['tilt_peak_deg']:.2f} deg "
                            f"({-err / rec['tilt_peak_deg']:+.1%}, allowed {PEAK_TILT_REL:.0%})")

    travel = _mean(runs, "stop_travel_m")
    if rec["stop_travel_m"] is None or travel is None:
        if not (rec["stop_travel_m"] is None and all(r.get("stop_travel_m") is None for r in runs)):
            problems.append(f"D2 stop travel: recorded {rec['stop_travel_m']}, twin "
                            f"{[r.get('stop_travel_m') for r in runs]}")
    else:
        s_err = rec["stop_travel_m"] - travel
        out.update(stop_travel_twin_m=round(travel, 5), s_err_m=round(s_err, 5))
        if round(abs(s_err), 9) > STOP_TRAVEL_M:
            problems.append(f"D2 stop travel: twin {travel:.4f} m, recorded {rec['stop_travel_m']:.4f} m "
                            f"({-s_err:+.4f} m, allowed {STOP_TRAVEL_M} m)")

    stables = [r.get("stable_after_stop_s") for r in runs]
    if rec["stable_after_stop_s"] is None and all(s is None for s in stables):
        pass  # both not stable
    elif rec["stable_after_stop_s"] is None or any(s is None for s in stables):
        problems.append(f"D3 time to stable after the stop: recorded {rec['stable_after_stop_s']}, twin {stables}")
    else:
        stable = statistics.fmean(stables)
        q_err = rec["stable_after_stop_s"] - stable
        out.update(stable_twin_s=round(stable, 3), q_err_s=round(q_err, 3))
        if round(abs(q_err), 9) > STABLE_S:
            problems.append(f"D3 time to stable after the stop: twin {stable:.3f} s, recorded "
                            f"{rec['stable_after_stop_s']:.3f} s ({-q_err:+.3f} s, allowed {STABLE_S} s)")

    tilt_lim, fall = f["DRIVE-TILT"]["deg"], f["FALL-DEF"]["deg"]
    travel_lim, stable_lim = f["STOP-TRAVEL"]["m"], f["STOP-STABLE"]["within_s"]
    p, s, t = rec["tilt_peak_deg"], rec["stable_after_stop_s"], rec["stop_travel_m"]
    band = {"AC-8": round(abs(p - tilt_lim), 9) <= round(PEAK_TILT_REL * tilt_lim, 9)
            or round(abs(p - fall), 9) <= round(PEAK_TILT_REL * fall, 9),
            "AC-9": (t is not None and round(abs(t - travel_lim), 9) <= STOP_TRAVEL_M)
            or (s is not None and round(abs(s - stable_lim), 9) <= STABLE_S)}
    for ac in ACS:
        twin_says = {r["acs"][ac] for r in runs}
        if twin_says == {verdict[ac]}:
            continue
        if band[ac]:
            guarded.append(f"{ac}: recorded {verdict[ac]}, twin {sorted(twin_says)}, within the guard band")
            continue
        problems.append(f"D4 {ac}: recorded {'met' if verdict[ac] else 'not met'}, twin "
                        f"{'/'.join('met' if v else 'not met' for v in sorted(twin_says))} over the replay seeds")
    return dict(out, passed=not problems, problems=problems, guard_band=guarded,
                verdicts_checked=sum(1 for ac in ACS if not band[ac]),
                twin_verdicts={ac: sorted({r["acs"][ac] for r in runs}) for ac in ACS})


def spread_summary(runs):
    """[VP §9.7] from the twin's spread on the drive tests as they are: T_max, the largest stop travel up to and
    including each speed, and the largest peak tilt and time to stable that A⁺ and Q⁺ are added to."""
    if not runs or any(not r["started"] or r["fell"] or r.get("stable_after_stop_s") is None for r in runs):
        raise fd.Refused("the twin's spread has a run that did not start, fell or was not stable: no T_max")
    speeds = sorted({round(abs(r["target_m_s"]), 2) for r in runs})
    return {"runs": len(runs), "t_max_m": max(r["stop_travel_m"] for r in runs),
            "by_speed_m": {v: max(r["stop_travel_m"] for r in runs if round(abs(r["target_m_s"]), 2) <= v)
                           for v in speeds},
            "tilt_max_deg": max(r["tilt_peak_deg"] for r in runs),
            "stable_max_s": max(r["stable_after_stop_s"] for r in runs)}


def read_spread(root=SPREAD):
    """The spread's runs and the twin version its spread.md names."""
    root = pathlib.Path(root)
    version = (root / "spread.md").read_text(encoding="utf-8").split()[1].rstrip(",")
    runs = [json.loads(line) for line in (root / "runs.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return version, runs


def up_to_cm(x):
    """Rounded up to the next 0.01 m; a sum that is a whole number of centimetres up to float error stays."""
    return math.ceil(round(x * 100, 6)) / 100


def use(drives, spread, f):
    """[VP §9.7]: how the result is used, from every drive's comparison and the spread's summary."""
    passed = all(d["passed"] for d in drives)
    limit = f["STOP-TRAVEL"]["m"]
    s_plus = max([d["s_err_m"] for d in drives if d.get("s_err_m") is not None and d["s_err_m"] > 0], default=0.0)
    e = 0.0 if passed else STOP_TRAVEL_M
    margin = max(e, s_plus)
    big_l = up_to_cm(spread["t_max_m"] + margin)
    confirmed = passed and big_l <= limit + 1e-9
    a_plus = max([d["a_err_rel"] for d in drives if d.get("a_err_rel") is not None and d["a_err_rel"] > 0],
                 default=0.0)
    q_plus = max([d["q_err_s"] for d in drives if d.get("q_err_s") is not None and d["q_err_s"] > 0], default=0.0)
    out = {"passed": passed, "s_plus_m": round(s_plus, 5), "e_m": e, "t_max_m": spread["t_max_m"], "l_m": big_l,
           "stop_travel_confirmed": confirmed, "proposals": None,
           "a_plus_rel": round(a_plus, 4), "tilt_with_a_plus_deg": round(spread["tilt_max_deg"] * (1 + a_plus), 3),
           "tilt_with_a_plus_within": spread["tilt_max_deg"] * (1 + a_plus) <= f["DRIVE-TILT"]["deg"],
           "q_plus_s": round(q_plus, 3), "stable_with_q_plus_s": round(spread["stable_max_s"] + q_plus, 3),
           "stable_with_q_plus_within": spread["stable_max_s"] + q_plus <= f["STOP-STABLE"]["within_s"]}
    if confirmed:
        return out
    fits = [v for v, m in spread["by_speed_m"].items() if m + margin <= limit + 1e-9]
    out["proposals"] = {"a_stop_travel_m": big_l if big_l > limit + 1e-9 else None,
                        "b_envelope_m_s": max(fits) if fits else None}
    if not passed:
        groups = {}
        for d in drives:
            g = groups.setdefault(("forward" if d["target_m_s"] > 0 else "back", d["kind"]), [])
            g.append(d)
        out["proposals"]["c_context"] = [
            {"direction": direction, "kind": kind, "speeds_m_s": sorted(abs(d["target_m_s"]) for d in ds)}
            for (direction, kind), ds in sorted(groups.items()) if all(d["passed"] for d in ds)]
    return out


def measure(dataset, lib, record, manifest_sha256, facts=None, spread_dir=SPREAD, log=print):
    """The whole of [VP §9.2 to §9.4, §9.7]: returns a report; raises fidelity.Refused when it cannot judge."""
    f = facts or fd.load_facts()
    episodes, side, _ = fd.read_dataset(dataset, manifest_sha256, acs=ACS, columns=COLUMNS)
    rec_fw = json.loads(pathlib.Path(record).read_text())
    want = side["firmware"]
    if (rec_fw.get("source_commit"), rec_fw.get("sha256", {}).get("build-cm3/rb1_fw.bin")) != \
            (want["source_commit"], want["rb1_fw.bin_sha256"]):
        raise fd.Refused(f"the build is {rec_fw.get('name')} of {rec_fw.get('source_commit')}, the robot ran "
                         f"{want['name']} of {want['source_commit']} (rb1_fw.bin {want['rb1_fw.bin_sha256'][:12]})")
    replayable(episodes)
    spread_version, spread_runs = read_spread(spread_dir)
    tw = fd.twin(lib, record)
    if tw.version != TWIN_VERSION or spread_version != TWIN_VERSION:
        raise fd.Refused(f"the twin is {tw.version} and its spread {spread_version}; [VP §9.7] compares with "
                         f"{TWIN_VERSION} only (another version is a deviation, §9.8)")
    spread = spread_summary(spread_runs)
    dtests = drive.load_drive_tests(tw.facts)
    beta = side["calibration"]["balance_angle_deg"]
    drives = []
    for ep in episodes:
        rec = recorded_metrics(ep, beta, f)
        target, kind = float(ep["rb1/drive/target_m_s"]), ep["rb1/drive/kind"]
        runs = replay(tw, dtests, target, kind, float(ep["tilt_deg"][0] - tw.plant.balance_angle_deg),
                      float(ep["battery_v"][0]), REPLAY_SEEDS)
        cmp = compare(rec, ep["verdict"], runs, f)
        d = {"episode": ep["index"], "test": ep["rb1/drive/test"], "target_m_s": target, "kind": kind,
             "recorded": rec, "recorded_verdict": ep["verdict"], **cmp}
        drives.append(d)
        log(f"episode {ep['index']:2d}: {d['test']} {target:+.2f} m/s {kind}; peak {rec['tilt_peak_deg']:.2f} vs "
            f"{cmp.get('peak_twin_deg')} deg; stop travel {rec['stop_travel_m']} vs {cmp.get('stop_travel_twin_m')} m; "
            f"stable {rec['stable_after_stop_s']} vs {cmp.get('stable_twin_s')} s; "
            f"{'ok' if cmp['passed'] else '; '.join(cmp['problems'])}")
    return {"twin_version": tw.version, "dataset_manifest_sha256": manifest_sha256, "firmware": want,
            "lib_sha256": tw.fw.sha256, "replay_seeds": REPLAY_SEEDS, "drives": drives,
            "verdicts_checked": sum(d["verdicts_checked"] for d in drives),
            "guard_band": [f"episode {d['episode']}: {g}" for d in drives for g in d["guard_band"]],
            "spread": {k: v for k, v in spread.items() if k != "by_speed_m"},
            "spread_by_speed_m": {f"{v:.2f}": m for v, m in spread["by_speed_m"].items()}, **use(drives, spread, f)}


# ------------------------------------------------------------------------------------------------------- command line

def body(args, r):
    import common as c  # noqa: PLC0415 - checks/lib, on the path from __main__
    from check_fidelity import twin_environment  # noqa: PLC0415
    env = twin_environment(r)
    if env is None:
        return c.BLOCKED, "needs the twin"
    _, fil = env
    want = c.limits().get(LIMIT_KEY)
    if not want:
        r.reason(f"checks/limits.json has no {LIMIT_KEY}: the recorded drives' freeze is not in the limits yet")
        return c.BLOCKED, "the recorded drives are not in checks/limits.json"
    if not args.run:
        r.reason("--run names no build of the release firmware for the twin to replay the drives with")
        return c.BLOCKED, "no firmware"
    run = pathlib.Path(args.run).resolve()
    lib, record = run / "build-host" / "librb1_fil.so", run / "candidate.json"
    if not lib.is_file() or not record.is_file():
        r.reason(f"{run} has no build-host/librb1_fil.so with its candidate.json")
        return c.BLOCKED, "no firmware"
    dataset = pathlib.Path(args.dataset).resolve()
    r.input("dataset_manifest", dataset / "manifest.json")
    r.input("library", lib)
    r.input("build_record", record)
    r.input("twin_spread", SPREAD / "runs.jsonl")

    def log(line):
        with open(r.log, "a") as fh:
            fh.write(line + "\n")

    try:
        report = measure(dataset, lib, record, want, log=log)
    except (fd.Refused, fil.FilRefused) as e:
        r.reason(str(e))
        return c.BLOCKED, "not the frozen dataset, the robot's firmware, the plan's twin or a replayable drive"
    r.data["details"] = report
    for d in report["drives"]:
        for problem in d["problems"]:
            r.reason(f"episode {d['episode']}: {problem}")
    errs = [d for d in report["drives"] if "a_err_rel" in d]
    summary = (f"twin {report['twin_version']}: {sum(d['passed'] for d in report['drives'])} of "
               f"{len(report['drives'])} drives within [VP §9.3]; largest peak tilt error A (of the twin's mean) "
               f"{max((abs(d['a_err_rel']) for d in errs), default=0):.1%}; S+ {report['s_plus_m']} m, "
               f"L {report['l_m']} m, STOP-TRAVEL "
               f"{'confirmed' if report['stop_travel_confirmed'] else 'not confirmed'}")
    return (c.PASS if report["passed"] else c.FAIL), summary


def add_args(p):
    p.add_argument("--run", help="build directory of the firmware the robot ran: candidate.json and "
                                 "build-host/librb1_fil.so")
    p.add_argument("--dataset", default=str(DATASET),
                   help="the recorded drives (their manifest's SHA-256 must be that of limits.json)")


if __name__ == "__main__":
    sys.path.insert(0, str(fd.SAMPLE / "checks" / "lib"))
    import common  # noqa: E402

    sys.exit(common.main("drive-fidelity", "simulation", add_args, body))
