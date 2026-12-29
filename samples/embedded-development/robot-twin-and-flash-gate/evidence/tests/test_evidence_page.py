#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the evidence page generator (evidence/README.md). Python 3's standard library only:

    python3 evidence/tests/test_evidence_page.py

A synthetic results directory of a passing rerun (every check PASS, a confirmed flash, an approved test move) is made
for each test and changed one way; `fixtures/main-reference/` holds the real results of main's checks on the
reference project (fixtures/README.md).
"""

import contextlib
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

EVIDENCE = pathlib.Path(__file__).resolve().parent.parent
SAMPLE = EVIDENCE.parent
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(EVIDENCE))
import evidence_page as ep  # noqa: E402

COMMIT = "a1" * 20
TWIN = "rb1-twin-0123456789ab"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def result(check, verdict="PASS", tier="n/a", commit=COMMIT, summary="ok", **extra):
    return {"check": check, "verdict": verdict, "commit": commit, "local": False, "tier": tier, "inputs": {},
            "details": {}, "reasons": [] if verdict == "PASS" else [f"{check} reason"], "tools": {},
            "summary": summary, **extra}


def sbom(name, image_sha, packages):
    return {"spdxVersion": "SPDX-2.3", "name": name,
            "files": [{"fileName": "./image", "checksums": [{"algorithm": "SHA256", "checksumValue": image_sha}]}],
            "packages": [{"name": n, "versionInfo": v, "licenseConcluded": lic} for n, v, lic in packages]}


def passing(root):
    """A results directory of a passing rerun, as the checks and the bench write them."""
    r = root / "results"
    arts = r / "artifacts"
    arts.mkdir(parents=True)
    files = {"controller_image": b"controller image", "controller_elf": b"elf", "controller_map": b"map",
             "twin_library": b"host library"}
    names = {"controller_image": "rb1_fw.bin", "controller_elf": "rb1_fw.elf", "controller_map": "rb1_fw.map",
             "twin_library": "librb1_fil.so"}
    recorded = {}
    for key, data in files.items():
        (arts / names[key]).write_bytes(data)
        recorded[key] = {"path": str(arts / names[key]), "sha256": sha(data)}
    boot = sha(b"bootloader image")
    ctl = recorded["controller_image"]["sha256"]
    (arts / "rb1_fw.spdx.json").write_text(json.dumps(sbom("rb1-controller-image", ctl,
                                                           [("rb1-firmware", "1.0.0", "MIT-0")])))
    (arts / "bootloader.spdx.json").write_text(json.dumps(sbom("rb1-bootloader-image", boot,
                                                               [("mcuboot", "2.5.0", "Apache-2.0")])))
    res = {
        "build": result("build", details={"artifacts": recorded}),
        "static": result("static"),
        "unit": result("unit", tier="mock", summary="54 tests passed"),
        "size": result("size"),
        "trace": result("trace", inputs={"requirement.md": {"path": "/sample/knowledge/requirement.md",
                                                            "sha256": "f" * 64}}),
        "sbom": result("sbom", inputs={"controller_sbom": {"path": str(arts / "rb1_fw.spdx.json"),
                                                           "sha256": ep.c.sha256(arts / "rb1_fw.spdx.json")}}),
        "fidelity": result("fidelity", tier="simulation", commit=None,
                           inputs={"dataset_manifest": {"path": "/sample/twin/data/recorded-pushes/manifest.json",
                                                        "sha256": "d" * 64}},
                           details={"twin_version": TWIN, "pushes": [{"passed": True}] * 12,
                                    "max_peak_err_rel": 0.05, "max_stable_err_s": 0.1, "max_j_err_n_s": 0.02,
                                    "firmware": {"source_commit": COMMIT}}),
        # as checks/lib/check_twin.py records the library it tested: the candidate's build, outside the results
        "twin": result("twin", tier="simulation", commit=None,
                       inputs={"library": {"path": "/run-out/cand-a/build-host/librb1_fil.so",
                                           "sha256": recorded["twin_library"]["sha256"]}},
                       details={"twin_version": TWIN, "candidate": "cand-a",
                                "lib_sha256": recorded["twin_library"]["sha256"]}),
    }
    for name, data in res.items():
        (r / f"{name}.json").write_text(json.dumps(data))
    actions = [
        {"event": "request", "id": "f1", "action": "flash", "digest": "e" * 64, "requested_by": "rb1-team r1"},
        {"event": "decision", "id": "f1", "verdict": "approved", "action": "flash", "digest": "e" * 64, "by": "alice"},
        {"event": "flash", "id": "f1", "result": "confirmed", "trial": "confirmed", "sequence": 3,
         "kept": {"sequence": 3, "build_digest": ctl, "confirmed": True, "selftest": 0},
         "digests": {"manifest": "9" * 64, "payload": "e" * 64, "build": ctl}, "source_commit": COMMIT},
        {"event": "request", "id": "m1", "action": "move", "digest": ctl, "requested_by": "rb1-team r1"},
        {"event": "decision", "id": "m1", "verdict": "approved", "action": "move", "digest": ctl, "by": "alice"},
        {"event": "move", "id": "m1", "build_digest": ctl, "sequence": 3, "stopped": "at its time",
         "answer": {"frames": 40, "max_wheel_mm_s": 120, "motion_disabled_after": True}},
    ]
    (r / ep.ACTIONS).write_text("".join(json.dumps(a) + "\n" for a in actions))
    return r


def edit(r, name, **changes):
    p = r / f"{name}.json"
    data = json.loads(p.read_text())
    data.update(changes)
    p.write_text(json.dumps(data))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.r = passing(self.tmp)
        # no freeze record of the checkout decides a test: each test that needs one writes its own
        self.freeze = self.tmp / "frozen.json"
        old, ep.FREEZE_RECORD = ep.FREEZE_RECORD, self.freeze
        self.addCleanup(setattr, ep, "FREEZE_RECORD", old)

    def run_page(self, *extra, results=None):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = ep.main(["--results", str(results or self.r), *extra])
        page = (results or self.r) / "evidence.md"
        if not page.is_file():
            return rc, None
        with open(page, encoding="utf-8", newline="") as f:  # as written: a \r is not turned into a \n
            return rc, f.read()

    def row(self, page, check):
        return next(line for line in page.splitlines() if line.startswith(f"| `{check}` |"))

    def assert_refused(self, rc, page, err, words):
        self.assertEqual(rc, 1)
        self.assertIsNone(page)
        self.assertIn(words, err)

    def refused(self, *extra, results=None):
        stale = (results or self.r) / "evidence.md"
        if not stale.is_symlink() and (results or self.r).is_dir() and not (results or self.r).is_symlink():
            stale.write_text("a page from before")
        # a timeout: an input that blocks the read (a FIFO) must not hang the generator
        p = subprocess.run([str(EVIDENCE / "evidence-page.sh"), "--results", str(results or self.r), *extra],
                           capture_output=True, text=True, timeout=30)
        page = (results or self.r) / "evidence.md"
        return p.returncode, (page.read_text() if page.is_file() and not (results or self.r).is_symlink() else None), \
            p.stderr


class FullSet(Base):
    def test_a_passing_rerun_gives_every_section(self):
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        for heading in ("## Source and builds", "## Frozen requirement", "## The twin", "## Check results",
                        "## What each tier cannot show", "## Software bills of materials", "## Flashes and test moves",
                        "### Approvals of flashes, recoveries and test moves", "### Test moves", "## Integrity"):
            self.assertIn(heading, page)
        build = json.loads((self.r / "build.json").read_text())["details"]["artifacts"]
        self.assertIn(f"Source commit: `{COMMIT}`", page)
        self.assertIn(build["controller_image"]["sha256"], page)
        self.assertIn(build["twin_library"]["sha256"], page)
        for check in ("build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin"):
            self.assertIn("**PASS**", self.row(page, check))
        self.assertNotIn("`backtoback`", page)  # the model-based profile's check: only when its result is there
        self.assertIn(f"Twin version `{TWIN}`", page)
        self.assertIn("12 of 12 pushes", page)
        self.assertIn("J_err 0.02 N·s", page)
        self.assertIn("against synthetic recordings", page)
        self.assertIn("rb1-controller-image", page)
        self.assertIn("| mcuboot | 2.5.0 | Apache-2.0 |", page)
        self.assertIn("trial start **confirmed**", page)
        self.assertIn("the bootloader kept the new image (sequence 3)", page)
        self.assertIn("(the controller image of this rerun)", page)
        self.assertIn("| `f1` | flash | `eeeeeeeeeeee` | approved by alice |", page)
        self.assertIn("| `m1` | move |", page)
        self.assertIn("Move `m1`: approved by alice; ended at its time", page)
        self.assertIn("`requirement.md`: `" + "f" * 64 + "`", page)
        self.assertIn("d" * 64, page)  # the recorded pushes' manifest
        self.assertIn("5 file(s) of this results directory", page)

    def test_each_tier_says_what_it_cannot_show_in_the_scenario_pages_words(self):
        _, page = self.run_page()
        readme = " ".join((SAMPLE / "README.md").read_text().split())
        section = page.split("## What each tier cannot show")[1].split("\n## ")[0]
        for quote in ("The twin runs the host build, so it shows neither interrupt timing nor the controller's stack "
                      "use", "The emulator runs the Cortex-M build, but not real interrupt timing, sensors or motors.",
                      "Simulation and emulation results are never reported as device results.",
                      "It does not show that the robot is safe; that needs device evidence."):
            self.assertIn(quote, readme)
            self.assertIn(quote, section)
        for t in ep.TIERS:
            self.assertIn(f"- **{t}**:", section)

    def test_a_freeze_record_is_shown_with_whether_it_froze_what_trace_read(self):
        self.freeze.write_text(json.dumps({"status": "frozen", "approved": {"by": "alice", "at": "2026-12-01"},
                                           "files": {"requirement.md": "f" * 64}}))
        _, page = self.run_page()
        self.assertIn("approved by alice on 2026-12-01; its SHA-256 values are those trace.sh read.", page)
        self.freeze.write_text(json.dumps({"status": "frozen", "approved": {"by": "alice", "at": "2026-12-01"},
                                           "files": {"requirement.md": "0" * 64}}))
        _, page = self.run_page()
        self.assertIn("are **not** all those trace.sh read", page)


class AsTheFilesSay(Base):
    def test_fail_blocked_and_missing_are_shown_as_such(self):
        edit(self.r, "unit", verdict="FAIL", reasons=["test_guard_limit failed"], summary="1 test failed")
        edit(self.r, "twin", verdict="BLOCKED", reasons=["needs the twin"], summary="needs the twin")
        (self.r / "size.json").unlink()
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        self.assertIn("**FAIL**", self.row(page, "unit"))
        self.assertIn("**BLOCKED**", self.row(page, "twin"))
        self.assertIn("**missing** (no `size.json`)", self.row(page, "size"))
        self.assertNotIn("PASS", self.row(page, "size"))
        self.assertIn("Why `unit` is FAIL:\n\n- test_guard_limit failed", page)

    def test_the_real_fidelity_fail_of_main_is_shown_plainly(self):
        shutil.copy(SAMPLE / "twin" / "fidelity" / "last-run" / "fidelity.json", self.r / "fidelity.json")
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        self.assertIn("Fidelity verdict: **FAIL**", page)
        self.assertIn("11 of 12 pushes", page)
        self.assertIn("**FAIL**", self.row(page, "fidelity"))
        self.assertIn("not the commit of these results", page)  # replayed with the release firmware [VP §5]
        self.assertIn("another version than the fidelity result", page)

    def test_a_blocked_fidelity_without_a_twin_version_says_the_error_was_not_measured(self):
        edit(self.r, "fidelity", verdict="BLOCKED", details={}, summary="needs the twin")
        _, page = self.run_page()
        self.assertIn("Fidelity verdict: **BLOCKED**", page)
        self.assertIn("the twin's error was not measured", page)

    def test_a_returned_trial_start_shows_the_image_the_bootloader_kept(self):
        lines = (self.r / ep.ACTIONS).read_text().splitlines()
        flash = json.loads(lines[2])
        flash.update(result="reverted", trial="the board reset itself before the image confirmed",
                     kept={"sequence": 2, "build_digest": "b" * 64, "confirmed": True, "selftest": 0})
        lines[2] = json.dumps(flash)
        lines[4] = json.dumps({"event": "decision", "id": "m1", "verdict": "refused", "by": "alice"})
        lines.append(json.dumps({"event": "gate", "action": "move", "passed": False, "why": "not on its stand"}))
        (self.r / ep.ACTIONS).write_text("\n".join(lines) + "\n")
        _, page = self.run_page()
        self.assertIn("trial start **returned to the previous image**", page)
        self.assertIn("the bootloader kept the previous image (sequence 2", page)
        self.assertIn("| `m1` | move |", page)
        self.assertIn("refused by alice", page)
        self.assertIn("- move: not on its stand", page)

    def test_no_action_record_shows_no_flash_as_done(self):
        (self.r / ep.ACTIONS).unlink()
        _, page = self.run_page()
        self.assertIn("no flash or test move is shown, and none can be taken as done", page)

    def test_a_flash_of_another_build_is_marked(self):
        lines = (self.r / ep.ACTIONS).read_text().splitlines()
        flash = json.loads(lines[2])
        flash["digests"]["build"] = "c" * 64
        flash["source_commit"] = "b2" * 20
        lines[2] = json.dumps(flash)
        (self.r / ep.ACTIONS).write_text("\n".join(lines) + "\n")
        _, page = self.run_page()
        self.assertIn("**not** the controller image of this rerun", page)
        self.assertIn("(**another commit** than these results)", page)


class Tiers(Base):
    def test_every_result_carries_its_tier_and_none_is_above_its_check(self):
        edit(self.r, "unit", tier="device")
        edit(self.r, "twin", tier="emulation")
        edit(self.r, "static", tier="simulation")
        _, page = self.run_page()
        self.assertIn("| mock (the result says device; unit gives mock evidence at most) |", self.row(page, "unit"))
        self.assertIn("| simulation (the result says emulation;", self.row(page, "twin"))
        self.assertIn("| simulation |", self.row(page, "fidelity"))
        self.assertIn("n/a: source, build or knowledge, no test tier (the result says simulation;",
                      self.row(page, "static"))
        for check in ("build", "size", "trace", "sbom"):
            self.assertIn("| n/a: source, build or knowledge, no test tier |", self.row(page, check))
        table = page.split("## Check results")[1].split("## What each tier")[0]
        self.assertNotIn("| device", table)
        self.assertIn("Evidence tier: emulation (the emulated board)", page)

    def test_an_unknown_tier_is_not_labelled(self):
        edit(self.r, "unit", tier=None)
        _, page = self.run_page()
        self.assertIn("| not labelled |", self.row(page, "unit"))

    def test_backtoback_when_present_is_emulation_at_most(self):
        (self.r / "backtoback.json").write_text(json.dumps(result("backtoback", tier="device")))
        _, page = self.run_page()
        self.assertIn("| emulation (the result says device;", self.row(page, "backtoback"))


class Refusals(Base):
    def test_results_of_two_commits_are_refused(self):
        edit(self.r, "static", commit="b2" * 20)
        self.assert_refused(*self.refused(), "more than one commit")

    def test_a_symlinked_results_directory_is_refused(self):
        link = self.tmp / "link"
        link.symlink_to(self.r)
        rc, _, err = self.refused(results=link)
        self.assertEqual(rc, 1)
        self.assertIn("is a symbolic link", err)
        self.assertFalse((self.r / "evidence.md").exists())

    def test_a_link_at_the_page_or_its_temporary_name_is_not_written_through(self):
        for name in ("evidence.md.tmp", "evidence.md"):
            with self.subTest(name):
                victim = self.tmp / f"victim-{name}"
                victim.write_text("ORIGINAL")
                (self.r / name).symlink_to(victim)
                rc, page = self.run_page()
                self.assertEqual(rc, 0)
                self.assertEqual(victim.read_text(), "ORIGINAL")
                self.assertFalse((self.r / "evidence.md").is_symlink())
                self.assertIn("# Evidence page", page)
                self.assertFalse(os.path.lexists(self.r / "evidence.md.tmp"))
                (self.r / "evidence.md").unlink()

    def test_a_symlinked_result_file_is_refused(self):
        real = self.tmp / "unit-elsewhere.json"
        (self.r / "unit.json").rename(real)
        (self.r / "unit.json").symlink_to(real)
        self.assert_refused(*self.refused(), "unit.json is a symbolic link")

    def test_a_file_that_no_longer_has_its_recorded_sha256_is_refused(self):
        (self.r / "artifacts" / "rb1_fw.bin").write_bytes(b"another image")
        self.assert_refused(*self.refused(), "artifacts/rb1_fw.bin no longer has the SHA-256 build.json recorded")

    def test_an_sbom_changed_after_sbom_sh_recorded_it_is_refused(self):
        (self.r / "artifacts" / "rb1_fw.spdx.json").write_text("{}")
        self.assert_refused(*self.refused(), "artifacts/rb1_fw.spdx.json no longer has the SHA-256 sbom.json")

    def test_an_unreadable_result_is_refused_not_shown_as_missing(self):
        (self.r / "trace.json").write_text("{not json")
        self.assert_refused(*self.refused(), "trace.json cannot be read as JSON")

    def test_a_result_of_another_check_under_its_name_is_refused(self):
        (self.r / "twin.json").write_text(json.dumps(result("unit")))
        self.assert_refused(*self.refused(), "twin.json is not a result of checks/twin.sh")

    def test_a_usage_error_exits_2(self):
        p = subprocess.run([str(EVIDENCE / "evidence-page.sh")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        p = subprocess.run([str(EVIDENCE / "evidence-page.sh"), "--results", str(self.tmp / "none")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)


class CommitlessResults(Base):
    """Only fidelity and twin may record no commit. The three inputs of the non-author check of 682af48, on a copy of
    the real main-reference results: a source check's PASS without its commit is not that check's own result."""

    SOURCE = ("build", "static", "unit", "size", "trace", "sbom")

    def setUp(self):
        super().setUp()
        self.m = self.tmp / "main"
        shutil.copytree(FIXTURES / "main-reference", self.m, ignore=shutil.ignore_patterns("README.md"))

    def drop_commit(self, *checks):
        for name in checks:
            p = self.m / f"{name}.json"
            data = json.loads(p.read_text())
            data.pop("commit")
            p.write_text(json.dumps(data, indent=2) + "\n")
        if "build" in checks:  # size.sh and sbom.sh recorded build.json's SHA-256: that of the edited file now
            new = ep.c.sha256(self.m / "build.json")
            for name in ("size", "sbom"):
                p = self.m / f"{name}.json"
                data = json.loads(p.read_text())
                data["inputs"]["build_result"]["sha256"] = new
                p.write_text(json.dumps(data, indent=2) + "\n")

    def test_the_main_reference_results_as_they_are_still_give_a_page(self):
        rc, page = self.run_page(results=self.m)
        self.assertEqual(rc, 0)
        self.assertIn("Both recorded by `checks/build.sh` from this commit, verdict **PASS**.", page)

    def test_a_static_pass_without_its_commit_is_refused(self):
        self.drop_commit("static")
        self.assert_refused(*self.refused(results=self.m), "static.json is PASS and records no commit")

    def test_a_build_without_its_commit_is_refused_not_linked_to_the_others(self):
        self.drop_commit("build")
        self.assert_refused(*self.refused(results=self.m), "build.json is PASS and records no commit")

    def test_results_where_no_source_check_names_a_commit_are_refused(self):
        self.drop_commit(*self.SOURCE)
        self.assert_refused(*self.refused(results=self.m), "records no commit")

    def test_no_commit_anywhere_is_refused_even_when_all_are_blocked(self):
        for name in self.SOURCE:
            edit(self.m, name, verdict="BLOCKED")
        self.drop_commit(*self.SOURCE)
        self.assert_refused(*self.refused(results=self.m), "no result names the commit it judged")

    def test_a_blocked_source_check_may_have_no_commit(self):
        edit(self.m, "trace", verdict="BLOCKED", commit=None)
        rc, page = self.run_page(results=self.m)
        self.assertEqual(rc, 0)
        self.assertIn("**BLOCKED**", self.row(page, "trace"))

    def test_a_blocked_build_without_a_commit_is_not_said_to_come_from_this_commit(self):
        edit(self.m, "build", verdict="BLOCKED", commit=None)
        new = ep.c.sha256(self.m / "build.json")
        for name in ("size", "sbom"):
            data = json.loads((self.m / f"{name}.json").read_text())
            data["inputs"]["build_result"]["sha256"] = new
            (self.m / f"{name}.json").write_text(json.dumps(data))
        rc, page = self.run_page(results=self.m)
        self.assertEqual(rc, 0)
        self.assertNotIn("from this commit", page)
        self.assertIn("`checks/build.sh` names no commit (verdict **BLOCKED**): its digests are not linked", page)


class TwinBeforeFidelity(Base):
    def test_a_twin_pass_with_fidelity_not_pass_is_noted_and_both_shown_as_they_say(self):
        edit(self.r, "fidelity", verdict="FAIL", summary="11 of 12 pushes")
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        self.assertIn("**Note:** `twin.json` says PASS while the fidelity verdict is FAIL; checks/README.md says "
                      "`checks/twin.sh` is BLOCKED until `checks/fidelity.sh` passes.", page)
        self.assertIn("**PASS**", self.row(page, "twin"))
        self.assertIn("**FAIL**", self.row(page, "fidelity"))

    def test_no_note_when_fidelity_passed(self):
        _, page = self.run_page()
        self.assertNotIn("**Note:**", page)


class Rehearsal(Base):
    """The page reads nothing under rehearsal/ (the facilitators' answer keys), and names none of them."""

    SENTINEL = "EVIDENCE-PAGE-SENTINEL-do-not-print"

    def setUp(self):
        super().setUp()
        # A rehearsal/ of the test's own: the checkout's is never written (it may be mounted read-only).
        rehearsal = self.tmp / "rehearsal"
        rehearsal.mkdir()
        self.sentinel = rehearsal / "evidence-page-sentinel.txt"
        self.sentinel.write_text(self.SENTINEL + "\n")
        old, ep.REHEARSAL = ep.REHEARSAL, rehearsal
        self.addCleanup(setattr, ep, "REHEARSAL", old)

    def test_a_full_run_opens_no_file_under_rehearsal(self):
        opened = []
        sample = SAMPLE.resolve()
        allowed = [sample / "checks", sample / "evidence", sample / "README.md"]

        def hook(event, args):
            if event == "open" and isinstance(args[0], (str, bytes, pathlib.Path)):
                opened.append(os.fsdecode(args[0]))

        sys.addaudithook(hook)
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        self.assertTrue(opened)
        paths = [pathlib.Path(p).resolve() for p in opened]
        self.assertEqual([p for p in paths if sample / "rehearsal" in p.parents], [])
        # of the scenario folder, only what PR #83 mounts for the generator (evidence/README.md)
        self.assertEqual([p for p in paths if sample in p.parents
                          and not any(p == a or a in p.parents for a in allowed)], [])
        self.assertNotIn(self.SENTINEL, page)

    def test_an_artifact_linked_into_rehearsal_is_refused_and_not_read(self):
        (self.r / "artifacts" / "rb1_fw.bin").unlink()
        (self.r / "artifacts" / "rb1_fw.bin").symlink_to(self.sentinel)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, page = self.run_page()
        self.assertEqual(rc, 1)
        self.assertIsNone(page)
        self.assertNotIn(self.SENTINEL, err.getvalue())

    def test_an_action_record_under_rehearsal_is_refused(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, page = self.run_page("--actions", str(self.sentinel))
        self.assertEqual(rc, 1)
        self.assertIn("under rehearsal/", err.getvalue())
        self.assertNotIn(self.SENTINEL, err.getvalue())

    def test_the_page_and_the_generator_name_no_seeded_difficulty(self):
        _, page = self.run_page()
        for text in (page, (EVIDENCE / "evidence_page.py").read_text()):
            self.assertNotIn("seeded", text.lower())
            self.assertNotIn("rehearsal/seed-checks", text)


class MainReference(Base):
    """The real results of main's checks on the reference project (fixtures/main-reference/README.md)."""

    def test_the_real_results_give_a_page_with_their_own_verdicts(self):
        r = self.tmp / "main"
        shutil.copytree(FIXTURES / "main-reference", r, ignore=shutil.ignore_patterns("README.md"))
        rc, page = self.run_page(results=r)
        self.assertEqual(rc, 0)
        build = json.loads((r / "build.json").read_text())
        self.assertIn(f"Source commit: `{build['commit']}`", page)
        self.assertIn(build["details"]["artifacts"]["controller_image"]["sha256"], page)
        self.assertIn(build["details"]["artifacts"]["twin_library"]["sha256"], page)
        expected = {"build": "PASS", "static": "PASS", "unit": "PASS", "size": "PASS", "trace": "BLOCKED",
                    "sbom": "BLOCKED", "fidelity": "BLOCKED", "twin": "BLOCKED"}
        for check, verdict in expected.items():
            self.assertEqual(json.loads((r / f"{check}.json").read_text())["verdict"], verdict)
            self.assertIn(f"**{verdict}**", self.row(page, check))
        self.assertIn("| mock |", self.row(page, "unit"))
        self.assertIn("### Bootloader image: `bootloader.spdx.json` missing", page)
        self.assertIn("| newlib-nano | 4.4.0.20231231 | LicenseRef-newlib-per-file |", page)
        self.assertIn("the twin's error was not measured", page)
        self.assertIn("none can be taken as done", page)
        self.assertIn("2 file(s) of this results directory have the SHA-256", page)  # build.json, the SBOM
        self.assertIn("- `artifacts/rb1_fw.bin (build.json, controller_image)`", page)


def write_actions(r, entries):
    (r / ep.ACTIONS).write_text("".join(json.dumps(e) + "\n" for e in entries))


def actions(r):
    return [json.loads(line) for line in (r / ep.ACTIONS).read_text().splitlines()]


class TwinLibrary(Base):
    """Qiang's review of 9cea6c5, must-fix 1: the twin result names the library it tested (checks/lib/check_twin.py:
    `details.lib_sha256`, `details.candidate`, the input `library`); the page compares it with build.json's."""

    def other_library(self, verdict="PASS"):
        data = json.loads((self.r / "twin.json").read_text())
        data["verdict"] = verdict
        data["details"].update(lib_sha256="0" * 64, candidate="cand-other")
        data["inputs"]["library"] = {"path": "/run-out/build/build-host/librb1_fil.so", "sha256": "0" * 64}
        (self.r / "twin.json").write_text(json.dumps(data))

    def test_qiangs_reproduction_a_twin_pass_for_another_library_is_marked(self):
        self.other_library()
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        self.assertIn("| `twin` | **PASS** (**another library**) |", page)
        section = page.split("## The twin")[1].split("\n## ")[0]
        self.assertIn("**Note:** `checks/twin.sh` (PASS) tested candidate `cand-other`, library SHA-256 `" + "0" * 64,
                      section)
        self.assertIn("**That is not the host build of these results", section)

    def test_a_twin_fail_or_another_verdict_for_another_library_is_marked_too(self):
        for verdict in ("FAIL", "ERROR"):
            with self.subTest(verdict):
                self.other_library(verdict)
                _, page = self.run_page()
                self.assertIn(f"| `twin` | **{verdict}** (**another library**) |", page)

    def test_a_twin_result_that_names_no_library_is_marked(self):
        data = json.loads((self.r / "twin.json").read_text())
        data["details"].pop("lib_sha256")
        data["inputs"].pop("library")
        (self.r / "twin.json").write_text(json.dumps(data))
        _, page = self.run_page()
        self.assertIn("| `twin` | **PASS** (**tested library not recorded**) |", page)
        self.assertIn("It records no SHA-256 of the library it tested", page)

    def test_a_twin_whose_two_records_of_the_library_disagree_is_marked(self):
        data = json.loads((self.r / "twin.json").read_text())
        data["inputs"]["library"]["sha256"] = "0" * 64
        (self.r / "twin.json").write_text(json.dumps(data))
        _, page = self.run_page()
        self.assertIn("(**another library**)", self.row(page, "twin"))
        self.assertIn("(its input `library`: `" + "0" * 64 + "`)", page)

    def test_the_host_build_of_these_results_is_named_as_such(self):
        _, page = self.run_page()
        lib = json.loads((self.r / "build.json").read_text())["details"]["artifacts"]["twin_library"]["sha256"]
        self.assertIn(f"`checks/twin.sh` (PASS) tested candidate `cand-a`, library SHA-256 `{lib}`: the host build "
                      "of these results.", page)
        self.assertNotIn("another library", page)

    def test_a_blocked_twin_tested_no_library_and_gets_no_note(self):
        self.other_library("BLOCKED")
        _, page = self.run_page()
        self.assertNotIn("another library", page)


class Unreadable(Base):
    """Qiang's review of 9cea6c5, must-fix 2: an input that crashed or blocked the generator left the page from before.
    Every one is now a refusal (exit 1, no page), and none blocks (refused() runs with a timeout)."""

    def assert_no_page(self, words="refused"):
        rc, page, err = self.refused()
        self.assert_refused(rc, page, err, words)
        self.assertNotIn("Traceback", err)
        self.assertFalse(os.path.lexists(self.r / "evidence.md.tmp"))

    def test_a_fifo_result_is_refused_without_blocking(self):
        (self.r / "unit.json").unlink()
        os.mkfifo(self.r / "unit.json")
        self.assert_no_page("unit.json is not a regular file")

    def test_a_fifo_action_record_is_refused_without_blocking(self):
        (self.r / ep.ACTIONS).unlink()
        os.mkfifo(self.r / ep.ACTIONS)
        self.assert_no_page(f"{ep.ACTIONS} is not a regular file")

    def test_a_directory_as_a_result_is_refused(self):
        (self.r / "unit.json").unlink()
        (self.r / "unit.json").mkdir()
        self.assert_no_page("unit.json is not a regular file")

    def test_a_deeply_nested_result_is_refused(self):
        (self.r / "unit.json").write_text("[" * 200000 + "]" * 200000)
        self.assert_no_page("unit.json cannot be read as JSON")

    def test_a_details_list_is_refused(self):
        edit(self.r, "fidelity", details=["x"])
        self.assert_no_page("fidelity.json: details is a JSON list")

    def test_a_commit_list_is_refused(self):
        edit(self.r, "static", commit=["a"])
        self.assert_no_page("static.json: commit is a JSON list")

    def test_an_action_record_line_that_is_not_an_object_is_refused(self):
        with open(self.r / ep.ACTIONS, "a") as f:
            f.write("[]\n")
        self.assert_no_page("line 7 is not an entry of the action record")

    def test_an_action_record_that_is_not_utf8_is_refused(self):
        with open(self.r / ep.ACTIONS, "ab") as f:
            f.write(b'{"event": "\xff\xfe"}\n')
        self.assert_no_page(f"{ep.ACTIONS} is not UTF-8")

    def test_a_directory_as_the_action_record_is_refused(self):
        (self.r / ep.ACTIONS).unlink()
        (self.r / ep.ACTIONS).mkdir()
        self.assert_no_page(f"{ep.ACTIONS} is not a regular file")

    def test_a_dangling_link_as_the_action_record_is_refused(self):
        (self.r / ep.ACTIONS).unlink()
        (self.r / ep.ACTIONS).symlink_to(self.tmp / "gone.jsonl")
        self.assert_no_page(f"{ep.ACTIONS} is a symbolic link")

    def test_a_linked_action_record_is_refused(self):
        real = self.tmp / "elsewhere.jsonl"
        (self.r / ep.ACTIONS).rename(real)
        (self.r / ep.ACTIONS).symlink_to(real)
        self.assert_no_page(f"{ep.ACTIONS} is a symbolic link")

    def test_any_other_wrong_shape_is_a_refusal_not_a_traceback(self):
        entries = actions(self.r)
        entries[0]["id"] = ["not", "hashable"]
        write_actions(self.r, entries)
        self.assert_no_page("the results cannot be shown (TypeError")

    def test_an_empty_results_directory_is_refused(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        rc, page, err = self.refused(results=empty)
        self.assert_refused(rc, page, err, "no result names the commit it judged")


class OneLineEach(Base):
    """Qiang's review of 9cea6c5, suggestion 1: a value of a result or of the action record cannot start a line, end a
    table cell, open HTML or end a code span of the page."""

    def lines(self, page):
        return page.splitlines()  # \r, \u2028 and the other line breaks of Python count

    def test_a_newline_in_the_commit_writes_no_heading(self):
        forged = COMMIT + "\n## Sign-off: APPROVED"
        for name in ("build", "static", "unit", "size", "trace", "sbom"):
            edit(self.r, name, commit=forged)
        rc, page = self.run_page()
        self.assertEqual(rc, 0)
        self.assertFalse([x for x in self.lines(page) if x.startswith("## Sign-off")])

    def test_a_newline_in_the_fidelity_verdict_writes_no_second_verdict(self):
        edit(self.r, "fidelity", verdict="FAIL\nFidelity verdict: **PASS** (ok).")
        _, page = self.run_page()
        self.assertEqual([x for x in self.lines(page) if x.startswith("Fidelity verdict:")],
                         ["Fidelity verdict: **FAIL Fidelity verdict: **PASS** (ok).** (ok)."])

    def test_a_carriage_return_in_a_reason_writes_no_table_row(self):
        edit(self.r, "unit", verdict="FAIL", reasons=["x\r| `unit` | **PASS** | mock | ok |"])
        _, page = self.run_page()
        self.assertNotIn("\r", page)
        self.assertEqual([x for x in self.lines(page) if x.startswith("| `unit` |")], [self.row(page, "unit")])
        self.assertIn("**FAIL**", self.row(page, "unit"))

    def test_action_fields_are_escaped_like_the_results(self):
        entries = actions(self.r)
        entries[0]["id"] = entries[1]["id"] = "f1|x"
        entries[5]["stopped"] = "at its time`</pre><b>forged</b>\u2028## Sign-off"
        entries[4]["by"] = "alice\rbob"
        write_actions(self.r, entries)
        _, page = self.run_page()
        for raw in ("</pre>", "<b>", "\u2028", "\r"):
            self.assertNotIn(raw, page)
        self.assertFalse([x for x in self.lines(page) if x.startswith("## Sign-off")])
        row = next(x for x in self.lines(page) if x.startswith("| `f1"))
        self.assertEqual(row.replace("\\|", "").count("|"), 5)  # four cells
        self.assertIn("ended at its time'&lt;/pre>&lt;b>forged&lt;/b> ## Sign-off;", page)


class ActionRecord(Base):
    """Qiang's review of 9cea6c5, suggestion 2: what the bench's action record holds (bench/lib/gate.py,
    bench/console.py) is shown, and nothing it does not hold."""

    def test_an_approved_flash_killed_after_its_write_started_is_not_no_flash(self):
        entries = actions(self.r)[:2] + [{"event": "write", "id": "f1", "slot": "secondary", "stage": "started"}]
        write_actions(self.r, entries)
        _, page = self.run_page()
        self.assertNotIn("No flash in the action record", page)
        self.assertIn("- Flash `f1`: approved by alice; **no outcome recorded**; its write had started", page)
        self.assertIn("At the end of the record the board runs an image that is not known: the write of `f1` started",
                      page)

    def test_a_recovery_after_the_flash_is_shown_and_the_image_it_restored(self):
        entries = actions(self.r) + [
            {"event": "gate", "action": "recover", "passed": False, "why": "no backup x.bin"},
            {"event": "request", "id": "r1", "action": "recover", "digest": "7" * 64, "requested_by": "console"},
            {"event": "decision", "id": "r1", "verdict": "approved", "action": "recover", "digest": "7" * 64,
             "by": "alice"},
            {"event": "write", "id": "r1", "stage": "read back", "sha256": "7" * 64, "matches": True},
            {"event": "recover", "id": "r1", "kind": "backup", "result": "restored", "swap": ["none"],
             "kept": {"sequence": 2, "build_digest": "b" * 64, "confirmed": True, "selftest": 0},
             "backup": "20261229T100000-f1-aaaaaaaaaaaa.bin", "by": "alice"}]
        write_actions(self.r, entries)
        _, page = self.run_page()
        self.assertIn("### Recoveries", page)
        self.assertIn("- Recovery `r1`: approved by alice; **restored** from backup "
                      "`20261229T100000-f1-aaaaaaaaaaaa.bin`; the board runs sequence 2, build `" + "b" * 64, page)
        self.assertIn("the bootloader kept the new image (sequence 3); later, recovery `r1` changed the image", page)
        self.assertIn("At the end of the record the board runs sequence 2, build `" + "b" * 64 + "` (recovery `r1`)",
                      page)
        self.assertIn("| `r1` | recover |", page)
        self.assertIn("- recover: no backup x.bin", page)

    def test_the_physical_gates_list_of_conditions_is_written_as_text(self):
        write_actions(self.r, actions(self.r) + [
            {"event": "gate", "action": "flash", "digest": "e" * 64, "stage": "before the request", "passed": False,
             "why": ["the motion switch is on", "the robot is moving"]}])
        _, page = self.run_page()
        self.assertIn("- flash: the motion switch is on; the robot is moving", page)
        self.assertNotIn("['", page)

    def test_a_returned_re_flash_of_the_same_build_is_not_the_new_image(self):
        entries = actions(self.r)
        entries[2].update(result="reverted", trial="not confirmed in time")  # kept: the same sequence and build
        write_actions(self.r, entries)
        _, page = self.run_page()
        self.assertNotIn("kept the new image", page)
        self.assertIn("the bootloader kept the previous image (sequence 3, build `", page)
        self.assertIn("the same build and sequence as this flash (a re-flash): the new copy was not confirmed", page)


class Integrity(Base):
    """Qiang's review of 9cea6c5, suggestion 3."""

    def test_deleted_artifacts_do_not_print_their_digests_as_present(self):
        (self.r / "artifacts" / "rb1_fw.bin").unlink()
        (self.r / "artifacts" / "librb1_fil.so").unlink()
        _, page = self.run_page()
        for label in ("Controller build", "Host build"):
            line = next(x for x in page.splitlines() if x.startswith(f"- {label}"))
            self.assertIn("**the file is not in this results directory** (not checked)", line)

    def test_a_controller_sbom_of_another_image_is_marked(self):
        p = self.r / "artifacts" / "rb1_fw.spdx.json"
        p.write_text(json.dumps(sbom("rb1-controller-image", "3" * 64, [("rb1-firmware", "1.0.0", "MIT-0")])))
        data = json.loads((self.r / "sbom.json").read_text())
        data["inputs"]["controller_sbom"]["sha256"] = ep.c.sha256(p)  # as if sbom.sh had judged this one
        (self.r / "sbom.json").write_text(json.dumps(data))
        _, page = self.run_page()
        self.assertIn("**This SBOM does not describe the controller build of these results", page)
        self.assertNotIn("That is the controller build of these results.", page)

    def test_the_controller_sbom_of_this_build_says_so(self):
        _, page = self.run_page()
        self.assertIn("That is the controller build of these results.", page)

    def test_a_moved_directory_without_build_json_still_checks_what_sbom_sh_recorded(self):
        m = self.tmp / "main"
        shutil.copytree(FIXTURES / "main-reference", m, ignore=shutil.ignore_patterns("README.md"))
        (m / "build.json").unlink()
        sb = m / "artifacts" / "rb1_fw.spdx.json"
        sb.write_text(sb.read_text().replace("rb1", "rb2"))
        self.assert_refused(*self.refused(results=m), "artifacts/rb1_fw.spdx.json no longer has the SHA-256 sbom.json")

    def test_recorded_files_outside_the_results_are_listed_not_skipped_silently(self):
        _, page = self.run_page()
        section = page.split("## Integrity")[1]
        self.assertIn("Recorded outside this results directory, not read here", section)
        self.assertIn("- `trace.json` `requirement.md`: `/sample/knowledge/requirement.md`", section)

    def test_a_linked_artifacts_directory_is_refused_even_when_no_result_records_a_file_in_it(self):
        for name in ("build", "sbom"):
            (self.r / f"{name}.json").unlink()
        (self.r / "artifacts").rename(self.tmp / "artifacts-elsewhere")
        (self.r / "artifacts").symlink_to(self.tmp / "artifacts-elsewhere")
        self.assert_refused(*self.refused(), "artifacts/ is a symbolic link")


class OnlyItsParts(Base):
    """PR #83 gives the generator's container only checks/, evidence/ and README.md of the scenario folder, read-only
    (evidence/README.md). A copy of the scenario with only those three gives the same page."""

    def test_the_generator_runs_with_only_checks_evidence_and_the_scenario_page(self):
        s = self.tmp / "scenario"
        s.mkdir()
        skip = shutil.ignore_patterns("__pycache__", "results", "work")
        for part in ("checks", "evidence"):
            shutil.copytree(SAMPLE / part, s / part, ignore=skip, symlinks=True)
        shutil.copy(SAMPLE / "README.md", s / "README.md")
        if (s / "checks" / "frozen.json").exists():
            (s / "checks" / "frozen.json").unlink()  # as in Base: no freeze record of the checkout decides the page
        self.assertEqual(sorted(p.name for p in s.iterdir()), ["README.md", "checks", "evidence"])
        p = subprocess.run([str(s / "evidence" / "evidence-page.sh"), "--results", str(self.r)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        copy = (self.r / "evidence.md").read_text()
        (self.r / "evidence.md").unlink()
        _, page = self.run_page()
        self.assertEqual(copy, page)


if __name__ == "__main__":
    unittest.main(verbosity=1)
