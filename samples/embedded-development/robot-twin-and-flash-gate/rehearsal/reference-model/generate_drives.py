#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Generates the recorded drives of [VP §9] with the reference model, as a LeRobot dataset (format v3.0), and its
answer key. Facilitators only; run once and freeze (twin/verification-plan.md §9.6). Run in the image of this folder's
Dockerfile, from the sample's directory:

    python rehearsal/reference-model/generate_drives.py --firmware <baseline build dir> --out <dataset dir> \
        --key <key.json>

<baseline build dir> holds the release firmware's candidate.json and build-host/librb1_fil.so
(rehearsal/seed-checks/make-candidates.sh). The same firmware and seed give the same files byte for byte.
"""
import argparse
import json
import pathlib
import sys

import numpy as np
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import generate  # noqa: E402
import reference as ref  # noqa: E402

SEED = 74912758                                  # [VP §9.5]: four bytes of os.urandom, drawn once and written in the
                                                 # plan before any data
DRIVE_TESTS = ref.SAMPLE / "knowledge" / "tests" / "drive-tests.yaml"
POINTS = ["DT-01", "DT-04", "DT-06", "DT-07", "DT-09", "DT-12", "DT-14", "DT-15", "DT-17", "DT-18", "DT-19",
          "DT-20"]                               # [VP §9.5]
DRIVE_COMMAND_S = 1.0                            # [VP §9.5]: the drive command 1.0 s after the release
START_ATTEMPTS = generate.START_ATTEMPTS
TASK = "Drive, then stop"

README = """# Recorded drives of RB-1 (synthetic)

> Synthetic, like RB-1: {n} drive tests produced by a reference model (build plan item 3B), standing in for
> recordings of the robot. They are not device evidence. Frozen: `manifest.json` lists every other file of this folder
> with its SHA-256, and the SHA-256 of `manifest.json` is in `twin/verification-plan.md` §9.6.

Used only to measure the twin's error on driving and stopping ([VP §9]), never to tune the twin [TR §4.3].

## Format

[LeRobot](https://huggingface.co/docs/lerobot/lerobot-dataset-v3)'s dataset format, `codebase_version` {version}, as
`../recorded-pushes/`: `meta/info.json`, `meta/stats.json`, `meta/tasks.parquet`,
`meta/episodes/chunk-000/file-000.parquet` and `data/chunk-000/file-000.parquet`, {frames} frames at {fps} fps (the
5 ms loop period), one episode per drive test, no video.

| Feature | Shape | What |
| --- | --- | --- |
| `observation.state` | 6 | The bench's measurement of the physical state: tilt (deg, positive top forward), tilt rate (deg/s), the axle's position along the floor from the release (m), left and right wheel centre speed over the floor (m/s), battery voltage (V) |
| `action` | 4 | The guard's commanded wheel speed, left and right (m/s), and torque, left and right (N·m), from the firmware's log |
| `observation.mode` | 1 | The firmware's mode (2 balancing, 3 fallen) |
| `timestamp`, `frame_index`, `episode_index`, `index`, `task_index` | 1 | LeRobot's own; time 0 is the release of the robot |

Each episode runs from the release of the robot, which a person has stood up and held until the firmware balances,
to the end of the drive test's observation (`observe_s` after the stop command). The main computer's commands, from its
own log, are in the episodes table: `rb1/drive/test` (the drive test's id), `rb1/drive/target_m_s` (signed, + is
forward), `rb1/drive/kind` (`step` or `ramp`), `rb1/drive/command_s` and `rb1/drive/stop_s` (when the `drive` and the
`stop` command were sent, from the release). The robot's own verdict on REQ-RB1-007 AC-8 and AC-9 is in the columns
`rb1/verdict/AC-8` and `rb1/verdict/AC-9`. `rb1-recording.json` names the firmware the robot ran and its calibrated
balance angle.
"""


def load_points():
    t = yaml.safe_load(DRIVE_TESTS.read_text(encoding="utf-8"))
    by_id = {p["id"]: p for p in t["points"]}
    return [by_id[i] for i in POINTS], t


def draws(rng, facts, points, tests):
    """What each drive test draws, in this order, for the points in POINTS' order."""
    out = []
    b, st, tilt = facts["BATTERY-VOLTAGE"], facts["STAND-TILT"], tests["initial_tilt_deg"]
    for p in points:
        out.append({
            "test": p["id"], "target_m_s": p["speed_m_s"] * (1 if p["direction"] == "forward" else -1),
            "kind": p["kind"], "battery_v": float(rng.uniform(b["empty_v"], b["full_v"])),
            "initial_tilt_deg": float(rng.uniform(-tilt, tilt)),
            "stand_deg": -float(rng.uniform(st["deg_min"], st["deg_max"])),
            "gyro_bias_dps": [float(v) for v in rng.uniform(-facts["IMU-GYRO"]["bias_dps"],
                                                             facts["IMU-GYRO"]["bias_dps"], 3)],
            "imu_seed": int(rng.integers(2 ** 31)), "bench_seed": int(rng.integers(2 ** 31)),
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--firmware", required=True, help="the release firmware's build directory")
    ap.add_argument("--out", required=True, help="the dataset directory to write (emptied first)")
    ap.add_argument("--key", required=True, help="the answer key to write (facilitators only)")
    ap.add_argument("--seed", type=int, help=argparse.SUPPRESS)  # the tests' own data, never the frozen set's
    a = ap.parse_args(argv)
    seed = SEED if a.seed is None else a.seed
    if seed is None:
        print("no seed: [VP §9.5] draws it before any data", file=sys.stderr)
        return 2
    facts = ref.load_facts()
    fw = ref.Firmware(a.firmware)
    if fw.record.get("name") != "baseline":
        print(f"the recordings run the release firmware (baseline), not {fw.record.get('name')}", file=sys.stderr)
        return 2
    points, tests = load_points()
    rng = np.random.default_rng(seed)
    plan = draws(rng, facts, points, tests)
    order = [int(i) for i in rng.permutation(len(plan))]  # episodes in a drawn order: the index says nothing
    episodes, key, cols = [], [], []
    for e, i in enumerate(order):
        d = plan[i]
        drive = {"target_m_s": d["target_m_s"], "kind": d["kind"], "command_s": DRIVE_COMMAND_S}
        for attempt in range(1, START_ATTEMPTS + 1):
            try:
                frames, verdict, truth = ref.run_drive(
                    fw, facts, drive, np.random.default_rng(d["imu_seed"]), np.random.default_rng(d["bench_seed"]),
                    d["battery_v"], d["initial_tilt_deg"], d["stand_deg"], d["gyro_bias_dps"], tests["observe_s"])
                break
            except RuntimeError as err:
                # As for the pushes (generate.py): no drive happened, nothing is recorded; the robot goes on its
                # stand again at a lean drawn from a generator of its own, and every attempt is in the answer key.
                if not str(err).startswith("the firmware did not start balancing") or attempt == START_ATTEMPTS:
                    raise
                st = facts["STAND-TILT"]
                d.setdefault("failed_starts", []).append({"stand_deg": d["stand_deg"], "error": str(err)})
                d["stand_deg"] = -float(np.random.default_rng([seed, i, attempt]).uniform(st["deg_min"],
                                                                                          st["deg_max"]))
        episodes.append((frames, verdict))
        cols.append({"rb1/drive/test": d["test"], "rb1/drive/target_m_s": d["target_m_s"], "rb1/drive/kind": d["kind"],
                     "rb1/drive/command_s": truth["drive_command_s"], "rb1/drive/stop_s": truth["stop_command_s"]})
        key.append(dict(d, episode_index=e, truth=truth, verdict=verdict))
        print(f"episode {e}: {d['test']} {d['target_m_s']:+.2f} m/s {d['kind']}; peak {truth['tilt_peak_deg']:.2f} "
              f"deg, stop travel {truth['stop_travel_m']}, stable {truth['stable_after_stop_s']}, "
              f"{' '.join(k for k, ok in verdict.items() if not ok) or 'AC-8 and AC-9 met'}")
    out = pathlib.Path(a.out)
    for p in sorted(out.rglob("*"), reverse=True) if out.exists() else []:
        p.unlink() if p.is_file() else p.rmdir()
    sidecar = {
        "what": "Synthetic recordings of RB-1 drive tests from the reference model (rehearsal/reference-model), "
                "standing in for recordings of the robot. Not device evidence.",
        "frames": "One frame per 5 ms loop cycle from the release of the robot (timestamp 0) to observe_s after the "
                  "stop command.",
        "drive": "The main computer's commands, from its log, per episode in meta/episodes (rb1/drive/...): the drive "
                 "test, the signed target (m/s, + forward), step or ramp, and when the drive and the stop command were "
                 "sent (s from the release).",
        "verdict": "The robot's own verdict on REQ-RB1-007 AC-8 and AC-9, in meta/episodes (rb1/verdict/AC-n).",
        "not_recorded": "The IMU's bias and noise.",
    }
    digest = generate.write_dataset(out, episodes, fw.record, readme=README, task=TASK, sidecar=sidecar,
                                    episode_columns=cols)
    pathlib.Path(a.key).write_text(json.dumps({
        "generator": ref.version(), "seed": seed, "firmware": fw.record, "lib_sha256": fw.lib_sha256,
        "manifest_sha256": digest, "bench_noise": ref.BENCH_NOISE, "drives": key}, indent=1) + "\n")
    print(f"manifest.json sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
