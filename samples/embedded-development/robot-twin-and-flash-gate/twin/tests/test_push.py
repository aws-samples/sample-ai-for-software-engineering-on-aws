# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Push tests in the twin with the firmware in the loop: determinism, the impulse, the judge, small pushes."""
import csv
import io
import unittest
from unittest import mock

import support

import push

SMALL = 0.25  # N*s, below the range of PUSH-RATED (0.35 to 0.60 N*s)


class Twins:
    _twin = None

    @classmethod
    def get(cls, name):
        # The twin's own tests run the release build only (support.build), one firmware instance in this process.
        assert name == "baseline"
        if cls._twin is None:
            cls._twin = push.Twin(*support.build())
        return cls._twin


class Determinism(unittest.TestCase):
    def test_the_same_seed_gives_the_same_trace(self):
        twin = Twins.get("baseline")
        r1, rows1 = twin.run(0.45, "front", 7)
        twin.run(0.45, "back", 8)  # another run between them changes nothing
        r2, rows2 = twin.run(0.45, "front", 7)
        self.assertEqual(push.trace_csv(rows1), push.trace_csv(rows2))
        self.assertEqual(r1, r2)

    def test_the_same_seed_gives_the_same_result_in_another_process(self):
        here = Twins.get("baseline").run(0.45, "back", 5, trace=False)[0]
        (there,) = support.runs_elsewhere([(0.45, "back", 5)], processes=1)
        self.assertEqual(here, there)

    def test_another_seed_gives_another_trace(self):
        twin = Twins.get("baseline")
        r1, rows1 = twin.run(0.45, "front", 7)
        r2, rows2 = twin.run(0.45, "front", 9)
        self.assertNotEqual(push.trace_csv(rows1), push.trace_csv(rows2))
        self.assertNotEqual(r1["battery_v"], r2["battery_v"])


class Reads(dict):
    """The fact entries, recording which ids are read."""

    def __init__(self, facts):
        super().__init__(facts)
        self.read = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)

    def __contains__(self, key):
        self.read.add(key)
        return super().__contains__(key)

    # A read of all entries (iteration, dict(facts), items, keys, values) counts as reading every id.
    def __iter__(self):
        self.read.update(super().keys())
        return super().__iter__()

    def keys(self):
        self.read.update(super().keys())
        return super().keys()

    def items(self):
        self.read.update(super().keys())
        return super().items()

    def values(self):
        self.read.update(super().keys())
        return super().values()


class Version(unittest.TestCase):
    def test_every_fact_a_push_test_reads_is_in_the_version(self):
        facts = Reads(push.plant_mod.load_facts())
        twin = push.Twin(*support.build(), facts=facts)
        twin.run(SMALL, "front", 1, trace=False)
        twin.run(SMALL, "front", 1, trace=False, motors=False)  # also the path of a fall
        self.assertGreater(len(facts.read), 10)
        self.assertEqual(facts.read - set(push.twin_facts()), set())

    def test_a_read_of_all_the_facts_is_recorded(self):
        facts = push.plant_mod.load_facts()
        reads = {
            "iteration": lambda f: list(f), "dict": dict, "items": lambda f: list(f.items()),
            "keys": lambda f: list(f.keys()), "values": lambda f: list(f.values()),
        }
        for name, read in reads.items():
            with self.subTest(read=name):
                r = Reads(facts)
                read(r)
                self.assertEqual(r.read, set(facts))
        r = Reads(facts)
        self.assertTrue("PWM" in r)
        self.assertEqual(r.read, {"PWM"})

    def test_the_facts_a_twin_runs_on_are_its_version(self):
        facts = push.plant_mod.load_facts()
        self.assertEqual(push.Twin(*support.build(), facts=dict(facts)).version, push.twin_version())
        changed = dict(facts, **{"MOTOR-STALL": dict(facts["MOTOR-STALL"], n_m=0.50)})
        self.assertNotEqual(push.Twin(*support.build(), facts=changed).version, push.twin_version())

    def test_every_fact_the_friction_identification_reads_is_in_the_version(self):
        import friction
        facts = Reads(push.plant_mod.load_facts())
        with mock.patch.object(friction.plant, "load_facts", return_value=facts):
            friction.identify()
        self.assertEqual(facts.read - set(push.twin_facts()), set())


class Impulse(unittest.TestCase):
    def test_the_force_over_time_is_the_requested_impulse(self):
        twin = Twins.get("baseline")
        for direction, sign in push.DIRECTIONS.items():
            r, rows = twin.run(0.4, direction, 3)
            self.assertAlmostEqual(r["impulse_applied_n_s"], sign * 0.4, places=12)
            t = list(csv.DictReader(io.StringIO(push.trace_csv(rows))))
            force = [float(x["force_n"]) for x in t]
            self.assertAlmostEqual(sum(force) * 0.005, sign * 0.4, places=9)
            # PUSH-POINT: one constant force for 50 ms, ten loop cycles.
            self.assertEqual(sum(1 for f in force if f), 10)
            self.assertEqual(len({f for f in force if f}), 1)


class Judge(unittest.TestCase):
    def test_without_motors_the_robot_falls_and_fails_ac1(self):
        r, rows = Twins.get("baseline").run(SMALL, "front", 1, motors=False)
        self.assertTrue(r["started"])
        self.assertTrue(r["fell"])
        self.assertFalse(r["acs"]["AC-1"])
        self.assertFalse(r["passed"])
        self.assertGreater(abs(float(rows[-1][2])), 45)

    def test_the_twin_starts_through_the_stand_and_the_self_test(self):
        r, rows = Twins.get("baseline").run(SMALL, "front", 1)
        self.assertEqual(r["selftest_result"], 0)
        phases = [x[1] for x in rows]
        self.assertEqual(phases[0], "stand")
        self.assertEqual(sorted(set(phases), key=phases.index), ["stand", "standup", "hold", "free"])
        modes = [int(x[10]) for x in rows if x[1] == "stand"]
        self.assertEqual(modes[0], 0)  # self-test first
        self.assertEqual(modes[-1], 1)  # then idle, motors off, on the stand
        self.assertEqual({int(x[10]) for x in rows if x[1] == "free"}, {2})

    def test_the_stand_pose_is_the_middle_of_stand_tilt(self):
        facts = push.plant_mod.load_facts()
        for deg_min, deg_max in ((facts["STAND-TILT"]["deg_min"], facts["STAND-TILT"]["deg_max"]), (31, 36)):
            with self.subTest(stand_tilt=(deg_min, deg_max)):
                stand = dict(facts["STAND-TILT"], deg_min=deg_min, deg_max=deg_max)
                twin = push.Twin(*support.build(), facts=dict(facts, **{"STAND-TILT": stand}))
                _, rows = twin.run(SMALL, "front", 1)
                tilts = {float(x[2]) for x in rows if x[1] == "stand"}
                self.assertEqual(tilts, {-(deg_min + deg_max) / 2})


class SmallPushes(unittest.TestCase):
    def test_baseline_meets_every_criterion_at_a_small_push(self):
        # The current release with no position term still meets all of AC-1 to AC-5 for a small enough push.
        twin = Twins.get("baseline")
        runs = [twin.run(0.12, d, s, trace=False)[0] for d in push.DIRECTIONS for s in twin.tests["seeds"]]
        self.assertEqual(len(runs), 40)
        for r in runs:
            with self.subTest(seed=r["seed"], direction=r["direction"]):
                self.assertTrue(r["passed"], push.verdict_line(r))

    def test_baseline_recovers_from_small_pushes(self):
        # Every seed, both directions: no fall, inside the guard, stable in time (AC-1, AC-3, AC-4, AC-5). Its
        # travel (AC-2) exceeds TRAVEL-LIMIT even here: the current release has no position term, which is hazard
        # HL-2 that REQ-RB1-007 is about, so AC-2 is not expected of the baseline.
        twin = Twins.get("baseline")
        runs = [twin.run(SMALL, d, s, trace=False)[0] for d in push.DIRECTIONS for s in twin.tests["seeds"]]
        self.assertEqual(len(runs), 40)
        for r in runs:
            with self.subTest(seed=r["seed"], direction=r["direction"]):
                self.assertEqual({k: r["acs"][k] for k in ("AC-1", "AC-3", "AC-4", "AC-5")},
                                 {"AC-1": True, "AC-3": True, "AC-4": True, "AC-5": True})
        self.assertGreater(max(r["travel_m"] for r in runs), twin.tests["travel_m"])


if __name__ == "__main__":
    unittest.main()
