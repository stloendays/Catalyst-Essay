"""Offline A35 development and failure reproductions."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a34
import a35
import development_gate

RX = {"nu": {"H2": -4, "CO2": -1, "CH4": 1, "H2O": 2}}


def output(cost=2000., fee=1775.):
    return dict(cost_usd_per_t=cost, parts=dict(feed=fee),
                physics=dict(boundary=dict(in_t_per_t={"H2": .5, "CO2": 2.75})))


class Checks(unittest.TestCase):
    def setUp(self):
        self.failures = {}
        self.audit = a35.RecordAudit(RX, Path(__file__).resolve().parents[1], self.failures)

    def test_version(self):
        self.assertEqual(development_gate.VERSION, a35.VERSION)
        self.assertFalse(a35.on(SimpleNamespace(amendment="A34")))
        self.assertTrue(a35.on(SimpleNamespace(amendment=development_gate.VERSION)))

    def test_after_first_eight(self):
        def price(r):
            if r["catalyst"] == "C9":
                return output(cost=r["paper"])
            return output()
        m = SimpleNamespace(plant_cost=price)
        recs = [dict(paper="p", idx=i, catalyst=f"C{i}") for i in range(1, 10)]
        self.assertEqual(a34.portability_failures(m, recs), [])
        for rec in recs:
            self.audit.check(m, rec, output(), f"p#{rec['idx']}")
        self.assertEqual(self.audit.summary["paired"], 8)
        self.assertEqual(len(self.failures["record_portability"]), 1)
        self.assertIn("p#9", self.failures["record_portability"][0])

    def test_priced_feeds_and_units(self):
        self.assertEqual(self.audit.rates, {"H2": 3000, "CO2": 100})
        self.audit.check(None, None, output(fee=1775*.9), "reference")
        self.assertEqual(self.failures["feed_price"], [])
        m = SimpleNamespace(plant_cost=lambda rec: output(fee=276.5))
        self.audit.check(m, {}, output(fee=276.5), "p#2")
        self.assertEqual(len(self.failures["feed_price"]), 2)
        self.assertIn("contract", self.failures["feed_price"][1])

    def test_unpriced_inlet_is_visible_and_does_not_mask_priced_feed(self):
        a = a35.RecordAudit({"nu": {"H2": -3, "N2": -1, "NH3": 2}}, Path(__file__).parent, self.failures)
        bad = output(fee=.54)
        bad["physics"]["boundary"]["in_t_per_t"] = {"H2": .18, "N2": .84}
        a.check(None, None, bad, "reference")
        self.assertEqual(a.summary["unpriced_reactants"], ["N2"])
        self.assertEqual(len(a.fees), 1)
        self.assertIn("540", a.fees[0])

    def test_contract_finite(self):
        for cost in (float("inf"), float("nan"), 0., -1.):
            m = SimpleNamespace(plant_cost=lambda rec: output(cost))
            self.audit.check(m, {}, output(), "p#1")
        self.assertEqual(len(self.failures["record_portability"]), 4)
        self.assertEqual(self.audit.summary["paired"], 0)

    def test_evidence_change_is_not_a_failure(self):
        def price(rec):
            self.assertEqual(set(rec), set(a34.RECORD_CONTRACT))
            return output(2200)
        self.audit.check(SimpleNamespace(plant_cost=price), {"paper": "p"}, output(), "p#1")
        self.assertEqual(self.audit.summary["paired"], 1)
        self.assertAlmostEqual(self.audit.summary["max_relative_difference"], .1)
        self.assertEqual(self.audit.summary["largest"]["record"], "p#1")
        self.assertFalse(any(self.failures.values()))

    def test_atomic_checks(self):
        self.assertIn("check_atomic", a35.stage_additions("analysis"))
        self.assertNotIn("web_search", a35.stage_additions("feedback"))
        self.assertFalse(a35.stage_additions("report"))


if __name__ == "__main__":
    unittest.main()
