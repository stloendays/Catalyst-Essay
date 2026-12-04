"""Checks for the common bibliography, priced fresh inlets and nominal result reuse."""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a22_select
import build_mode
import fresh_feed
from tests_v3.validate_a28 import Harness
from tests_v3.validate_a29 import make_run


class RepeatabilityTests(unittest.TestCase):
    def test_fixed_start_accepts_only_eligible_rows_and_allows_later_queries(self):
        def paper(doi):
            return dict(doi=doi, title="Paper " + doi, year=2024, venue="Journal", cites=2, has_pdf=True, abstract="")

        with TemporaryDirectory() as folder:
            root = Path(folder)
            seed = root / "seed"
            seed.mkdir()
            rows = [paper("10.9999/one"), paper("10.9999/blocked")]
            (seed / "pdh.json").write_text(json.dumps({"candidates": rows}), encoding="utf-8")
            for i in (1, 2, 3):
                h = make_run(root / str(i), "A30")
                h.build, h.holdout = "pdh", {"dois": ["10.9999/blocked"]}
                with patch.dict(os.environ, {"A30_BIBLIOGRAPHY_DIR": str(seed)}), \
                     patch.object(a22_select, "POOL_DIR", root / f"pool_{i}"), \
                     patch.object(h, "t_search_papers", return_value=json.dumps([paper("10.9999/add")])) as search:
                    first = json.loads(h.b_search_papers(f"Different query {i}", "", 10 * i, 1990))
                    search.assert_not_called()
                    self.assertEqual([r["doi"] for r in first["results"]], ["10.9999/one"])
                    self.assertEqual(first["starting_bibliography"], 1)
                    second = json.loads(h.b_search_papers("specific gap", "", 4, 2010))
                    search.assert_called_once_with("specific gap", "", 4, 2010)
                    self.assertEqual([r["doi"] for r in second["results"]], ["10.9999/add"])
                self.assertNotIn("10.9999/blocked", (h.ws / "candidates.csv").read_text(encoding="utf-8"))

    def test_nominal_reuse_preserves_estimates_and_skips_model_calls(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            runs = {}
            for version in ("A29", "A30"):
                d = root / version
                d.mkdir()
                h = Harness(d, version)
                h._parameters = lambda: {"feed_price": dict(value=2, evidence=dict(type="assumption", low=2, high=3))}
                point = build_mode.run_sensitivity(h)
                saved = json.loads((d / "sensitivity.json").read_text(encoding="utf-8"))
                runs[version] = point, saved, h.model.plant_calls
            self.assertEqual(runs["A29"][:2], runs["A30"][:2])
            self.assertEqual(runs["A29"][2] - runs["A30"][2], 80)

    def test_feed_cost_uses_mass_boundary_and_one_active_price_per_commodity(self):
        prices = {"carbon_dioxide": dict(value=100, unit="USD/t"), "hydrogen": dict(value=3, unit="USD/kg")}
        boundary = {"in_t_per_t": {"CO2": 2.8, "H2": .5}}
        inputs = {"price.hydrogen": 2.0, "purchase_h2": 3.0, "recycle.H2": .8}
        parameters = {"hydrogen": ["price.hydrogen", "purchase_h2"]}
        flow = fresh_feed.account(boundary, prices, inputs, parameters)
        self.assertTrue(flow["complete"])
        self.assertAlmostEqual(flow["usd_per_t_product"], 1280.0)
        self.assertAlmostEqual(flow["inputs"]["H2"]["usd_per_t_product"], 1000.0)
        inputs["purchase_h2"] = 2.5
        with self.assertRaisesRegex(ValueError, "conflicting sensitivity"):
            fresh_feed.account(boundary, prices, inputs, parameters)
        partial = fresh_feed.account({"in_t_per_t": {"CO2": 2.8, "N2": .7}}, prices, inputs, parameters)
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["uncovered_species"], ["N2"])
        self.assertIsNone(partial["usd_per_t_product"])


if __name__ == "__main__":
    unittest.main()
