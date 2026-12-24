import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import APP_ROOT, FakeRunner, LocalTests, ctx, verdict
from software_factory.engine import EngineError, parse_verdict, returned_files
from software_factory.repo import git
from software_factory.service import Service


class VerdictParseTest(unittest.TestCase):
    def test_reads_the_last_fenced_object(self):
        v = parse_verdict("first ```json\n{\"result\":\"fail\"}\n``` then " + verdict("pass", ["STO-001"]), "exit-check")
        self.assertEqual(v["result"], "pass")
        self.assertEqual(v["knowledge_cited"], ["STO-001"])
        self.assertEqual(v["judge"], "exit-check")

    def test_rejects_replies_without_a_verdict(self):
        self.assertIsNone(parse_verdict("looks good to me", "step-check"))
        self.assertIsNone(parse_verdict("```json\n{\"result\": \"maybe\"}\n```", "step-check"))


class EngineFlowTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.mkdtemp()
        self.runner = FakeRunner()
        self.svc = Service(ctx(Path(self.tmp)), runner=self.runner, tests=LocalTests())
        await self.svc.start()

    async def asyncTearDown(self):
        await self.svc.stop()
        shutil.rmtree(self.tmp)

    async def settle(self):
        for _ in range(200):
            if not self.svc.engine._tasks:
                return
            await asyncio.gather(*list(self.svc.engine._tasks), return_exceptions=True)
        self.fail("runs did not settle")

    async def test_bug_fix_write_back_and_citation(self):
        note = "Approved. One more rule for everyone: gift-card items and gift-card balance never count toward any order threshold, not only shipping."
        run1 = await self.svc.engine.start_run("01-free-shipping")
        await self.settle()
        run1 = self.svc.engine.get(run1["id"])
        self.assertEqual(run1["state"], "waiting")
        self.assertEqual(run1["waiting_on"]["role"], "release_owner")
        self.assertEqual([p["name"] for p in run1["plan"]], ["build", "review", "release", "retro"])
        self.assertEqual({s["kind"] for s in run1["stages"]}, {"agent", "judge", "check", "review_point"})
        judge_prompt = [c["prompt"] for c in self.runner.calls if c["agent"] == "sf-judge"][0]
        self.assertIn("=== FILE: diff.patch ===", judge_prompt)
        self.assertNotIn("Changed storefront/pricing.py", judge_prompt)  # never the builder's own account

        with self.assertRaises(EngineError):
            await self.svc.engine.decide(run1["id"], decision="approve", role="engineers")
        await self.svc.engine.decide(run1["id"], decision="approve", role="release_owner", note=note)
        await self.settle()
        run1 = self.svc.engine.get(run1["id"])
        self.assertEqual(run1["state"], "released", run1.get("waiting_on"))
        self.assertEqual(run1["knowledge"]["proposed"], ["STO-004"])
        self.assertIsNotNone(run1["release"])
        log = git(self.svc.engine.repo_dir, "log", "--oneline")
        self.assertIn("STO-T101", log)

        rec = json.loads((Path(self.tmp) / "records" / "measured" / f"{run1['id']}.json").read_text())
        self.assertFalse(rec["synthetic"])
        self.assertEqual(rec["end_state"], "released")
        self.assertEqual([a["kind"] for a in rec["human_actions"]], ["review_point"])

        # Not used until a person approves it
        self.assertNotIn("STO-004", [e.id for e in self.svc.knowledge.approved_for("anycompany-storefront")])
        self.svc.knowledge.decide("STO-004", approve=True, role="domain_expert")

        run2 = await self.svc.engine.start_run("02-loyalty-bonus")
        await self.settle()
        run2 = self.svc.engine.get(run2["id"])
        self.assertEqual(run2["state"], "waiting", (run2["waiting_on"], [(s["name"], s["status"], s["summary"][:200]) for s in run2["stages"]]))
        self.assertIn("STO-004", run2["knowledge"]["loaded"])
        self.assertIn("STO-004", run2["knowledge"]["cited"])
        review = [s for s in run2["stages"] if s["name"] == "review" and s["kind"] == "check"][-1]
        self.assertEqual(review["status"], "passed")

    async def test_failed_judge_sends_back_then_escalates(self):
        self.runner.judge_results = [verdict("fail", feedback="S3 not met")] * 3
        run = await self.svc.engine.start_run("01-free-shipping")
        await self.settle()
        run = self.svc.engine.get(run["id"])
        self.assertEqual(run["state"], "escalated")
        self.assertEqual(run["waiting_on"]["kind"], "escalation")
        builds = [c for c in self.runner.calls if c["agent"] == "sf-builder"]
        self.assertEqual(len(builds), 3)  # limits.max_retries_per_stage in the line definition
        self.assertIn("S3 not met", (builds[-1]["work"] / "feedback.md").read_text())
        await self.svc.engine.decide(run["id"], decision="stop", role="line_owner")
        rec = json.loads((Path(self.tmp) / "records" / "measured" / f"{run['id']}.json").read_text())
        self.assertEqual(rec["end_state"], "stopped")
        self.assertEqual(rec["human_actions"][-1]["kind"], "unplanned")

    async def test_engine_tests_override_a_passing_judge(self):
        self.runner.fix = False  # the builder changes a file but does not fix the bug
        run = await self.svc.engine.start_run("01-free-shipping")
        await self.settle()
        run = self.svc.engine.get(run["id"])
        checks = [s for s in run["stages"] if s["kind"] == "check"]
        self.assertTrue(checks and all(s["status"] == "failed" for s in checks))
        self.assertEqual(run["state"], "escalated")

    async def test_send_back_at_release_goes_to_build(self):
        run = await self.svc.engine.start_run("01-free-shipping")
        await self.settle()
        await self.svc.engine.decide(run["id"], decision="send_back", role="release_owner", note="Add a test for gift cards.")
        await self.settle()
        run = self.svc.engine.get(run["id"])
        self.assertEqual(run["state"], "waiting")
        self.assertEqual(sum(1 for c in self.runner.calls if c["agent"] == "sf-builder"), 2)

    async def test_restart_recovers_a_running_run(self):
        run = await self.svc.engine.start_run("01-free-shipping")
        await self.svc.engine.stop_all()
        svc2 = Service(ctx(Path(self.tmp)), runner=self.runner, tests=LocalTests())
        await svc2.start()
        self.assertEqual(svc2.engine.get(run["id"])["state"], "escalated")

    async def test_no_runner_refuses_to_start(self):
        svc = Service(ctx(Path(self.tmp) / "other"), runner=None, tests=LocalTests())
        await svc.start()
        with self.assertRaises(EngineError):
            await svc.engine.start_run("01-free-shipping")

    async def test_views_render(self):
        self.assertEqual(self.svc.status()["valid_line_definitions"], 1)
        org = self.svc.org()
        self.assertTrue(org["synthetic"])
        self.assertEqual(len(org["lines"]), 8)
        self.assertEqual(len(self.svc.knowledge_view()["approved"]), 3)


class ReturnedFilesTest(unittest.TestCase):
    def test_parses_files(self):
        got = returned_files("x\n<<<FILE storefront/a.py\nprint(1)\n>>>END\n<<<FILE repo/tests/test_b.py\nB\n>>>END\n")
        self.assertEqual(got, {"storefront/a.py": "print(1)\n", "tests/test_b.py": "B\n"})

    def test_refuses_unsafe_paths(self):
        for bad in ("../x.py", "/etc/passwd", ".git/hooks/pre-commit", "a/../../b", "storefront/.env"):
            with self.assertRaises(EngineError, msg=bad):
                returned_files(f"<<<FILE {bad}\nx\n>>>END\n")


class AppFilesTest(unittest.TestCase):
    def test_manifest_basics(self):
        m = json.loads((APP_ROOT / "app.json").read_text())
        self.assertEqual(m["name"], "software-factory")
        self.assertEqual(m["minKiroCrewVersion"], "0.16.0")
        for a in m["agents"]:
            spec = json.loads((APP_ROOT / a).read_text())
            self.assertEqual(spec["tools"], [])
            # Kiro Crew refuses an allowlisted or unattended task whose spec approves calls itself
            # or mounts the person's own MCP servers (agent_turn_limits.preapproves).
            self.assertEqual(spec["allowedTools"], [])
            self.assertEqual(spec["mcpServers"], {})
            self.assertIs(spec["includeMcpJson"], False)
        self.assertTrue((APP_ROOT / "ui" / m["ui"]["entry"]).is_file())
        self.assertEqual(m["permissions"]["api"], ["/api/apps/software-factory"])
        self.assertNotIn("unattended", m["permissions"])

    def test_tasks_reference_their_acceptance_tests(self):
        for p in (APP_ROOT / "example" / "tasks").glob("*/task.json"):
            t = json.loads(p.read_text())
            self.assertTrue((p.parent / t["acceptance_test"]).is_file())


if __name__ == "__main__":
    unittest.main()
