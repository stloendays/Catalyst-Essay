"""A27.1 regressions for the scientific comparisons and isolated unit calculations."""
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a27
import a22
import build_mode
import idaes_adapter as adapter
from validate_a27 import RX, plant_cost, row
from validate_a22 import R, _model, _series


def measurement(value, unit):
    return dict(value=value, unit=unit, qualifier="=")


class Decisions(unittest.TestCase):
    def test_cost_bridge_requires_both_endpoints_to_close(self):
        lab = dict(cost=100, part_feed=80, part_catalyst=20)
        plant = dict(cost=90, part_feed=65, part_catalyst=25)
        self.assertEqual(a27.cost_bridge(lab, plant)["delta_usd_per_t"], {"feed":15, "catalyst":-5})
        self.assertEqual(a27.cost_bridge(dict(lab, cost=101), dict(plant, cost=91))["status"], "incomplete accounts")
        self.assertEqual(a27.cost_bridge(lab, {"cost":90, "part_feed":90})["status"], "incomplete accounts")

    def test_temperature_series_requires_matching_controls(self):
        wrong = _model(lambda r, tp: r["r"] * math.exp(-150e3 / R * (1 / tp - 1 / r["T_K"])))
        wrong._a27_research = wrong._compare_transfer_conditions = True
        recs = [dict(r, lab_pressure_reported=True) for r in _series("p", "sample", 40e3, 1e3, [550, 600, 650, 700, 750])]
        self.assertTrue(a22.transfer_failures(wrong, recs, wrong.reference())[1])
        self.assertEqual(wrong._temperature_transfer_coverage["compared_catalysts"], 1)
        for i, r in enumerate(recs):
            r["sv"] = f"{i + 1} h^-1"
        self.assertFalse(a22.transfer_failures(wrong, recs, wrong.reference())[1])
        self.assertEqual(wrong._temperature_transfer_coverage["untested"], [dict(paper="p", catalyst="sample")])

    def test_contact_basis_and_crossover(self):
        contact = build_mode.chain.comparison_mass_contact
        self.assertEqual(contact(measurement(100, "mg"), measurement(20, "sccm")), (.005, "standard"))
        self.assertEqual(contact(measurement(.2, "g"), measurement(.04, "L/min")), (.005, "reported"))
        self.assertEqual(contact(measurement(.1, "g"), measurement(1200, "mL(STP) h⁻¹")), (.005, "STP"))
        self.assertEqual(contact(measurement(1, "mg"), measurement(8, "mol/h")), (None, None))
        fast = row(1, "fast", 12., .78, mass_contact_g_min_ml=.005, flow_volume_basis="standard")
        cheap = row(2, "selective", 8., .98, mass_contact_g_min_ml=.005, flow_volume_basis="standard")
        m = SimpleNamespace(plant_cost=plant_cost, REACTION=RX)
        def decide(rows):
            return a27.matched_choices(m, rows, amendment=a27.DECISION_VERSION)
        result = decide([fast, cheap])
        target = result["example"]["property_test"]["equal_cost_target"]
        self.assertLess(abs(plant_cost(dict(cheap, S=target["value"]))["cost_usd_per_t"] - fast["cost"]), 1e-6)
        self.assertEqual(result["groups_with_mass_contact"], 1)
        self.assertIn("within the measured range", "\n".join(a27.report_lines(result)))
        for difference in (dict(mass_contact_g_min_ml=.01), dict(flow_volume_basis="reported"),
                           dict(mass_contact_g_min_ml=None)):
            self.assertEqual(decide([fast, dict(cheap, **difference)])["groups"], 0)
        self.assertEqual(a27.matched_choices(m, [fast, dict(cheap, mass_contact_g_min_ml=.01)])["groups"], 1)
        discontinuous = lambda r: cheap["cost"] if r["S"] > .88 else fast["cost"] + 10
        self.assertIsNone(a27._equal_cost_target("selectivity", cheap, fast, fast["cost"] + 10, discontinuous))

    def test_total_pressure_and_checkpoint(self):
        chain = build_mode.chain
        with TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws/"ocr").mkdir()
            (ws/"extracted").mkdir()
            (ws/"extracted"/"paper.json").write_text('{"records":[]}')
            path = ws/"ocr"/"paper.md"
            path.write_text("20 vol% C₃H₈ in Ar with the total pressure maintained at atmospheric pressure.", encoding="utf-8")
            h = build_mode.BuildMixin()
            h.amendment, h.ws, h.card = a27.DECISION_VERSION, ws, ("C3H8", "C3H6", "none")
            before = h._fingerprint()
            for n in ("fig_cost_breakdown.tweak_keys.json", "fig_ranking.tweak_keys.json"):
                (ws/n).write_text('{"rendered":true}')
            self.assertEqual(h._fingerprint(), before)
            ctx = chain.total_pressure_evidence(path, "C3H8")
            self.assertEqual(chain.resolve_lab_pressure(.203, .2, ctx)[0], 1.01325)
            for p, y in ((.203, .4), (1.01325, .2), (.5, .2), (.203, None)):
                self.assertEqual(chain.resolve_lab_pressure(p, y, ctx), (p, None))
            self.assertEqual(chain.total_pressure_evidence(path, "CO2"), {})
            with path.open("a", encoding="utf-8") as fp:
                fp.write("\n20 vol% C3H8 at a total pressure of 2 bar.")
            self.assertEqual(chain.total_pressure_evidence(path, "C3H8"), {})
            self.assertNotEqual(h._fingerprint(), before)


class Solver(unittest.TestCase):
    def test_outage_and_compact_tool(self):
        spec = dict(name="heater", type="heat_exchanger", T_in_K=320, T_out_K=350, P_in_bar=1,
                    inlet_kmol_per_t={"N2": 1}, heat_duty_GJ_per_t=.001)
        ref = dict(physics=dict(units=[spec]))
        with TemporaryDirectory() as tmp, patch.object(adapter, "run", return_value=dict(ok=False, error="ipopt unavailable")) as run:
            h = build_mode.BuildMixin()
            h.amendment, h.ws, h.build_version = a27.DECISION_VERSION, Path(tmp), "V3.6-hybrid-workflow"
            h._load_model = lambda: ref
            compact = json.loads(h.b_idaes_check())
            full = json.loads((h.ws/"idaes_check.json").read_text())
            self.assertFalse(compact["ok"])
            self.assertEqual(compact["units"], {"NOT_COVERED": 1})
            self.assertEqual(full["unit_coverage"]["heater"]["reason"], "ipopt unavailable")
            self.assertTrue(run.call_args.args[0]["isolate_unit_failures"])
            run.assert_called_once()

    def test_independent_idaes_units(self):
        heater = dict(name="before", type="Heater", T_in_K=320., T_out_K=400., P_in_bar=1, feed={"N2": 1.})
        cold = dict(heater, name="cold", T_out_K=253.15)
        dependent = dict(heater, name="depends", inlet_from="cold")
        rx = dict(name="rx", type="StoichiometricReactor", T_in_K=873.15, T_out_K=873.15, P_in_bar=2.,
                  feed={"C3H8": 100.}, nu_list=[{"C3H8": -1., "C3H6": 1., "H2": 1.}], extents_kmol_per_t=[30.])
        specs = [heater, cold, dependent, dict(heater, name="bad", feed={"unknown": 1.}), rx,
                 dict(rx, name="double", feed={"C3H8": 200.}, extents_kmol_per_t=[60.]),
                 dict(rx, name="impossible", extents_kmol_per_t=[120.]), dict(heater, name="after")]
        out = adapter.run(dict(units=specs, isolate_unit_failures=True))
        if not out.get("ok") and "unit_issues" not in out:
            if any(x in out.get("error", "") for x in ("cannot find", "No such file", "FileNotFoundError",
                                                       "ModuleNotFoundError", "ipopt unavailable")):
                self.skipTest(out["error"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["solver_status"], "partial")
        issues = {i["name"]: i for i in out["unit_issues"]}
        self.assertIn("253.15", issues["cold"]["reason"])
        self.assertEqual(issues["depends"]["status"], "NOT_COVERED")
        self.assertEqual({k for k, v in issues.items() if v["status"] == "FAILED"}, {"bad", "impossible"})
        solved = {u["name"]: u for u in out["units"]}
        self.assertEqual(set(solved), {"before", "rx", "double", "after"})
        self.assertAlmostEqual(solved["before"]["heat_duty_GJ_per_t"], solved["after"]["heat_duty_GJ_per_t"])
        self.assertAlmostEqual(solved["rx"]["outlet_kmol_per_t"]["C3H6"], 30., places=6)
        self.assertTrue(math.isclose(solved["double"]["heat_duty_GJ_per_t"], 2 * solved["rx"]["heat_duty_GJ_per_t"], rel_tol=1e-8))


if __name__ == "__main__":
    unittest.main(verbosity=2)
