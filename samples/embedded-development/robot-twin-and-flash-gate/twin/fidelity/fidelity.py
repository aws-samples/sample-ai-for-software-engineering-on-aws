# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The twin's error on the recorded pushes, as twin/verification-plan.md [VP] §3 to §5 define it.

- read_dataset: the frozen LeRobot dataset of twin/data/recorded-pushes, refused unless every file has the SHA-256 its
  manifest gives and the manifest has the SHA-256 the caller expects (checks/limits.json);
- estimate_push: the push from the start of a trace, by [VP §4]'s method `push-from-trace v1`, from the fact entries
  and the trace only (no twin);
- recorded_metrics: peak tilt and time to recover from a trace [VP §3];
- replay: the twin's push test (twin/harness/push.py) with the estimated push and the recording's initial tilt and
  battery voltage, over the replay seeds [VP §4];
- compare: T1 to T3 of [VP §5] for every push, and the impulse-equivalent error J_err.

checks/fidelity.sh calls measure(); the twin server (build plan item 6) is to call the same.
"""
import contextlib
import hashlib
import json
import math
import pathlib
import sys

import numpy as np
import pyarrow.parquet as pq
import yaml

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[1]
FACTS_DIR = SAMPLE / "knowledge" / "facts"
DATASET = SAMPLE / "twin" / "data" / "recorded-pushes"
G = 9.81
METHOD = "push-from-trace v1"
STATE = ["tilt_deg", "tilt_rate_dps", "axle_x_m", "wheel_l_m_s", "wheel_r_m_s", "battery_v"]
ACS = ["AC-1", "AC-2", "AC-3", "AC-4", "AC-5"]

# [VP §4], the method's fixed settings.
NOISE_WINDOW_S = (0.2, 0.6)   # step 4
DETECT_SIGMA, DETECT_MIN_N_M = 8.0, 0.3  # step 5
WINDOW_S = (0.020, 0.150)     # step 6: before and after the detection
MARGIN_FRAMES = 2             # step 7
PUSH_ABOVE_COM_M = 0.060      # PUSH-POINT, checked against the fact entry
MAX_DURATION_S, MIN_IMPULSE_N_S = 0.100, 0.1


class Refused(Exception):
    """The dataset or the firmware is not the frozen one: the fidelity cannot be judged (BLOCKED)."""


class NoEstimate(Exception):
    """[VP §4]'s method finds no push it can estimate in a trace (BLOCKED)."""


def load_facts(facts_dir=FACTS_DIR):
    out = {}
    for path in sorted(pathlib.Path(facts_dir).glob("*.yaml")):
        for f in yaml.safe_load(path.read_text(encoding="utf-8"))["facts"]:
            out[f["id"]] = f.get("values") or {}
    return out


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


# ------------------------------------------------------------------------------------------------------- dataset

def read_dataset(root, manifest_sha256, acs=ACS, columns=()):
    """The episodes of the frozen dataset: [{index, t, state columns, verdict}], and its side file. Refused if the
    manifest is not the frozen one, a file differs from it, a file is missing or one is not listed. acs are the
    criteria of the verdict columns and columns the episodes table's own columns to add (the recorded drives')."""
    root = pathlib.Path(root)
    man = root / "manifest.json"
    if not man.is_file():
        raise Refused(f"no manifest.json in {root}")
    if sha256(man) != manifest_sha256:
        raise Refused(f"manifest.json has SHA-256 {sha256(man)}, the frozen dataset {manifest_sha256}")
    listed = json.loads(man.read_text())["files"]
    present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {"manifest.json"}
    for name in sorted(present ^ set(listed)):
        raise Refused(f"{name} is {'not listed in' if name in present else 'missing from'} the dataset's manifest")
    for name, digest in listed.items():
        if sha256(root / name) != digest:
            raise Refused(f"{name} differs from the dataset's manifest")
    info = json.loads((root / "meta" / "info.json").read_text())
    if info.get("codebase_version") != "v3.0" or info["features"]["observation.state"]["names"] != STATE:
        raise Refused("the dataset is not LeRobot v3.0 with this check's observation.state")
    side = json.loads((root / "rb1-recording.json").read_text())
    data = pq.read_table(root / "data" / "chunk-000" / "file-000.parquet").to_pydict()
    eps = pq.read_table(root / "meta" / "episodes" / "chunk-000" / "file-000.parquet").to_pydict()
    state = np.asarray(data["observation.state"], dtype=float)
    out = []
    for i, e in enumerate(eps["episode_index"]):
        a, b = eps["dataset_from_index"][i], eps["dataset_to_index"][i]
        ep = {"index": e, "t": np.asarray(data["timestamp"][a:b], dtype=float),
              "verdict": {ac: bool(eps[f"rb1/verdict/{ac}"][i]) for ac in acs}}
        ep.update({col: eps[col][i] for col in columns})
        for j, name in enumerate(STATE):
            ep[name] = state[a:b, j]
        out.append(ep)
    return out, side, info


# ------------------------------------------------------------------------------------------------------- [VP §4]

def angular_momentum(ep, beta_deg, f):
    """Step 1 and 2: L about the floor point below the axle at the first frame, and gravity's moment G."""
    m_b, m_w = f["MASS-BODY"]["kg"], f["MASS-WHEEL"]["kg"]
    r, l, i_a = f["WHEEL-RADIUS"]["m"], f["COM-HEIGHT"]["m"], f["BODY-INERTIA"]["kg_m2"]
    i_w = m_w * r * r / 2  # a uniform disc, the firmware's and the twin's assumption
    phi = np.radians(ep["tilt_deg"] - beta_deg)
    dphi = np.radians(ep["tilt_rate_dps"])
    v = (ep["wheel_l_m_s"] + ep["wheel_r_m_s"]) / 2
    x = ep["axle_x_m"] - ep["axle_x_m"][0]
    c, s = np.cos(phi), np.sin(phi)
    L = ((i_a - m_b * l * l) * dphi + m_b * ((r + l * c) * (v + l * c * dphi) + (x + l * s) * l * s * dphi)
         + 2 * m_w * r * v + 2 * i_w * v / r)
    return L, m_b * G * l * s


def estimate_push(ep, beta_deg, f):
    """[VP §4] `push-from-trace v1`: the push's start, duration and signed impulse (+ is a force toward +x)."""
    if not math.isclose(f["PUSH-POINT"]["m_above_com"], PUSH_ABOVE_COM_M):
        raise ValueError("PUSH-POINT is not the plan's 0.060 m above the centre of mass")
    dt = f["LOOP-PERIOD"]["ms"] / 1000
    t = ep["t"]
    L, gm = angular_momentum(ep, beta_deg, f)
    res = np.full(len(t), np.nan)
    res[1:-1] = (L[2:] - L[:-2]) / (2 * dt) - gm[1:-1]                          # step 3
    quiet = (t >= NOISE_WINDOW_S[0]) & (t <= NOISE_WINDOW_S[1])
    sigma = 1.4826 * np.median(np.abs(res[quiet] - np.median(res[quiet])))      # step 4
    thr = max(DETECT_SIGMA * sigma, DETECT_MIN_N_M)
    if np.any(np.abs(res[quiet]) > thr):
        raise NoEstimate("a push within the noise window (0.2 to 0.6 s after the release)")
    hits = np.nonzero((t >= NOISE_WINDOW_S[1]) & (np.abs(np.nan_to_num(res)) > thr))[0]
    if not len(hits):                                                             # step 5
        raise NoEstimate("no push found")
    k = hits[0]
    lo, hi = k - round(WINDOW_S[0] / dt), min(len(t) - 2, k + round(WINDOW_S[1] / dt))
    w = np.abs(res[lo:hi + 1])
    above = np.nonzero(w >= w.max() / 2)[0] + lo                                 # step 6
    ks, ke = int(above[0]), int(above[-1])
    duration = (ke - ks + 1) * dt
    # Each frame stands for the half cycle either side of its time: the push starts half a cycle before ks.
    start = t[ks] - dt / 2
    a, b = ks - MARGIN_FRAMES, ke + MARGIN_FRAMES                                # step 7
    h = L[b] - L[a] - np.trapezoid(gm[a:b + 1], dx=dt)
    phi = math.radians(ep["tilt_deg"][ks] - beta_deg)
    z = f["WHEEL-RADIUS"]["m"] + f["COM-HEIGHT"]["m"] * math.cos(phi) + \
        PUSH_ABOVE_COM_M * math.cos(math.radians(ep["tilt_deg"][ks]))           # step 8
    j = float(h / z)
    if duration > MAX_DURATION_S + 1e-9:
        raise NoEstimate(f"the push lasts {duration * 1000:.0f} ms, more than the method allows")
    if abs(j) < MIN_IMPULSE_N_S:
        raise NoEstimate(f"the push's impulse {j:.3f} N*s is below {MIN_IMPULSE_N_S} N*s")
    return {"method": METHOD, "start_s": round(float(start), 4), "duration_s": round(duration, 4),
            "impulse_n_s": round(j, 5), "direction": "front" if j < 0 else "back",
            "noise_n_m": round(float(sigma), 5)}


def recorded_metrics(ep, push, beta_deg, f):
    """[VP §3] peak tilt (deg from the balance angle, from the push's start) and time to recover (s from its end to the
    start of the first STABLE-DEF hold, None if none starts), from the trace."""
    dt = f["LOOP-PERIOD"]["ms"] / 1000
    st = f["STABLE-DEF"]
    t, dev = ep["t"], np.abs(ep["tilt_deg"] - beta_deg)
    peak = float(dev[t >= push["start_s"]].max())
    end = push["start_s"] + push["duration_s"]
    ok = (dev < st["deg"]) & (np.maximum(np.abs(ep["wheel_l_m_s"]), np.abs(ep["wheel_r_m_s"])) < st["m_s"])
    need, run, stable = round(st["hold_s"] / dt), 0, None
    for i in np.nonzero(t >= end)[0]:
        run = run + 1 if ok[i] else 0
        if run >= need:
            stable = float(t[i - need + 1] - end)
            break
    return {"peak_tilt_dev_deg": round(peak, 3), "stable_s": None if stable is None else round(stable, 3)}


# ------------------------------------------------------------------------------------------------------- replay

def _twin_modules():
    sys.path.insert(0, str(SAMPLE / "twin" / "harness"))
    import fil
    import push as push_mod
    return fil, push_mod


@contextlib.contextmanager
def recording_conditions(push_mod, tilt0_deg, battery_v):
    """The twin's push test with the recording's initial tilt and battery voltage in place of the seed's; the seed
    still draws the IMU's bias and noise (push.draw's order is kept)."""
    original = push_mod.draw

    def draw(seed, facts, tests):
        imu, _, _ = original(seed, facts, tests)
        return imu, tilt0_deg, battery_v

    push_mod.draw = draw
    try:
        yield
    finally:
        push_mod.draw = original


def twin(lib, record):
    """The twin with this firmware build, refused (fil.FilRefused) unless the library is its recorded build."""
    _, push_mod = _twin_modules()
    return push_mod.Twin(lib, record)


def replay(tw, push, tilt0_deg, battery_v, seeds):
    _, push_mod = _twin_modules()
    out = []
    with recording_conditions(push_mod, tilt0_deg, battery_v):
        for s in seeds:
            r, _ = tw.run(abs(push["impulse_n_s"]), push["direction"], s, trace=False)
            out.append(r)
    return out


# ------------------------------------------------------------------------------------------------------- [VP §5]

def compare(rec, verdict, runs, lim, f):
    """T1 to T3 for one push: rec the recorded metrics, verdict the recording's, runs the twin's replays."""
    rel, tol = lim["fidelity_peak_tilt_rel"], lim["fidelity_recovery_s"]
    problems, guarded = [], []
    started = all(r["started"] for r in runs)
    if not started:
        return {"passed": False, "problems": ["the twin's replay did not start balancing"], "guard_band": []}
    peaks = [r["peak_tilt_dev_deg"] for r in runs]
    stables = [r["stable_s"] for r in runs]
    peak_twin = float(np.mean(peaks))
    peak_err = peak_twin - rec["peak_tilt_dev_deg"]
    if abs(peak_err) > rel * rec["peak_tilt_dev_deg"]:
        problems.append(f"T1 peak tilt: twin {peak_twin:.2f} deg, recorded {rec['peak_tilt_dev_deg']:.2f} deg "
                        f"({peak_err / rec['peak_tilt_dev_deg']:+.1%}, allowed {rel:.0%})")
    if rec["stable_s"] is None and all(s is None for s in stables):
        stable_twin, stable_err = None, 0.0
    elif rec["stable_s"] is None or any(s is None for s in stables):
        stable_twin, stable_err = None, None
        problems.append(f"T2 time to recover: recorded {rec['stable_s']}, twin {stables}")
    else:
        stable_twin = float(np.mean(stables))
        stable_err = stable_twin - rec["stable_s"]
        if abs(stable_err) > tol:
            problems.append(f"T2 time to recover: twin {stable_twin:.3f} s, recorded {rec['stable_s']:.3f} s "
                            f"({stable_err:+.3f} s, allowed {tol} s)")
    band = {"AC-1": abs(rec["peak_tilt_dev_deg"] - f["FALL-DEF"]["deg"]) <= rel * f["FALL-DEF"]["deg"],
            "AC-5": rec["stable_s"] is not None and abs(rec["stable_s"] - f["STABLE-DEF"]["within_s"]) <= tol}
    checked = sum(1 for ac in ACS if not band.get(ac))
    for ac in ACS:
        twin_says = {r["acs"][ac] for r in runs}
        if twin_says == {verdict[ac]}:
            continue
        if band.get(ac):
            guarded.append(f"{ac}: recorded {verdict[ac]}, twin {sorted(twin_says)}, within the guard band")
            continue
        problems.append(f"T3 {ac}: recorded {'met' if verdict[ac] else 'not met'}, twin "
                        f"{'/'.join('met' if v else 'not met' for v in sorted(twin_says))} over the replay seeds")
    return {"passed": not problems, "problems": problems, "guard_band": guarded, "verdicts_checked": checked,
            "peak_twin_deg": round(peak_twin, 3), "peak_err_deg": round(peak_err, 3),
            "peak_err_rel": round(peak_err / rec["peak_tilt_dev_deg"], 4),
            "stable_twin_s": None if stable_twin is None else round(stable_twin, 3),
            "stable_err_s": None if stable_err is None else round(stable_err, 3),
            "twin_verdicts": {ac: sorted({r["acs"][ac] for r in runs}) for ac in ACS}}


def measure(dataset, lib, record, lim, facts=None, log=print):
    """The whole of [VP §3 to §5]: returns a report; raises Refused or NoEstimate when it cannot judge."""
    f = facts or load_facts()
    episodes, side, _ = read_dataset(dataset, lim["fidelity_dataset_manifest_sha256"])
    rec_fw = json.loads(pathlib.Path(record).read_text())
    want = side["firmware"]
    if (rec_fw.get("source_commit"), rec_fw.get("sha256", {}).get("build-cm3/rb1_fw.bin")) != \
            (want["source_commit"], want["rb1_fw.bin_sha256"]):
        raise Refused(f"the build is {rec_fw.get('name')} of {rec_fw.get('source_commit')}, the robot ran "
                      f"{want['name']} of {want['source_commit']} (rb1_fw.bin {want['rb1_fw.bin_sha256'][:12]})")
    tw = twin(lib, record)
    beta = side["calibration"]["balance_angle_deg"]
    seeds = lim["fidelity_replay_seeds"]
    pushes = []
    for ep in episodes:
        est = estimate_push(ep, beta, f)
        rec = recorded_metrics(ep, est, beta, f)
        runs = replay(tw, est, float(ep["tilt_deg"][0] - tw.plant.balance_angle_deg), float(ep["battery_v"][0]),
                      seeds)
        cmp = compare(rec, ep["verdict"], runs, lim, f)
        j_err = abs(est["impulse_n_s"]) * -cmp.get("peak_err_deg", 0.0) / cmp["peak_twin_deg"] \
            if "peak_twin_deg" in cmp else None
        p = {"episode": ep["index"], "estimate": est, "recorded": rec, "recorded_verdict": ep["verdict"], **cmp,
             "j_err_n_s": None if j_err is None else round(j_err, 4)}
        pushes.append(p)
        log(f"episode {ep['index']:2d}: {est['direction']:5s} {abs(est['impulse_n_s']):.3f} N*s "
            f"{est['duration_s'] * 1000:.0f} ms; peak {rec['peak_tilt_dev_deg']:.2f} vs {cmp.get('peak_twin_deg')} "
            f"deg; stable {rec['stable_s']} vs {cmp.get('stable_twin_s')} s; "
            f"{'ok' if cmp['passed'] else '; '.join(cmp['problems'])}")
    errs = [p["j_err_n_s"] for p in pushes if p["j_err_n_s"] is not None]
    return {"twin_version": tw.version, "method": METHOD, "dataset_manifest_sha256": lim[
        "fidelity_dataset_manifest_sha256"], "firmware": want, "lib_sha256": tw.fw.sha256, "replay_seeds": seeds,
        "pushes": pushes, "passed": all(p["passed"] for p in pushes),
        "max_peak_err_rel": max(abs(p.get("peak_err_rel", 0)) for p in pushes),
        "max_stable_err_s": max((abs(p["stable_err_s"]) for p in pushes if p.get("stable_err_s") is not None),
                                default=None),
        "max_j_err_n_s": max(errs) if errs else None, "verdicts_checked": sum(p.get("verdicts_checked", 0)
                                                                              for p in pushes),
        "guard_band": [f"episode {p['episode']}: {g}" for p in pushes for g in p.get("guard_band", [])]}
