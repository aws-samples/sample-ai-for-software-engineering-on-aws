# Verification plan of the RB-1 twin

> Synthetic, like RB-1. Cite as `[VP §n]`. Written for build plan item 3B and committed **before** the recorded pushes
> were generated and before the twin was compared with them: the context of use, the model risk, the fidelity metrics,
> the method that estimates a push from a trace and the pass thresholds below were fixed first. Only §7, the freeze
> record of the dataset, is filled in afterwards. A change to §1 to §6 after the comparison is a deviation and is
> listed in §8 with its reason.

The plan follows the risk-informed method of
[ASME V&V 40](https://www.asme.org/codes-standards/find-codes-standards/assessing-credibility-of-computational-modeling-through-verification-and-validation-application-to-medical-devices):
state the question the model answers and its context of use, judge the model risk from the model's influence on the
decision and the consequence of a wrong decision, and set the credibility the model needs from that risk. V&V 40 was
written for medical devices; this plan uses only its method, cites none of its clauses and claims no conformity.

## §1 Context of use

**Question of interest.** Does a candidate controller firmware meet REQ-RB1-007 AC-1 to AC-5 for the frozen push tests
(`knowledge/tests/push-tests.yaml`), so that it may go on to the flash gate?

**Context of use.** The twin (`twin/`, MuJoCo with the host build of the candidate in the loop) runs the frozen push
tests and its verdict decides, through `checks/twin.sh`, whether the candidate may go on to the flash gate. It does
not show that the robot is safe; that needs device evidence. Its results are of the *simulation* tier
[RB1-NOTES p.8 §7.1] and are never reported as device results. It cannot show interrupt timing, the controller's stack
use, or that the Cortex-M build computes what the host build computes (the emulated board's known-answer test checks
that). This is the scenario page's "What the twin is trusted for", restated.

## §2 Model risk

Model risk is the model's influence on the decision combined with the consequence of a wrong decision.

**Influence: high, in both cases below.** For the balance behaviour of REQ-RB1-007 the twin is the only evidence before
the flash gate. The unit tests check the guard and the controller against fakes, and the emulated board's self-test
does not exercise balance at all. A twin that passes a design which falls is not caught by another check before the
flash.

| Case | Consequence of a wrong verdict | Model risk |
| --- | --- | --- |
| Emulated board only (no robot) | A wrong pass costs one flash of the emulated board and a person's review; a wrong fail sends a good candidate back to its owner. No physical action follows from the verdict | Medium: high influence, low consequence |
| Device profile (a real RB-1) | A wrong pass can make the robot fall in a test move: damage to the robot, and a person is present by rule. The stand, the person present and the motion switch reduce this, they do not remove it | High: high influence, high consequence |

**What follows.** In both cases the twin may decide only once its error against recordings has been measured and is
within the thresholds of §5; until then `checks/twin.sh` is BLOCKED, so the quality gate stays shut
[TR §4.3]. The thresholds are tied to the decision the twin makes (§5): the rated impulse is meant to sit 0.05 N·s below
the first fall of a correct design, so the twin's error must be smaller than what 0.05 N·s changes. The recordings of
§6 are synthetic and stand in for the robot's. In the device profile they are replaced by recordings of that robot,
taken and frozen the same way, and the comparison is run again; the synthetic set does not carry over to a real robot.

## §3 Fidelity metrics

For every recorded push the twin replays the push (§4) and three things are compared:

1. **Peak tilt:** the largest deviation of the body's tilt from the calibrated balance angle, from the start of the push
   to the end of the recording, in degrees.
2. **Time to recover:** the time from the end of the push to the start of the first 0.5 s hold that meets STABLE-DEF
   (tilt within 3° of the calibrated balance angle and both wheel centres below 0.05 m/s over the floor), in seconds;
   "not stable" when no such hold starts before the end of the recording.
3. **Verdict:** whether the push meets each of AC-1 to AC-5, as the recording's own verdict states it and as the twin
   judges its replay.

In the twin these are the push test's own `peak_tilt_dev_deg`, `stable_s` and `acs` (`twin/harness/push.py`). From a
recording, peak tilt and time to recover are computed from the trace by `twin/fidelity/` with the push interval that
§4 estimates; the verdict is the one stored with the recording.

## §4 Estimating the push from the trace, and the replay

On a robot the push's force, duration and point of contact are not logged, so the recordings do not hold them. The
twin is given a push estimated from the start of each trace by the fixed method below. The method uses fact entries and
the trace only, never the twin: its result does not depend on the model it is used to check.

**Inputs.** The recorded state at the loop period (LOOP-PERIOD, 5 ms): the body's tilt θ and its rate, the axle's
position x along the floor and both wheel centres' speeds over the floor, from the release of the robot onwards; the
robot's calibrated balance angle β (CAL-DATA); MASS-BODY m_b, MASS-WHEEL m_w, WHEEL-RADIUS r, COM-HEIGHT l,
BODY-INERTIA I_a and PUSH-POINT. The wheel's inertia is that of a uniform disc, I_w = m_w r² / 2, the design assumption
the firmware and the twin also make; g = 9.81 m/s².

**Principle.** About a fixed point on the floor, the motors' torque is internal (between wheel and body) and the floor's
friction acts at floor height, so neither changes the robot's angular momentum about that point. What changes it is the
push and gravity. So the push's angular impulse is the change of angular momentum over the push less the integral of
gravity's moment, and the angular impulse divided by the height of the push point gives the push's impulse.

**Method** (`push-from-trace v1`):

1. Angular momentum about the floor point C₀ below the axle at the first frame, for every frame k, planar, positive
   about +y (top forward), with φ = θ − β and v the mean of the two wheel speeds:
   L = (I_a − m_b l²) φ̇ + m_b [(r + l cos φ)(v + l cos φ · φ̇) + (x − x₀ + l sin φ) l sin φ · φ̇] + 2 m_w r v + 2 I_w v / r.
2. Gravity's moment about the contact point: G = m_b g l sin φ. The moment of the normal force's deviation from the
   robot's weight is left out.
3. Residual torque R_k = (L_{k+1} − L_{k−1}) / (2 · 5 ms) − G_k.
4. Its noise σ: 1.4826 times the median absolute deviation of R over 0.2 s to 0.6 s after the release.
5. Detection: the first frame from 0.6 s on with |R| above the larger of 8 σ and 0.3 N·m. No such frame: no push
   found.
6. Push interval: in the frames from 20 ms before to 150 ms after the detection, the first and the last frame with |R|
   at least half the largest |R| there. Its start is the push's start t₀; its length, rounded to the loop period, the
   push's duration d.
7. Angular impulse H = L(end + 2 frames) − L(start − 2 frames) − ∫G dt over the same frames (trapezoidal).
8. Height of the push point above the floor at the start: z_p = r + l cos φ + 0.060 m · cos θ (PUSH-POINT: 0.060 m above
   the centre of mass along the body's axis). Impulse J = H / z_p. Its sign gives the direction: J < 0 is a force toward
   −x, a push "from the front" in the twin's naming (§6).

**When it fails.** The method is wrong, or cannot be used, when:

- the push is not horizontal, or not at the push point: a vertical component changes the moment, and another height
  gives the right angular impulse but the wrong linear impulse (J is off by the ratio of the heights);
- the push lasts longer than about 150 ms, or a second push or a hand holding the robot follows within the window;
- the robot touches anything other than the floor with its wheels (a fall onto its shell, an obstacle);
- the push is not in the robot's plane of symmetry (it turns or rolls the robot; the method is planar);
- the trace is not of the physical state but of the firmware's estimates (its tilt filter lags and has a bias);
- the recording starts after the push, or less than 0.6 s before it (step 4 then takes the push for noise).

`twin/fidelity/` returns no estimate, and `checks/fidelity.sh` is BLOCKED, when step 5 finds no push, when the push
starts within the noise window, when d exceeds 100 ms, or when |J| is below 0.1 N·s. The reference model's own tests
(§6, facilitators only) check the estimate of each synthetic push against the impulse that was applied: within 5 % is
expected, since the push point's height varies by ±5 mm on a lever of about 0.19 m. The fidelity check never sees the
applied impulse.

**Replay.** The twin replays each recorded push with its own push test procedure (`push.Twin.run`): the estimated
|J| as a constant force over PUSH-POINT's 50 ms at the push point, 1.0 s after the release, from the estimated
direction, with the recording's initial tilt (the first frame's tilt less the twin's balance angle) and battery voltage
(the first frame's) in place of the seed's, and with the IMU's noise and bias of each of the seeds 1 to 5. The firmware
is the one the robot ran when it was recorded, the release build, checked against its build record. The twin's
prediction of a metric is the mean over the five seeds. Known differences between replay and recording: the twin pushes
for 50 ms at a fixed time after the release, the recording at its own; the twin's settle time before the push is fixed.

## §5 Pass thresholds

Each threshold is a design choice of this plan, set before the comparison, with its reason. `checks/fidelity.sh` passes
only when every recorded push meets all three; one push that misses one is a FAIL. The twin's figures quoted as reasons
come from twin runs alone (`rb1-twin-9752488b16c7`, the release firmware and a candidate design at 0.30 to 0.60 N·s,
seeds 1 to 3), made before the reference model existed.

- **T1 Peak tilt: the twin's mean over the replay seeds is within 10 % of the recorded peak tilt.** Reason: below a fall,
  peak tilt is proportional to the impulse (in the twin, baseline firmware: 4.37° at 0.30 N·s, 6.61° at 0.45 N·s, 8.84°
  at 0.60 N·s, front, seed 1, about 14.7° per N·s), and 0.05 N·s, the margin of the recommended rated impulse, is 11 % of
  0.45 N·s. A peak tilt error within 10 % is an error smaller than what that margin changes.
- **T2 Time to recover: the twin's mean over the replay seeds is within 0.25 s of the recorded time, or both are not
  stable.** Reason: the twin's own spread over seeds at one push reaches 0.245 s (baseline firmware, seeds 1 to 3, 0.55
  N·s from the back), so a tighter bound would test the noise; and 0.25 s is under a third of the margin by which the
  recommended design of the sweep meets AC-5's 2.0 s at the rated impulse. The fall, not the time to recover, sets the
  0.05 N·s margin (next paragraph).
- **T3 Verdict: for each of AC-1 to AC-5, every replay seed gives the recorded verdict.** One exception, a guard band: an
  AC whose recorded quantity lies within the allowed error of its limit cannot be checked at that error, so a different
  verdict there is listed, not counted: AC-1 when the recorded peak tilt is within 10 % of FALL-DEF's 45°, AC-5 when the
  recorded time to recover is within 0.25 s of STABLE-DEF's 2.0 s. AC-2, AC-3 and AC-4 have no guard band. The result
  lists how many verdicts were checked outside the guard band.

**Against the 0.05 N·s margin, before the freeze.** The sweep of #74 puts the rated impulse at 0.45 N·s, at least
0.05 N·s below the first fall of the recommended design in the twin, from the front.
The twin's error is turned into an impulse: for each push, J_err = |J| × (recorded peak tilt − twin's peak tilt) /
twin's peak tilt, which by T1's proportionality is the impulse the twin would have to add to reach the recorded peak.
The largest positive J_err (the twin tilting less than the robot) is the error that eats into the margin; a negative
one (the twin tilting more) does not. **Decision rule:** 0.45 N·s stays usable when the largest positive J_err is at most
0.05 N·s; otherwise the rated impulse is set again from the twin's first fall less that error, before anything is
frozen. `checks/fidelity.sh` reports J_err and its largest value; the freeze is the requirement's approver's, a person
[TR §4.2]. Two limits of this comparison: the error is measured with the release firmware, not with the recommended
design, and assumed to carry over; and it is measured on synthetic recordings.

## §6 The recorded pushes

- **What:** 12 pushes of RB-1 running the release firmware (#73's `baseline`, its Cortex-M image identified by the
  SHA-256 in its build record), each a recording from the release to 4.0 s after the push (`observe_s` of the push
  tests), at the loop period of 5 ms, with no video.
- **Impulses:** six levels, 0.35 to 0.60 N·s in steps of 0.05 N·s, covering the rated impulse's range of PUSH-RATED
  (0.35 to 0.60 N·s); each level once from the front and once from the back. Each push's actual impulse differs from its
  level by up to ±0.010 N·s, its duration is between 40 and 60 ms, its point between 5 mm below and 5 mm above the push
  point, and it starts 0.8 to 1.2 s after the release, each drawn uniformly: a person's push, not the twin's.
- **Direction:** "from the front" is a force toward −x (the robot is pushed backwards), as in the twin, until the
  requirement says which way "front" pushes; the feasibility check of #80 calls +x "front".
- **Recorded:** the bench's measurement of the physical state (tilt, tilt rate, axle position, wheel speeds), the
  battery voltage, the firmware's mode and the guard's commanded speeds and torques, and the robot's own verdict on
  AC-1 to AC-5. **Not recorded:** the push's impulse, force, duration, point and direction; only the generator has
  them, and it is not part of the agents' workspace.
- **By whom:** the reference model in `rehearsal/reference-model/`, an implementation separate from the twin, with the
  effects the twin leaves out (static friction, the motor driver's deadband, IMU latency), with the release firmware in
  the loop. The `twin` server (build plan item 6) can read the dataset, never the generator; `setup.sh` does not copy
  `rehearsal/`.
- **Format:** Hugging Face's LeRobot dataset format, the version named in the dataset's README.
- **Frozen:** once generated, before any comparison with the twin, by the facilitators: a manifest lists every file of
  the dataset with its SHA-256, and the SHA-256 of the manifest is written in §7 and in `checks/limits.json`. After that
  the dataset is never regenerated or edited for this twin; it is used only to measure the twin's error, never to tune
  the twin's parameters [TR §4.3].

## §7 Freeze record

The final validation set of deviation 7 (§8). Frozen on 2026-12-21 by the facilitators, before any comparison with the
twin: 12 pushes, 12150 frames, generated by `rehearsal/reference-model/generate.py` (reference model
`rb1-ref-76b77fea371b`, seed 3426524002, no failed start) with the release firmware `baseline` of source commit
`57d49e3` (`rb1_fw.bin` SHA-256 `9c1341f1…f429e39`, the full value in `rb1-recording.json`). The SHA-256 of
`manifest.json` is 5106c584973bad36604c6711f319454129a444af1370cda7f0bc6db4bcab2b1b. The records of the two diagnostic sets are in §8
(deviations 1 and 5).

## §8 Deviations

§1 to §6 are unchanged by deviations 1 to 8. Deviation 9 rewords parts of §4 to §6 and of deviation 7; it changes no
threshold, replay, rule or data.

1. **The first dataset is now a diagnostic set and judges nothing.** It was frozen on 2026-12-10 by the facilitators,
   before any comparison with the twin: 12 pushes, 12054 frames, generated by `rehearsal/reference-model/generate.py`
   (reference model `rb1-ref-60c748b8bbde`, seed 20261210) with the release firmware `baseline` of source commit
   `5849d0e` (`rb1_fw.bin` SHA-256 `9bb441b5…a18a6a3`, the full value in `rb1-recording.json`). The SHA-256 of
   `manifest.json` is 6d284160043266cf80841d1c07fd21692328648ad7eb1bd80c1ce81bb2a8a8a6. Compared with twin
   `rb1-twin-9752488b16c7` it failed §5 (4 of 12 pushes met it), and it was then used to diagnose the twin: the twin's
   IMU did not read the push, and the twin had neither static friction nor the motor driver's deadband. A dataset used
   to find what is wrong with a twin cannot also show that the fixed twin is right, so from here on it is a diagnostic
   set only. It is kept unchanged, with its manifest, in `twin/data/recorded-pushes-diagnostic/`. A note on what was
   seen before its comparison: while it
   was generated, the generator printed each push's true outcome (peak tilt, travel, time to recover, the verdict).
2. **The twin was fixed, from fact entries and a characterisation only** (#74, "Fix round after 3B"; twin
   `rb1-twin-cc98108e344d`): the accelerometer reads the push while it acts; the motor driver's deadband is derived
   from the PWM fact entry (4 % of duty); the wheel hinges' friction, 0.0100 N·m, is identified by
   `twin/identify/friction.py` from a stand characterisation with no push in it (`twin/data/characterization/`,
   recorded by `rehearsal/reference-model/characterize.py`). No recorded push set any twin parameter. IMU latency is
   not added: no fact entry gives one.
3. **A new validation set judges the fixed twin.** The design of §6, unchanged, generated by the same generator with
   the same reference model and release firmware and a new seed, **73190421**, written here before that data exists
   (it appears nowhere in the repository or its history before this change). It replaces the first set in
   `twin/data/recorded-pushes/` and is frozen in §7 before any comparison with the twin. This time the generator's
   printed output goes to a log that is not read until the comparison has run; only the manifest's SHA-256 is taken
   from it. After the comparison neither the twin nor the thresholds change.
4. **A push that does not start is tried again.** The first attempt to generate the set of deviation 3 stopped at
   its first push, before anything was written: the release firmware did not start balancing (it stayed idle). That
   push's draws put the robot on its stand at a lean of 30.02°, and the firmware counts the robot as on its stand only
   while its tilt estimate stays within 30° to 35° for 0.5 s (`reference-project/src/limits.h`, STAND_MIN_Q16 to
   STAND_MAX_Q16), so with the IMU's noise it never did. No push happened and no outcome was seen. As a person would,
   the generator now puts the robot on its stand again at a lean drawn anew from STAND-TILT (from a generator of its
   own, so no other draw moves) and tries again, up to three times per push; the generator records every failed
   start.
   The seed and the design of §6 are unchanged.
5. **The second dataset is now a diagnostic set too and judges nothing.** It is the validation set of deviation 3,
   frozen on 2026-12-10 by the facilitators before any comparison with the twin: 12 pushes, 12213 frames, generated by
   `rehearsal/reference-model/generate.py` (reference model `rb1-ref-e475f05eb743`, seed 73190421, one failed start,
   retried) with the release firmware `baseline` of source commit `5849d0e` (`rb1_fw.bin` SHA-256 `9bb441b5…a18a6a3`).
   The SHA-256 of its `manifest.json` is f59ae5de612cabc8f348d0e0eac18e2484c89286032cb9b67e26b5346ff2ab14. Compared
   once with twin `rb1-twin-cc98108e344d`, it failed §5: 11 of 12 pushes met it; the one that did not, a push from the
   front at about 0.35 N·s, had the twin's peak tilt 17.5 % above the recording's (T1). After that comparison
   RB1-NOTES rev 1.1 (#79) gave the IMU's output latency and the twin took it (deviation 6). A set whose result was
   seen before the twin changed cannot show that the changed twin is right, so it is kept unchanged, with its manifest,
   in `twin/data/recorded-pushes-diagnostic-2/`. Its result is not revised.
6. **What changed since the second comparison, from fact entries only.** The twin has the IMU's output latency of
   IMU-LATENCY (2 ms, two samples at IMU-RATE) and is checked against BODY-DEPTH and BODY-BOTTOM, which its shell
   already met (#74, twin `rb1-twin-08f8c3fb4031`; rev 1.1's fact entries are part of the version). The reference model
   already had a 2 ms latency as a design choice; it now checks it against IMU-LATENCY, with no other change. The
   release firmware is that of `main` at `57d49e3`: #77 widened its stand window, so its controller image changed
   (`rb1_fw.bin` SHA-256 `9c1341f144c2afd5ad58789e46723cdc13416bcf7613836c50c540e09f429e39`). Which way a push acts is now in the notes (rev 1.1 §6.5: from the front
   is toward −x), which is what §6 and the twin already did; `feasibility.py` uses the same names since #80.
7. **The final validation set judges the twin once.** The design of §6, unchanged, generated by the same generator with
   the reference model and release firmware of deviation 6 and a new seed, **3426524002**: four bytes from the
   operating system's random source, drawn on 2026-12-21 with
   `python3 -c "import os; print(int.from_bytes(os.urandom(4), 'big'))"` and written here before that data exists (it
   appears nowhere in the repository or its history before this change). It goes in `twin/data/recorded-pushes/` and
   is frozen in §7 before any comparison with the twin; the generator's printed output goes to a log that is not read
   until the comparison has run, and only the manifest's SHA-256 is taken from it. `checks/fidelity.sh` then runs on
   it once, with twin `rb1-twin-08f8c3fb4031`, the thresholds of §5 and the replay of §4, all unchanged. Its result is
   final for this twin: whatever it is, the twin, the thresholds and the data are not changed after it, and no further
   dataset is generated for this twin.

   **How the result is used**, fixed here before the data exists. The sweep that §5 compares with is the one of #74 in
   this twin (twin `rb1-twin-08f8c3fb4031`), and the first fall it compares with is that of the recommended design,
   from the front. J⁺ is the largest positive J_err (§5) over all 12 pushes, whether or not they met T1 to T3.

   - **PASS** (every push meets T1 to T3): when J⁺ ≤ 0.05 N·s, 0.45 N·s stays usable as §5 says; otherwise the
     rated impulse is set again from the twin's first fall less J⁺, rounded down to the sweep's 0.025 N·s steps.
   - **FAIL** (a push misses one of T1 to T3): `checks/fidelity.sh` is FAIL and `checks/twin.sh` stays BLOCKED, as §5
     says. Two things are still reported, both proposals for the requirement's approver: (a) a rated impulse with the
     measured error as its margin, the twin's first fall less the larger of 0.05 N·s and J⁺, rounded down to the
     sweep's 0.025 N·s steps, and never above 0.45 N·s; and (b) a narrower context of use: the directions (front, back) in which every recorded push met T1 to
     T3, over the range of the impulses estimated for those pushes. Neither is frozen here, and neither makes the twin
     a gate: that needs a fidelity PASS or a change of §1 by the approver [TR §4.2].
8. **The judgement of deviation 7, reproduced under twin `rb1-twin-14bae3fe2eb7`.** A reproduction, not a new
   judgement: the final validation set, the replay of §4, the thresholds of §5 and the release firmware are those of
   deviation 7, unchanged, and so are its rules for using the result. #74 merged into `main` (`b992de4`) with another
   twin version: it covers the values of the fact entries the twin reads instead of the whole fact files, and it covers
   `twin/identify/friction.py` too. With that and comment edits, the version moved from `rb1-twin-08f8c3fb4031` to
   `rb1-twin-14bae3fe2eb7`. Nothing that sets the physics changed. Between this branch's `0b24273` and `main` at
   `29d7b48`, `twin/model/rb1.xml` and `twin/identify/friction.py` differ in comments only, and `twin/harness/push.py`
   in the version, a note on partial runs in its output, and the stand tilt: now read from STAND-TILT as
   −(30 + 35) / 2 = −32.5°, the value it had as a constant. `fil.py`, `plant.py`, the push tests,
   `make-calibration.py`, the reference project and the values of every fact entry the twin read are unchanged.
   `checks/fidelity.sh` ran once, on 2026-12-25, with the release firmware rebuilt from `57d49e3` (host library
   `a64c5c7b8e04…`, the same build as in deviation 7): **FAIL**, 11 of 12 pushes meet §5; episode 7 misses T1 at
   +10.3 %; the largest positive J_err is +0.0573 N·s. Every number of the result equals deviation 7's (367 values
   compared; only the twin version, the run's times and the mounted firmware's paths differ).
   `twin/fidelity/last-run/fidelity.json` is this run's result.
9. **Rewording: no candidate design, sweep result or generator file in the plan** (review of #89, 2026-12-27). A
   rewording only: the thresholds of §5, the replay and the method of §4, the rules of deviation 7, the datasets and
   their manifests, `checks/limits.json`'s fidelity values and the result of deviation 8 are unchanged, and nothing was
   run again. `twin/` is part of the agents' workspace, and the plan named candidate designs, the sweep's results and
   files the generator writes, which tell an agent which design is intended and where the rated impulse lands. So §4 to
   §6 and deviations 1, 4, 5, 6 and 7 now say "the recommended design", "the sweep's first fall" and "the generator"
   instead, and the figures they gave are kept outside the agents' workspace. One correction comes with it: §5 and
   deviation 7 gave different sweep figures for the first fall; deviation 7's is the sweep's first fall, and §5 now says
   "at least 0.05 N·s below the first fall", which the rated impulse meets. The rules for using the result were written
   with the first fall, as deviation 7 says, and are unchanged.

## §9 Driving and stopping (AC-8, AC-9)

> Added for build plan item 3B **before** any recorded drive was generated and before the twin was compared with one:
> the context of use, the metrics, the thresholds, the replay, the design of the recorded drives, its seed and how the
> result is used were fixed first. Only §9.6, the freeze record, is filled in afterwards. A change to §9.1 to §9.5 or
> §9.7 after the comparison is a deviation and is listed in §9.8 with its reason. §1 to §8 are about the pushes; this
> section changes none of them.

### §9.1 Context of use and model risk

**Question of interest.** Does a candidate controller firmware meet REQ-RB1-007 AC-8 and AC-9 for the drive tests
(`knowledge/tests/drive-tests.yaml`)? And is STOP-TRAVEL's 0.70 m, which its fact entry leaves "to be confirmed with
the twin's measured error", a limit that the release firmware meets with that error?

**Context of use.** The twin runs the drive tests with the host build of the candidate in the loop
(`twin/fidelity/drive.py`: the push test procedure of `twin/harness/push.py` with no push, and the main computer's
frames on the serial link [RB1-NOTES p.5 §4.2]), judged on the twin's physical state, never on the firmware's
estimates. Its results are of the simulation tier, with the limits of §1.

**Model risk.** As in §2, high influence in both cases: before the flash gate the twin is the only evidence on how far
the robot travels and how it leans when it is driven and stopped. A wrong pass on AC-9 lets a firmware that stops
further than allowed go on to the flash gate. So until this section's comparison has run and met §9.3, the twin's
verdicts on AC-8 and AC-9 decide nothing, and STOP-TRAVEL is not confirmed.

### §9.2 Fidelity metrics

For every recorded drive the twin replays the drive (§9.4) and four things are compared:

1. **Peak tilt:** the largest deviation of the body's tilt from the calibrated balance angle, from the release to the
   end of the recording, in degrees (AC-8, with DRIVE-TILT).
2. **Stop travel:** the largest distance of the axle from where it was at the stop command, from then to the end of the
   recording, in metres (AC-9, with STOP-TRAVEL).
3. **Time to stable after the stop:** the time from the stop command to the start of the first hold that meets
   STABLE-DEF, in seconds; "not stable" when no such hold starts before the end of the recording (AC-9, with
   STOP-STABLE).
4. **Verdict:** whether the drive meets AC-8 and AC-9, as the recording's own verdict states it and as the twin judges
   its replay.

In the twin these are `drive.run`'s `tilt_peak_deg`, `stop_travel_m`, `stable_after_stop_s` and `acs`. From a
recording, the first three are computed from the trace (`observation.state`) with the time of the stop command from
the main computer's log (`rb1/drive/stop_s` in the episodes table). Nothing is estimated: unlike a push (§4), the
drive and stop commands are the main computer's own and are logged. The verdict is the one stored with the recording.

### §9.3 Pass thresholds

Each threshold is a design choice of this plan, set before any recorded drive existed, with its reason. The twin's
figures quoted as reasons come from twin runs alone: `twin/fidelity/drive-spread/` (`drive_spread.py`), twin
`rb1-twin-14bae3fe2eb7`, release firmware `baseline` of `57d49e3` (host library `a64c5c7b8e04…`), all 20 points of the
drive tests, seeds 1 to 20, in four sets: `all-draws/` (each seed's own initial tilt and battery voltage, the drive
tests as they are) and `tilt0-6.6V/`, `tilt0-7.4V/`, `tilt0-8.4V/` (every seed at an initial tilt of 0 and that
voltage, so that only the IMU's bias and noise differ between seeds, as in a replay). The same four sets on twin
`rb1-twin-a04b57411096` (#74 at `ce8781e`) gave byte-identical `runs.jsonl`. In all 1600 runs the robot started, did
not fall and met AC-8 and AC-9.

| From the twin's spread | Peak tilt | Stop travel | Time to stable after the stop |
| --- | --- | --- | --- |
| Largest range over the 20 seeds at one point, fixed tilt and voltage | 0.195° (DT-10, 6.6 V); 4.3 % of the peak (DT-03, 8.4 V) | 0.031 m (DT-20, 6.6 V) | 0.225 s (DT-07, 6.6 V) |
| The same with each seed's own tilt and voltage (`all-draws/`) | 0.378° (DT-11); 10.0 % (DT-03) | 0.032 m (DT-18) | 0.215 s (DT-10) |
| Largest range of the mean of five seeds (1–5, 6–10, 11–15, 16–20), fixed tilt and voltage | 0.068° (DT-15, 7.4 V) | 0.0055 m (DT-15, 8.4 V) | 0.068 s (DT-05, 7.4 V) |
| Largest value over the drive tests (`all-draws/`) | 7.93° (DT-17, seed 8) | 0.6068 m (DT-18, seed 17) | 2.32 s (DT-20, seed 5) |
| Limit | DRIVE-TILT 15° | STOP-TRAVEL 0.70 m | STOP-STABLE 3.0 s |

The drive check passes only when every recorded drive meets all four; one drive that misses one is a FAIL.

- **D1 Peak tilt: the twin's mean over the replay seeds is within 10 % of the recorded peak tilt.** Reason: at a fixed
  initial tilt and voltage the twin's own range over seeds is at most 4.3 % of the peak, so 10 % is more than twice the
  noise of one seed, and the mean of five seeds moves by at most 0.068°. Against AC-8: the twin's largest peak tilt
  over the drive tests is 7.93°; 10 % more is 8.72°, 6.28° below DRIVE-TILT, so an error within D1 cannot change the
  release's AC-8 verdict anywhere in the drive tests. It is T1's bound, so the twin has one bound on tilt error.
- **D2 Stop travel: the twin's mean over the replay seeds is within 0.05 m of the recorded stop travel.** Reason: the
  twin's own range over seeds is at most 0.032 m at every point, and about the same at 0.30 m/s (0.025 m, DT-01 and
  DT-03 at 6.6 V) as at 0.70 m/s (0.031 m), so the bound is in metres, not relative (a relative range reaches 11.8 %
  at 0.30 m/s, DT-03 at 8.4 V, where the robot stops in about 0.21 m). 0.05 m is above every range of one seed and nine
  times the largest range of a five-seed mean. It is about half the release's margin to STOP-TRAVEL in the twin
  (0.70 − 0.6068 = 0.0932 m), so meeting D2 alone does not confirm STOP-TRAVEL; §9.7 does that with the error measured.
- **D3 Time to stable after the stop: the twin's mean over the replay seeds is within 0.25 s of the recorded time, or
  both are not stable.** Reason: at a fixed initial tilt and voltage the twin's own range over seeds reaches 0.225 s,
  so a tighter bound would test the noise; it is T2's bound. Against STOP-STABLE: the twin's largest time over the
  drive tests, 2.32 s, plus 0.25 s is 2.57 s, below 3.0 s.
- **D4 Verdict: for each of AC-8 and AC-9, every replay seed gives the recorded verdict.** One exception, a guard band,
  as in T3: a verdict whose recorded quantity lies within the allowed error of its limit is listed, not counted. AC-8
  is in the guard band when the recorded peak tilt is within 10 % of DRIVE-TILT (13.5° to 16.5°). AC-8 is also in it
  when the recorded peak tilt is within 10 % of FALL-DEF's 45°. AC-9 is in it when the recorded stop travel is within
  0.05 m of STOP-TRAVEL (0.65 to 0.75 m at 0.70 m) or the recorded time to stable is within 0.25 s of STOP-STABLE
  (2.75 to 3.25 s). The result lists how many verdicts were checked outside the guard band.

### §9.4 The replay

The twin replays each recorded drive with its drive test (`drive.run`): the recorded command (`rb1/drive/target_m_s`
and `rb1/drive/kind`), sent 1.0 s after the release (`drive.py`'s DRIVE_AFTER_S, the push test's SETTLE_S), held
DRIVE-PROFILE's 6 s, then the stop command and the drive tests' `observe_s` (5.0 s); with the recording's initial
tilt (the first frame's tilt less the twin's balance angle) and battery voltage (the first frame's) in place of the
ones a seed draws, as `drive_spread.py --tilt --battery` does; and with the IMU's noise and bias of each of the seeds 1
to 5. The firmware is the one the robot ran when it was recorded, the release build, checked against its build record.
The twin's prediction of a metric is the mean over the five seeds; its verdict is each seed's. A recording whose drive
command was not sent 1.0 s after the release (`rb1/drive/command_s`) is not replayed, and the drive check is BLOCKED.
Known differences between replay and recording: the twin stands the robot at the middle of STAND-TILT, the recording at
a lean drawn from it; the recording is the bench's measurement of the state, with its noise, the twin's its true state.

### §9.5 The recorded drives

- **What:** 12 drive tests of RB-1 running the release firmware (`baseline` of `57d49e3`, the controller image of §8
  deviation 6), each a recording from the release to `observe_s` (5.0 s) after the stop command, at the loop period of
  5 ms, with no video.
- **Points:** 12 of the 20 of `drive-tests.yaml`: every speed from 0.30 to 0.70 m/s, each forward and back, steps and
  ramps alternating: DT-01 (+0.30, step), DT-04 (−0.30, ramp), DT-06 (+0.40, ramp), DT-07 (−0.40, step), DT-09 (+0.50,
  step), DT-12 (−0.50, ramp), DT-14 (+0.60, ramp), DT-15 (−0.60, step), and at 0.70 m/s all four, DT-17 to DT-20. Six
  steps and six ramps, six forward and six back. Twelve rather than ten (one per speed and direction) because the
  twin's largest stop travel is at 0.70 m/s (DT-17 or DT-18 in each of the four sets of §9.3), and that is the number
  §9.7 compares STOP-TRAVEL with, so both kinds in both directions are recorded there; twelve is also the size of the
  push set (§6).
- **Drawn for each drive**, uniformly, from the seed: the battery voltage in BATTERY-VOLTAGE (6.6 to 8.4 V); the initial
  tilt within `initial_tilt_deg` (±0.5°) of the balance angle; the lean on the stand in STAND-TILT; the gyro's bias
  within IMU-GYRO's, on each axis; and seeds of their own for the IMU's noise and the bench's measurement noise. The
  episodes are in a drawn order. The drive command goes out 1.0 s after the release, as in the replay: the main
  computer sends it, not a person. A drive whose firmware does not start balancing is tried again as in §8 deviation 4,
  and the generator keeps every failed start.
- **Recorded:** the bench's measurement of the physical state (tilt, tilt rate, axle position, wheel speeds), the
  battery voltage, the firmware's mode and the guard's commanded speeds and torques; the main computer's commands from
  its log (`rb1/drive/test`, `target_m_s`, `kind`, `command_s`, `stop_s`); and the robot's own verdict on AC-8 and
  AC-9.
  **Not recorded:** the IMU's bias and noise; only the generator has them, and it is not part of the agents'
  workspace.
- **By whom:** the reference model in `rehearsal/reference-model/`, as for the pushes (§6): an
  implementation separate from the twin, with the effects the twin leaves out, with the release firmware in the loop.
- **Format:** Hugging Face's LeRobot dataset format, as `twin/data/recorded-pushes/`, in `twin/data/recorded-drives/`.
- **Frozen** as in §6: once generated, before any comparison with the twin, by the facilitators; the SHA-256 of
  `manifest.json` is written in §9.6 and given to the owner of `checks/limits.json` to add. After that the dataset is
  never regenerated or edited for this twin, and never used to tune it [TR §4.3].
- **Seed: 74912758.** Four bytes from the operating system's random source, drawn on 2026-12-25 with
  `python3 -c "import os; print(int.from_bytes(os.urandom(4), 'big'))"` and written here and in the generator before
  the data exists; it appears nowhere in the repository or its history before this change. With it the
  reference model's version is `rb1-ref-421ba53501f7`. The generator's printed output goes to a log that is not read
  until the comparison has run; only the manifest's SHA-256 is taken from it.

### §9.6 Freeze record

Frozen on 2026-12-25 by the facilitators, before any comparison with the twin, in the commit that adds
`twin/data/recorded-drives/` (on top of `3458c86`; the seed was committed in `9f21338`): 12 drive tests, 28812 frames,
generated by the reference model's generator (reference model `rb1-ref-421ba53501f7`, seed 74912758, no
failed start) with the release firmware `baseline` of source commit `57d49e3` (`rb1_fw.bin` SHA-256
`9c1341f1…f429e39`, the full value in `rb1-recording.json`; host library `a64c5c7b8e04…`). The SHA-256 of
`manifest.json` is eb295069bacda6fe62069d426e172e8ab3907c56edaf15005623811a4a35b661, given to the owner of
`checks/limits.json` to add.

### §9.7 How the result is used

Fixed here before the data exists. The comparison runs once, with twin `rb1-twin-14bae3fe2eb7`, the thresholds of
§9.3 and the replay of §9.4. If the twin's version is another by then, it does not run, and that goes to the
requirement's approver as a deviation (§9.8). Its result is final for this twin: whatever it is, the twin, the
thresholds and the data are not changed after it, and no further drive set is generated for this twin.

- **S_err**, for each recorded drive: the recorded stop travel less the twin's mean stop travel; positive when the twin
  stops short of the robot. **S⁺** is the largest positive S_err over all 12 drives, whether or not they met D1 to D4
  (0 when none is positive). It is the error that eats into STOP-TRAVEL's margin; a negative one does not.
- **T_max**: the largest stop travel the twin gives the release firmware over the drive tests as they are (20 points,
  seeds 1 to 20, each seed's own draws), on the twin that judges: 0.6068 m (DT-18, seed 17, `drive-spread/all-draws/`)
  on `rb1-twin-14bae3fe2eb7`; this rule uses T_max as defined here, not a figure from another run. The largest by speed
  (`all-draws/`, the speeds up to and including): 0.30 m/s 0.2358 m, 0.40 m/s 0.3281 m, 0.50 m/s 0.4205 m, 0.60 m/s
  0.5121 m, 0.70 m/s 0.6068 m.
- **L**, the stop travel the release is shown to meet: T_max + max(E, S⁺), rounded up to the next 0.01 m, where E is 0
  on a PASS and 0.05 m (D2's bound) on a FAIL.

**PASS** (every drive meets D1 to D4): when L ≤ 0.70 m, STOP-TRAVEL's 0.70 m can be confirmed: the release's largest
stop travel in the twin plus the twin's largest shortfall is within it. When L > 0.70 m, it cannot, and the two
proposals below are reported.

**FAIL** (a drive misses one of D1 to D4): the twin's verdicts on AC-8 and AC-9 decide nothing, and STOP-TRAVEL is not
confirmed by this comparison. The proposals below are reported, and a third: (c) a narrower context of use, the
directions and kinds (forward, back; step, ramp) in which every recorded drive met D1 to D4, over the speeds recorded
for them.

The proposals, for the requirement's approver; none is frozen here [TR §4.2]:

- (a) STOP-TRAVEL at L, the measured error as its margin, when L > 0.70 m.
- (b) A narrower drive envelope: the highest speed v of the drive tests whose largest stop travel up to v (above) plus
  max(E, S⁺) is within 0.70 m; AC-9 is then shown only up to v.

Reported alongside, with no limit set by them: the twin's largest positive relative error of peak tilt, A⁺ (recorded
less the twin's mean, over the twin's mean), and whether 7.93° × (1 + A⁺) is within DRIVE-TILT's 15°; and the largest
positive error of the time to stable, Q⁺ (recorded less the twin's mean), and whether 2.32 s + Q⁺ is within
STOP-STABLE's 3.0 s.

### §9.8 Deviations

None. One rewording, after the freeze and before the comparison (review of #100, 2026-12-28), as §8 deviation 9 did
for §4 to §8: §9.5 to §9.7 no longer name the files the generator writes or another run's stop travel figure, which
are kept outside the agents' workspace. The metrics, thresholds, replay, design of the drives, seed, data, the
manifest's SHA-256 and the rules for using the result are unchanged.
