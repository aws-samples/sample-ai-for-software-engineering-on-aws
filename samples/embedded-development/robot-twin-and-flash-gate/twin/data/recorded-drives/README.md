# Recorded drives of RB-1 (synthetic)

> Synthetic, like RB-1: 12 drive tests produced by a reference model (build plan item 3B), standing in for
> recordings of the robot. They are not device evidence. Frozen: `manifest.json` lists every other file of this folder
> with its SHA-256, and the SHA-256 of `manifest.json` is in `twin/verification-plan.md` §9.6.

Used only to measure the twin's error on driving and stopping ([VP §9]), never to tune the twin [TR §4.3].

## Format

[LeRobot](https://huggingface.co/docs/lerobot/lerobot-dataset-v3)'s dataset format, `codebase_version` v3.0, as
`../recorded-pushes/`: `meta/info.json`, `meta/stats.json`, `meta/tasks.parquet`,
`meta/episodes/chunk-000/file-000.parquet` and `data/chunk-000/file-000.parquet`, 28812 frames at 200 fps (the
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
