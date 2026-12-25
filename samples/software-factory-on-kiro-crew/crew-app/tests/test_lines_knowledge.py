import copy
import tempfile
import unittest
from pathlib import Path

import yaml

from helpers import APP_ROOT
from software_factory import knowledge as kb
from software_factory.lines import load_lines, load_policy, resolve, validate

SAMPLE_LINE = APP_ROOT.parent / "line-definitions" / "examples" / "anycompany-storefront.yaml"


class LineDefinitionTest(unittest.TestCase):
    def setUp(self):
        self.lines = load_lines(APP_ROOT / "lines", APP_ROOT / "policies")
        self.policies = {"factory-standard": load_policy(APP_ROOT / "policies" / "factory-standard.yaml")}

    def test_app_copy_matches_the_sample_example(self):
        self.assertEqual((APP_ROOT / "lines" / SAMPLE_LINE.name).read_text(), SAMPLE_LINE.read_text())

    def test_example_line_is_valid_and_resolves(self):
        line, why = resolve(self.lines, "line:storefront")
        self.assertIsNotNone(line, why)
        self.assertTrue(all(c.ok for c in line.checks), [c for c in line.checks if not c.ok])

    def test_each_rule_can_fail(self):
        base = self.lines[0].doc
        cases = {
            1: lambda d: d["owners"].pop("release_owner"),
            2: lambda d: d["loops"]["build"]["stages"].append({"name": "deploy"}),
            3: lambda d: d["review_points"].pop("design"),
            4: lambda d: d["guardrails"]["always_ask"].append("spend-money"),
            5: lambda d: d.update(end_state="<merged | released>"),
        }
        for rule, breaker in cases.items():
            doc = copy.deepcopy(base)
            breaker(doc)
            failed = [c.rule for c in validate(doc, self.policies) if not c.ok]
            self.assertIn(rule, failed, f"rule {rule} did not fail")

    def test_unknown_label_does_not_resolve(self):
        line, why = resolve(self.lines, "line:nowhere")
        self.assertIsNone(line)
        self.assertIn("no line definition", why)


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = kb.KnowledgeBase(Path(self.tmp.name))
        self.kb.ensure(seed_dir=APP_ROOT / "example" / "knowledge")

    def tearDown(self):
        self.tmp.cleanup()

    def proposal(self, **meta):
        m = {"title": "Gift cards never count", "applies_to": ["anycompany-storefront"], "source_correction": "a note"}
        m.update(meta)
        return kb.Entry(m, "Gift cards never count toward any threshold. For example 40.00 + a 25.00 gift card is 40.00.")

    def test_seed_entries_are_approved(self):
        self.assertEqual([e.id for e in self.kb.approved_for("anycompany-storefront")], ["STO-001", "STO-002", "STO-003"])

    def test_propose_then_approve(self):
        e = self.kb.propose(self.proposal(), line_id="anycompany-storefront", run_id="run-x")
        self.assertEqual(e.id, "STO-004")
        self.assertEqual(e.meta["status"], "proposed")
        self.assertNotIn("STO-004", [x.id for x in self.kb.approved_for("anycompany-storefront")])
        self.kb.decide("STO-004", approve=True, role="domain_expert")
        self.assertIn("STO-004", [x.id for x in self.kb.approved_for("anycompany-storefront")])
        self.assertFalse((Path(self.tmp.name) / "proposed" / "STO-004.md").exists())
        with self.assertRaises(ValueError):
            self.kb.decide("STO-004", approve=True, role="domain_expert")

    def test_reject_retires(self):
        e = self.kb.propose(self.proposal(), line_id="anycompany-storefront", run_id="run-x")
        self.kb.decide(e.id, approve=False, role="domain_expert", note="duplicate")
        self.assertEqual(self.kb.find(e.id)[0], "retired")

    def test_bad_proposals_are_refused(self):
        with self.assertRaises(ValueError):
            self.kb.propose(self.proposal(source_correction=""), line_id="anycompany-storefront", run_id="r")
        with self.assertRaises(ValueError):
            kb.parse("no header here")
        self.assertIsNone(self.kb.find("../../etc"))

    def test_render_round_trips(self):
        e = kb.parse((APP_ROOT / "example" / "knowledge" / "STO-001.md").read_text())
        self.assertEqual(kb.parse(kb.render(e)).meta, e.meta)
        self.assertEqual(yaml.safe_load(kb.render(e).split("---")[1])["id"], "STO-001")


if __name__ == "__main__":
    unittest.main()
