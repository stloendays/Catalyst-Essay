"""A31 records supported optional-source ranges during final report preparation."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a19
from tests_v3.validate_a28 import Harness


class CloseoutTests(unittest.TestCase):
    def test_only_current_bounded_optional_items_are_retained(self):
        low, high = dict(cost=722.24, energy=7.84), dict(cost=795.10, energy=14.89)
        with TemporaryDirectory() as d:
            ws = Path(d)
            h = Harness(ws, "A31")
            p = ws / "evidence_debt.json"
            items = [
                dict(item="separation.splitter_heat", low=2, high=8, cost_swing_pct=9.92,
                     low_result=low, high_result=high, status="open"),
                dict(item="separation.material_loss", low=.01, high=.1, cost_swing_pct=24.,
                     low_result=low, high_result=high, status="open"),
                dict(item="separation.missing_probe", low=2, high=8, cost_swing_pct=1.,
                     low_result=low, status="open"),
            ]
            p.write_text(json.dumps(dict(input_fingerprint="stale", items=items)), encoding="utf-8")
            self.assertEqual(a19.retain_bounded_debt(h), [])
            p.write_text(json.dumps(dict(input_fingerprint="inputs", items=items)), encoding="utf-8")
            self.assertEqual(a19.retain_bounded_debt(h), ["separation.splitter_heat"])
            kept, relevant, unprobed = json.loads(p.read_text(encoding="utf-8"))["items"]
            self.assertEqual(kept["status"], "kept_as_uncertainty")
            self.assertIn("tested range of 2 to 8", kept["note"])
            self.assertIn("14.9 GJ/t", kept["note"])
            self.assertEqual(relevant["status"], "open")
            self.assertEqual(unprobed["status"], "open")
            self.assertEqual(a19.retain_bounded_debt(h), [])

    def test_final_report_turns_allow_debt_and_workflow_tools(self):
        with TemporaryDirectory() as d:
            h = Harness(Path(d), "A31")
            h.closeout, h._turn = {"turn0": 0}, 11
            tools, notice = a19.closeout_write_only(h)
            self.assertIn("resolve_debts", tools)
            self.assertIn("revise_workflow", tools)
            self.assertIn("resolve_debts", notice)
            h.amendment = "A30"
            self.assertEqual(a19.closeout_write_only(h)[0], a19.WRITE_TOOLS)


if __name__ == "__main__":
    unittest.main()
