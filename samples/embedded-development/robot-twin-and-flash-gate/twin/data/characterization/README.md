# Stand characterisation of RB-1's wheels

The recordings the twin's wheel friction is identified from (`../../identify/friction.py`), and nothing else is. They
come from a test of its own, made on the stand, with no push in it: the recorded pushes (`../recorded-pushes/` and
item 3B's validation set) measure the twin's error and are never used to set a twin parameter (twin verification
plan, "Recorded pushes"). `../recorded-pushes/`, the verification plan and the generator below arrive with item 3B
(#89); they are not in this part.

All of it is synthetic, like RB-1. A real team records these on the robot. Here the reference model of
`../../../rehearsal/reference-model/` stands in for the robot (`characterize.py` there, facilitators only); the twin
does not read the reference model, only these files. `manifest.json` names that generator and its source commit,
`36b6bcc`, a commit of item 3B's branch (#89), where `characterize.py` is.

**The fit is not blind.** Before `friction.py` ran on these files, the person and the agent doing it had read item
3B's first report, which states the reference model's settings (0.010 N·m of hinge friction, a 4 % deadband). The
twin's value is the one `friction.py` computes from these files alone (0.0100 N·m); its break-away estimator was
revised twice after the first look at the data, before any value went into the model (`../../README.md`, "Wheel
hinge friction"). The fit is independent of the recorded pushes, not of knowing what the reference model was set to.

## The experiment

Fixed before any recording existed:

- **Set-up.** The robot on its rear stand, leaning back by 32.5° (the middle of STAND-TILT), its wheels off the floor
  [RB1-NOTES p.2 §1.4]. The stand holds the body still. A bench supply gives 7.40 V (BATTERY-VOLTAGE nominal). The
  controller runs a bench mode that writes the duty the test rig commands to both wheels' bridges, and records each
  wheel's encoder count at every 5 ms loop cycle (LOOP-PERIOD, ENCODER-RES). No IMU, no balance loop, no push.
- **`ramp-fwd`, `ramp-rev`: break-away.** 0.5 s at zero duty, then the duty rises by 0.2 % of full duty per second
  (one step per loop cycle) up to 20 %, forwards and then, from rest, backwards. The break-away is where the wheel
  starts to turn.
- **`coast-fwd`, `coast-rev`: coast-down.** 0.5 s at zero duty, 1.0 s at 80 % duty (the wheel reaches its steady
  speed within a few tens of milliseconds), then the driver off for 1.5 s, so the wheel coasts to a stop.

Each file is a CSV, a row per loop cycle with the state at the end of the cycle:

| Column | Meaning |
| --- | --- |
| `t_s` | time at the end of the cycle, s |
| `duty_l`, `duty_r` | duty commanded for the cycle, Q1.15 (32768 is full duty) |
| `driver_on` | 1 when the bridges drive, 0 when they are off (the wheel coasts) |
| `enc_l`, `enc_r` | cumulative encoder counts, 1320 per wheel turn, positive forward |
| `battery_mv` | supply voltage, mV |

`manifest.json` holds the SHA-256 of each file, the generator and its source commit, and the reference model's
version. `friction.py` refuses files whose digest differs.
