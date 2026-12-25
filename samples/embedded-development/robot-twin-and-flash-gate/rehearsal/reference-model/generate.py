#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Generates the recorded pushes of [VP §6] with the reference model, as a LeRobot dataset (format v3.0), and its
answer key. Facilitators only; run once and freeze (twin/verification-plan.md §7). Run in the image of this folder's
Dockerfile, from the sample's directory:

    python rehearsal/reference-model/generate.py --firmware <baseline build dir> --out <dataset dir> --key <key.json>

<baseline build dir> holds the release firmware's candidate.json and build-host/librb1_fil.so
(rehearsal/seed-checks/make-candidates.sh). The same firmware and seed give the same files byte for byte.
"""
import argparse
import hashlib
import json
import pathlib
import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import reference as ref  # noqa: E402

SEED = 3426524002                                # the final validation set's seed: four bytes of os.urandom, drawn
                                                 # once and written in the plan before any data [VP §8]
START_ATTEMPTS = 3                               # design choice: tries to start one push
LEVELS = [0.35, 0.40, 0.45, 0.50, 0.55, 0.60]    # [VP §6]: PUSH-RATED's range in steps of 0.05 N*s
DIRECTIONS = {"front": -1.0, "back": 1.0}        # "from the front" pushes toward -x, as in the twin [VP §6]
JITTER_N_S, DURATION_S, POINT_M, ONSET_S = 0.010, (0.040, 0.060), 0.005, (0.8, 1.2)
OBSERVE_S = 4.0                                  # observe_s of the push tests
FPS = 200                                        # LOOP-PERIOD, 5 ms
CODEBASE_VERSION = "v3.0"                        # LeRobot's dataset format (lerobot 0.7.0)
TASK = "Balance after a push"
STATE = ["tilt_deg", "tilt_rate_dps", "axle_x_m", "wheel_l_m_s", "wheel_r_m_s", "battery_v"]
ACTION = ["wheel_cmd_l_m_s", "wheel_cmd_r_m_s", "torque_cmd_l_n_m", "torque_cmd_r_n_m"]
QUANTILES = [0.01, 0.10, 0.50, 0.90, 0.99]

README = """# Recorded pushes of RB-1 (synthetic)

> Synthetic, like RB-1: {n} pushes produced by a reference model (build plan item 3B), standing in for recordings of
> the robot. They are not device evidence. Frozen: `manifest.json` lists every other file of this folder with its
> SHA-256, and the SHA-256 of `manifest.json` is in `twin/verification-plan.md` §7 and `checks/limits.json`.

Used only to measure the twin's error (`checks/fidelity.sh`, [VP §3 to §5]), never to tune the twin [TR §4.3].

## Format

[LeRobot](https://huggingface.co/docs/lerobot/lerobot-dataset-v3)'s dataset format, `codebase_version` {version}
(the format of lerobot 0.4.0 and later; checked against lerobot 0.7.0's `lerobot.datasets` on 2026-12-10): `meta/info.json`,
`meta/stats.json`, `meta/tasks.parquet`, `meta/episodes/chunk-000/file-000.parquet` and
`data/chunk-000/file-000.parquet`, {frames} frames at {fps} fps (the 5 ms loop period), one episode per push, no video.

| Feature | Shape | What |
| --- | --- | --- |
| `observation.state` | 6 | The bench's measurement of the physical state: tilt (deg, positive top forward), tilt rate (deg/s), the axle's position along the floor from the release (m), left and right wheel centre speed over the floor (m/s), battery voltage (V) |
| `action` | 4 | The guard's commanded wheel speed, left and right (m/s), and torque, left and right (N·m), from the firmware's log |
| `observation.mode` | 1 | The firmware's mode (2 balancing, 3 fallen) |
| `timestamp`, `frame_index`, `episode_index`, `index`, `task_index` | 1 | LeRobot's own; time 0 is the release of the robot |

Each episode runs from the release of the robot, which a person has stood up and held until the firmware balances,
to 4.0 s after the push. The robot's own verdict on REQ-RB1-007 AC-1 to AC-5 is in the episodes table, as the columns
`rb1/verdict/AC-1` to `rb1/verdict/AC-5`, columns this dataset adds to LeRobot's. `rb1-recording.json` names the
firmware the robot ran and its calibrated balance angle.

**Not recorded:** the push's impulse, force, duration, point and direction. `twin/fidelity/` estimates the push from the
start of each trace ([VP §4]).

**Direction:** "from the front" is a force toward −x, as in the twin, until the requirement says which way "front"
pushes.
"""


def draws(rng, facts):
    """What each push draws, in this order, for the levels from low to high, front then back."""
    out = []
    b = facts["BATTERY-VOLTAGE"]
    st = facts["STAND-TILT"]
    for level in LEVELS:
        for direction, sign in DIRECTIONS.items():
            out.append({
                "level_n_s": level, "direction": direction,
                "impulse_n_s": sign * (level + float(rng.uniform(-JITTER_N_S, JITTER_N_S))),
                "duration_s": float(rng.uniform(*DURATION_S)), "point_offset_m": float(rng.uniform(-POINT_M, POINT_M)),
                "onset_s": float(rng.uniform(*ONSET_S)), "battery_v": float(rng.uniform(b["empty_v"], b["full_v"])),
                "initial_tilt_deg": float(rng.uniform(-0.5, 0.5)),
                "stand_deg": -float(rng.uniform(st["deg_min"], st["deg_max"])),
                "gyro_bias_dps": [float(v) for v in rng.uniform(-facts["IMU-GYRO"]["bias_dps"],
                                                                 facts["IMU-GYRO"]["bias_dps"], 3)],
                "imu_seed": int(rng.integers(2 ** 31)), "bench_seed": int(rng.integers(2 ** 31)),
            })
    return out


def push_of(d, robot_model):
    """The push as the reference model applies it: on the 0.5 ms step grid, a constant force whose impulse is exact."""
    dt = robot_model.opt.timestep
    n = max(1, round(d["duration_s"] / dt))
    com = robot_model.body_ipos[robot_model.body("body").id]
    return {"start_s": round(d["onset_s"] / dt) * dt, "duration_s": n * dt, "force_n": d["impulse_n_s"] / (n * dt),
            "point_local": np.array([com[0], com[1], com[2] + 0.060 + d["point_offset_m"]])}


def stats(values):
    """LeRobot's per-feature statistics (compute_stats.get_feature_stats), exact quantiles."""
    a = np.asarray(values, dtype=np.float64)
    if a.ndim == 1:
        a = a[:, None]
    s = {"min": a.min(0), "max": a.max(0), "mean": a.mean(0), "std": a.std(0), "count": np.array([len(a)])}
    for q in QUANTILES:
        s[f"q{int(q * 100):02d}"] = np.quantile(a, q, axis=0)
    return {k: v.tolist() for k, v in s.items()}


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def write_dataset(out, episodes, firmware_record, readme=README, task=TASK, sidecar=None, episode_columns=None):
    """Writes the LeRobot dataset and its manifest; returns the manifest's SHA-256. The recorded drives
    (generate_drives.py) give their own README, task, side-file entries and per-episode columns."""
    out.mkdir(parents=True, exist_ok=True)
    rows = {k: [] for k in ("observation.state", "action", "observation.mode", "timestamp", "frame_index",
                            "episode_index", "index", "task_index")}
    ep_meta = []
    index = 0
    for e, (frames, verdict) in enumerate(episodes):
        start = index
        for i, fr in enumerate(frames):
            rows["observation.state"].append([fr["tilt"], fr["rate"], fr["x"], fr["vl"], fr["vr"], fr["battery_v"]])
            rows["action"].append(fr["cmd"])
            rows["observation.mode"].append(fr["mode"])
            rows["timestamp"].append(i / FPS)
            rows["frame_index"].append(i)
            rows["episode_index"].append(e)
            rows["index"].append(index)
            rows["task_index"].append(0)
            index += 1
        ep_meta.append((start, index, verdict))
    f32, i64 = pa.float32(), pa.int64()
    schema = pa.schema([("observation.state", pa.list_(f32, len(STATE))), ("action", pa.list_(f32, len(ACTION))),
                        ("observation.mode", i64), ("timestamp", f32), ("frame_index", i64), ("episode_index", i64),
                        ("index", i64), ("task_index", i64)])
    data = out / "data" / "chunk-000" / "file-000.parquet"
    data.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pydict(rows, schema=schema), data, compression="snappy", use_dictionary=True)

    features = {
        "observation.state": {"dtype": "float32", "shape": [len(STATE)], "names": STATE},
        "action": {"dtype": "float32", "shape": [len(ACTION)], "names": ACTION},
        "observation.mode": {"dtype": "int64", "shape": [1], "names": None},
        "timestamp": {"dtype": "float32", "shape": [1], "names": None},
        "frame_index": {"dtype": "int64", "shape": [1], "names": None},
        "episode_index": {"dtype": "int64", "shape": [1], "names": None},
        "index": {"dtype": "int64", "shape": [1], "names": None},
        "task_index": {"dtype": "int64", "shape": [1], "names": None},
    }
    info = {"codebase_version": CODEBASE_VERSION, "fps": FPS, "features": features, "total_episodes": len(episodes),
            "total_frames": index, "total_tasks": 1, "chunks_size": 1000, "data_files_size_in_mb": 100,
            "video_files_size_in_mb": 200, "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
            "video_path": None, "robot_type": "rb1", "splits": {"train": f"0:{len(episodes)}"}}
    (out / "meta").mkdir(exist_ok=True)
    (out / "meta" / "info.json").write_text(json.dumps(info, indent=4) + "\n")
    all_stats = {k: stats(v) for k, v in rows.items()}
    (out / "meta" / "stats.json").write_text(json.dumps(all_stats, indent=4) + "\n")
    pd.DataFrame({"task_index": [0]}, index=pd.Index([task], name="task")).to_parquet(out / "meta" / "tasks.parquet")

    cols = {k: [] for k in ("episode_index", "tasks", "length", "data/chunk_index", "data/file_index",
                            "dataset_from_index", "dataset_to_index", "meta/episodes/chunk_index",
                            "meta/episodes/file_index")}
    for e, (a, b, verdict) in enumerate(ep_meta):
        for k, v in (("episode_index", e), ("tasks", [task]), ("length", b - a), ("data/chunk_index", 0),
                     ("data/file_index", 0), ("dataset_from_index", a), ("dataset_to_index", b),
                     ("meta/episodes/chunk_index", 0), ("meta/episodes/file_index", 0)):
            cols[k].append(v)
        for feat, vals in rows.items():
            for s, v in stats(vals[a:b]).items():
                cols.setdefault(f"stats/{feat}/{s}", []).append(v)
        for ac, ok in verdict.items():
            cols.setdefault(f"rb1/verdict/{ac}", []).append(bool(ok))
        for k, v in (episode_columns[e] if episode_columns else {}).items():
            cols.setdefault(k, []).append(v)
    ep_path = out / "meta" / "episodes" / "chunk-000" / "file-000.parquet"
    ep_path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pydict(cols), ep_path, compression="snappy", use_dictionary=True)

    sidecar_all = {
        "what": "Synthetic recordings of RB-1 pushes from the reference model (rehearsal/reference-model), standing in "
                "for recordings of the robot. Not device evidence.",
        "frames": "One frame per 5 ms loop cycle from the release of the robot (timestamp 0) to 4.0 s after the push.",
        "observation.state": "The bench's measurement of the physical state: tilt and its rate (deg, deg/s, positive "
                             "top forward), the axle's position along the floor from where it was released (m), each "
                             "wheel centre's speed over the floor (m/s), and the battery voltage (V).",
        "action": "The guard's commanded wheel speeds (m/s) and torques (N*m), from the firmware's log.",
        "observation.mode": "The firmware's mode (rb1_fil.h: 2 balancing, 3 fallen).",
        "verdict": "The robot's own verdict on REQ-RB1-007 AC-1 to AC-5, in meta/episodes (rb1/verdict/AC-n).",
        "not_recorded": "The push's impulse, force, duration, point and direction.",
        "calibration": {"balance_angle_deg": 1.7},
        "firmware": {"name": firmware_record["name"], "source_commit": firmware_record["source_commit"],
                     "rb1_fw.bin_sha256": firmware_record["sha256"]["build-cm3/rb1_fw.bin"],
                     "kat_crc": firmware_record["kat_crc"]},
    }
    sidecar_all.update(sidecar or {})
    (out / "rb1-recording.json").write_text(json.dumps(sidecar_all, indent=2) + "\n")
    (out / "README.md").write_text(readme.format(n=len(episodes), frames=index, fps=FPS, version=CODEBASE_VERSION))
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "manifest.json")
    manifest = {"files": {p.relative_to(out).as_posix(): sha256(p) for p in files}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return sha256(out / "manifest.json")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--firmware", required=True, help="the release firmware's build directory")
    ap.add_argument("--out", required=True, help="the dataset directory to write (emptied first)")
    ap.add_argument("--key", required=True, help="the answer key to write (facilitators only)")
    a = ap.parse_args(argv)
    facts = ref.load_facts()
    fw = ref.Firmware(a.firmware)
    if fw.record.get("name") != "baseline":
        print(f"the recordings run the release firmware (baseline), not {fw.record.get('name')}", file=sys.stderr)
        return 2
    rng = np.random.default_rng(SEED)
    plan = draws(rng, facts)
    order = [int(i) for i in rng.permutation(len(plan))]  # episodes in a drawn order: the index says nothing
    model = ref.Robot(facts).m
    episodes, key = [], []
    for e, i in enumerate(order):
        d = plan[i]
        push = push_of(d, model)
        for attempt in range(1, START_ATTEMPTS + 1):
            try:
                frames, verdict, truth = ref.run_push(
                    fw, facts, push, np.random.default_rng(d["imu_seed"]), np.random.default_rng(d["bench_seed"]),
                    d["battery_v"], d["initial_tilt_deg"], d["stand_deg"], d["gyro_bias_dps"], OBSERVE_S)
                break
            except RuntimeError as err:
                # The firmware did not start balancing: no push happened, nothing is recorded. The person puts the
                # robot on its stand again, at a lean drawn anew (from a generator of its own, so no other draw
                # moves), and tries again. Every attempt is in the answer key.
                if not str(err).startswith("the firmware did not start balancing") or attempt == START_ATTEMPTS:
                    raise
                st = facts["STAND-TILT"]
                d.setdefault("failed_starts", []).append({"stand_deg": d["stand_deg"], "error": str(err)})
                d["stand_deg"] = -float(np.random.default_rng([SEED, i, attempt]).uniform(st["deg_min"], st["deg_max"]))
        episodes.append((frames, verdict))
        key.append(dict(d, episode_index=e, applied={k: push[k] for k in ("start_s", "duration_s", "force_n")},
                        truth=truth, verdict=verdict))
        print(f"episode {e}: {d['direction']:5s} {d['impulse_n_s']:+.4f} N*s, {push['duration_s'] * 1000:.1f} ms at "
              f"{push['start_s']:.4f} s; peak {truth['peak_tilt_dev_deg']:.2f} deg, travel {truth['travel_m']:.3f} m, "
              f"stable {truth['stable_s']}, {' '.join(k for k, ok in verdict.items() if not ok) or 'all ACs met'}")
    out = pathlib.Path(a.out)
    for p in sorted(out.rglob("*"), reverse=True) if out.exists() else []:
        p.unlink() if p.is_file() else p.rmdir()
    digest = write_dataset(out, episodes, fw.record)
    pathlib.Path(a.key).write_text(json.dumps({
        "generator": ref.version(), "seed": SEED, "firmware": fw.record, "lib_sha256": fw.lib_sha256,
        "manifest_sha256": digest, "effects": {"static_friction_n_m": float(model.dof_frictionloss[6]),
                                               "deadband_duty": 1 - ref.deadband(32768, facts),
                                               "imu_latency_s": ref.IMU_LATENCY_S},
        "bench_noise": ref.BENCH_NOISE, "pushes": key}, indent=1) + "\n")
    print(f"manifest.json sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
