# Recorded pushes of RB-1 (synthetic)

> Synthetic, like RB-1: 12 pushes produced by a reference model (build plan item 3B), standing in for recordings of
> the robot. They are not device evidence. Frozen: `manifest.json` lists every other file of this folder with its
> SHA-256, and the SHA-256 of `manifest.json` is in `twin/verification-plan.md` §7 and `checks/limits.json`.

Used only to measure the twin's error (`checks/fidelity.sh`, [VP §3 to §5]), never to tune the twin [TR §4.3].

## Format

[LeRobot](https://huggingface.co/docs/lerobot/lerobot-dataset-v3)'s dataset format, `codebase_version` v3.0
(the format of lerobot 0.4.0 and later; checked against lerobot 0.7.0's `lerobot.datasets` on 2026-12-10): `meta/info.json`,
`meta/stats.json`, `meta/tasks.parquet`, `meta/episodes/chunk-000/file-000.parquet` and
`data/chunk-000/file-000.parquet`, 12054 frames at 200 fps (the 5 ms loop period), one episode per push, no video.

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
