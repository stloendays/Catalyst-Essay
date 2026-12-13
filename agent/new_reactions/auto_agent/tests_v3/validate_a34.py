"""A34 offline checks: feed priced from prices.json, records portable, nearest_record fallback, module id alias,
idaes scalar phase totals, flowsheet in model stages. The archived-run replay is tests_v3/replay_a34.py."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a34
import development_gate as gate
import kinetics_fit
import registry

HERE = Path(__file__).resolve().parents[1]
NH3 = {"product": "NH3", "nu": {"N2": -1, "H2": -3, "NH3": 2}}


def plant(feed, h2=0.179):
    return {"parts": {"feed": feed}, "physics": {"boundary": {"in_t_per_t": {"N2": 0.827, "H2": h2}}}}


class Model:
    def __init__(self, strict):
        self.strict = strict

    def plant_cost(self, rec):
        if self.strict:
            return {"cost_usd_per_t": 100.0 + rec["paper"].__len__()}
        return {"cost_usd_per_t": 100.0 + rec["T_K"] / 1e3}


class A34(unittest.TestCase):
    def test_version(self):
        self.assertTrue(gate.at_least(gate.VERSION, 34))
        self.assertTrue(a34.on(SimpleNamespace(amendment="A34")))
        self.assertFalse(a34.on(SimpleNamespace(amendment="A33")))

    def test_feed_price(self):
        with TemporaryDirectory() as tmp:
            self.assertEqual(a34.feed_price_failures(plant(537.0), NH3, tmp), [])
            bad = a34.feed_price_failures(plant(0.54), NH3, tmp)        # USD/kg used as USD/t
            self.assertEqual(len(bad), 1)
            self.assertIn("H2 0.179 t/t x 3.0 USD/kg = 537 USD/t", bad[0])
            self.assertEqual(a34.feed_price_failures({"parts": {"feed": 1.0}}, NH3, tmp), [])   # no boundary: skip

    def test_record_portability(self):
        recs = [dict(paper="p1", idx=0, T_K=700.0, P_bar=10.0, X=0.1, S=1.0, r=0.1, y_key=0.25, y_cofeed=0.75,
                     components=[["Ru", 1.0]], t_cycle_h=None, catalyst="Ru/C")]
        self.assertEqual(a34.portability_failures(Model(strict=False), recs), [])
        bad = a34.portability_failures(Model(strict=True), recs)
        self.assertEqual(len(bad), 1)
        self.assertIn("contract fields", bad[0])
        self.assertEqual(set(a34.portable(recs[0])), set(a34.RECORD_CONTRACT))

    def test_nearest_record_falls_back_to_the_record(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "records.csv").write_text("paper,catalyst,T_K,P_bar,X,r,y_key,usable\n"
                                                   "p1,Cu,500,50,0.05,0.2,0.25,True\n", encoding="utf-8")
            hit = kinetics_fit.nearest_record({"paper": "p1", "catalyst": "Cu", "T_K": 520}, 510, ws=tmp)
            self.assertEqual(hit["T_K"], 500.0)
            own = kinetics_fit.nearest_record({"catalyst": "In2O3", "T_K": 573.0, "P_bar": 50.0, "X": 0.05,
                                               "r": 0.3, "y_key": 0.15}, 573, ws=tmp)
            self.assertEqual((own["T_K"], own["r"]), (573.0, 0.3))
            self.assertIsNone(kinetics_fit.nearest_record({"catalyst": "x", "T_K": 573.0}, 573, ws=tmp))

    def test_module_alias(self):
        self.assertEqual(registry.canonical("unitops_equipment.catalyst_inventory"), "unitops.catalyst_inventory")
        self.assertIn("unitops.catalyst_inventory", registry.MODULES)
        registry.describe_module("unitops_equipment.catalyst_inventory")
        self.assertEqual(registry.canonical("unitops_equipment.no_such_function"), "unitops_equipment.no_such_function")

    def test_sources(self):
        src = (HERE / "idaes_adapter.py").read_text(encoding="utf-8")
        self.assertIn("if not isinstance(values,dict): continue", src)
        run = (HERE / "runner.py").read_text(encoding="utf-8")
        self.assertIn("allowed = set(allowed) | {\"submit_flowsheet\"}", run)
        bm = (HERE / "build_mode.py").read_text(encoding="utf-8")
        self.assertIn("a34.portability_failures(m, recs)", bm)
        self.assertIn("a34.feed_price_failures(ref", bm)


if __name__ == "__main__":
    unittest.main()
