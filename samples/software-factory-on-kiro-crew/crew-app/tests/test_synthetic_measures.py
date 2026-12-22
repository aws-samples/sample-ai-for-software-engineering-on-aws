import json
import unittest

import helpers  # noqa: F401  (puts the backend on sys.path)
from software_factory import measures, synthetic


class SyntheticOrgTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.org = synthetic.generate()

    def test_fixed_seed_is_repeatable(self):
        self.assertEqual(json.dumps(synthetic.generate(), sort_keys=True), json.dumps(self.org, sort_keys=True))

    def test_shape(self):
        self.assertEqual(len(self.org["lines"]), 8)
        self.assertEqual({ln["team"] for ln in self.org["lines"]}, set(synthetic.TEAMS))
        self.assertTrue(all(r["synthetic"] for r in self.org["records"]))
        self.assertTrue(all(r["record_version"] == synthetic.RECORD_VERSION for r in self.org["records"]))

    def test_roles_only_no_people(self):
        allowed = {"product_owner", "engineers", "release_owner"}
        roles = {a["role"] for r in self.org["records"] for a in r["human_actions"]}
        self.assertTrue(roles <= allowed, roles)

    def test_low_coverage_line_is_greyed(self):
        m = measures.compute(self.org["records"], self.org["board"], line="platform-observability")
        self.assertLess(m["coverage"], measures.COVERAGE_THRESHOLD)
        self.assertTrue(m["autonomy_greyed"])
        self.assertIsNone(m["autonomy_trend"])

    def test_small_line_has_no_trend(self):
        m = measures.compute(self.org["records"], self.org["board"], line="fulfillment-returns")
        self.assertTrue(m["few_tasks"])
        self.assertIsNone(m["autonomy_trend"])

    def test_organization_view(self):
        m = measures.compute(self.org["records"], self.org["board"])
        self.assertGreaterEqual(m["coverage"], 0.9)
        self.assertFalse(m["autonomy_greyed"])
        self.assertEqual(len(m["weekly"]), synthetic.WEEKS)
        self.assertTrue(0 < m["autonomy_rate"] < 1)
        self.assertTrue(0.0 <= m["rework_rate"] <= 0.1)
        early = sum(w["autonomy_rate"] for w in m["weekly"][:3]) / 3
        late = sum(w["autonomy_rate"] for w in m["weekly"][-3:]) / 3
        self.assertGreater(late, early, "autonomy should rise as knowledge grows")

    def test_task_type_split(self):
        total = sum(measures.compute(self.org["records"], self.org["board"], task_type=t)["released"] for t, _ in synthetic.TASK_TYPES)
        self.assertEqual(total, measures.compute(self.org["records"], self.org["board"])["released"])

    def test_knowledge_tables(self):
        t = measures.knowledge_tables(self.org["records"], line="anycompany-storefront")
        self.assertTrue(t["most_used"])
        self.assertTrue(all(x["id"].startswith("STO-") for x in t["most_used"]))


if __name__ == "__main__":
    unittest.main()
