"""Offline A35 development and failure reproductions."""
import json
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a34
import a35
import development_gate

RX = {"nu": {"H2": -4, "CO2": -1, "CH4": 1, "H2O": 2}}


def output(cost=2000., fee=1775.):
    return dict(cost_usd_per_t=cost, parts=dict(feed=fee, other=cost-fee),
                physics=dict(boundary=dict(in_t_per_t={"H2": .5, "CO2": 2.75})))


class Checks(unittest.TestCase):
    def setUp(self):
        self.failures = {}
        self.audit = a35.RecordAudit(RX, Path(__file__).resolve().parents[1], self.failures)

    def test_version(self):
        self.assertTrue(development_gate.at_least(development_gate.VERSION, 35))   # A36 keeps the A35 checks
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

    def test_contract_matches_engineering_and_cost_validation(self):
        invalid = output()
        invalid["accounting"] = {"engineering": {"failures": ["inconsistent heat balance"]}}
        inconsistent = output()
        inconsistent["parts"]["other"] += 1
        for bad in (invalid, inconsistent):
            self.audit.check(SimpleNamespace(plant_cost=lambda rec: bad), {}, output(), "p#3")
        self.assertEqual(len(self.failures["record_portability"]), 2)
        self.assertEqual(self.audit.summary["paired"], 0)

    def test_heater_accounting(self):
        import a24
        import equipment_auto
        import lean_chem
        import registry
        import unitops
        ns = {}
        exec(lean_chem.skeleton({"units": [{"type": "furnace", "name": "heater"}]}), ns)
        heater = ns["UNIT_FUNCTIONS"][0]({
            "fired_heater": {"duty_GJ_per_t": 10., "efficiency": .8},
            "plant_cost_share": {"plant_cost_usd": 100., "share": .2}})
        self.assertEqual(heater["heat_duty_GJ_per_t"], 10.)
        self.assertEqual(heater["purchased_fuel_GJ_per_t"], 12.5)
        self.assertEqual(equipment_auto.fuel_purchase(heater), 12.5)
        a24.fuel_balance([heater], {})
        available = unitops.stream_lhv({"CO": .03})
        source = dict(name="purge", material_outlets_kmol_per_t={"tail": {"CO": .03}})
        flow = {"streams": [{"name": "tail", "from": "purge", "to": "heater", "species": ["CO"]}]}
        for amount in (available, 0.4 * available):
            f = unitops.fired_heater(1., amount, .8)
            self.assertEqual(set(f), set(registry.describe_module("unitops.fired_heater")["outputs"]))
            self.assertAlmostEqual(equipment_auto.fuel_purchase(f), 1.25-amount)
            unit = dict(f, name="heater", heat_duty_GJ_per_t=1., fuel_from_streams_GJ_per_t={"tail": amount})
            a24.fuel_balance([source, unit], flow)
            with self.assertRaisesRegex(ValueError, "total fired fuel"):
                a24.fuel_balance([source, dict(unit, purchased_fuel_GJ_per_t=0.)], flow)
        surplus = unitops.fired_heater(1., 2., .8)
        self.assertEqual(equipment_auto.fuel_purchase(surplus), 0.)
        self.assertEqual(surplus["surplus_internal_fuel_GJ_per_t"], .75)

    def test_combined_diagnostics(self):
        import a24
        import a26
        units = [dict(name="HX", type="heat_exchanger", cooling_duty_GJ_per_t=2., recovered_heat_GJ_per_t=1.),
                 dict(name="column", type="separation", heat_duty_GJ_per_t=3.,
                      thermal_service_ids={"heat_duty_GJ_per_t": "steam"})]
        with self.assertRaises(ValueError) as error:
            a24.thermal_owners({"units": units}, None)
        for term in ("HX.cooling_duty", "HX.recovered_heat", "steam"):
            self.assertIn(term, str(error.exception))
        split = dict(name="split", material_inlets_kmol_per_t={"unexpected": {"CO": 1.}},
                     material_outlets_kmol_per_t={"tail": {"H2": .1, "CO": .2}})
        flows = {"streams": [{"name": "gas", "from": "upstream", "to": "split", "species": ["CO"]},
                             {"name": "tail", "from": "split", "to": "heater", "species": ["CO"]}]}
        with self.assertRaises(ValueError) as error:
            a26.fuel_source_balance({"units": [split]}, flows, {"used_GJ_per_t": {"tail": 1.}})
        for term in ("gas", "unexpected", "H2", "tail"):
            self.assertIn(term, str(error.exception))

    def test_fixed_element_pricing(self):
        import a17_tools
        import a24
        file = Path(__file__).resolve().parents[1] / "prices.json"
        prices = json.loads(file.read_text(encoding="utf-8"))["prices"]
        for term, key in (("phosphorus", "metal_P"), ("P", "metal_P"), ("germanium", "metal_Ge"), ("Ge", "metal_Ge")):
            self.assertIn("prices.json:" + key, a17_tools.lookup_price(term, file))
        for el, expected in (("Na", .15 * 105.988 / 45.98), ("Li", 9 * 73.888 / 13.88),
                             ("Sr", 12_296_940 / 6_030_620 * 147.628 / 87.62),
                             ("Cs", 120 * 325.818 / (265.81 * .99)), ("C", 420_944_860 / 186_422_000)):
            self.assertAlmostEqual(prices["metal_" + el]["value"], expected)
            self.assertIn("prices.json:metal_" + el, a17_tools.lookup_price(el, file))
        p = 28_769_150 / 7_444_890
        replacement = {"catalyst_replacement_kg_per_t": 2.0}
        rec = {"components": [["P", 2.1], ["Ge", 0.44], ["Xx", 0.0]]}
        params = {"catalyst.assumed_price_usd_per_kg.Xx": 20}
        cost = a24.catalyst_cost(replacement, rec, params, prices, fixed_prices=True)
        self.assertAlmostEqual(cost["usd_per_t_product"], 2 * (20 + .021 * p + .0044 * 4100))
        rec = {"components": [["Xx", 1.0]]}
        with self.assertRaisesRegex(ValueError, "metal_Xx absent"):
            a24.catalyst_cost(replacement, rec, params, prices, fixed_prices=True)
        self.assertAlmostEqual(a24.catalyst_cost(replacement, rec, params, prices)["usd_per_kg_catalyst"], 20.2)

    def test_element_source_bound_to_exact_key(self):
        import a23
        import build_mode
        self.assertFalse(a35.revision_351("A35"))
        self.assertTrue(a35.revision_351("A35.1"))
        self.assertTrue(a35.revision_351("A36"))
        self.assertNotIn("assumed_price_usd_per_kg", a23.install(SimpleNamespace(amendment="A35.1")))
        with tempfile.TemporaryDirectory() as folder:
            ws = Path(folder)
            (ws / "prices.json").write_bytes((Path(__file__).resolve().parents[1] / "prices.json").read_bytes())
            header = "parameter,value,unit,type,source\n"
            stamp = ws / "build_version.json"
            for param in ("catalyst.assumed_price_usd_per_kg.Ge", "price.metal_Ge"):
                stamp.write_text('{"amendment":"A35"}')
                csv_file = ws / "sources.csv"
                csv_file.write_text(header + param + ",20,USD/kg,price_table,prices.json:catalyst_support_and_manufacturing")
                self.assertEqual(build_mode.price_failures(ws), [])
                stamp.write_text('{"amendment":"A35.1"}')
                self.assertIn("prices.json:metal_Ge", build_mode.price_failures(ws)[0])
                csv_file.write_text(header + param + ",4100,USD/kg,price_table,prices.json:metal_Ge")
                self.assertEqual(build_mode.price_failures(ws), [])

    def test_declared_heater_and_adsorption_capital(self):
        import equipment_auto as ea
        def kinds(u, current=True):
            return [i["kind"] for i in ea.unit_items(u, 4.125, declared_services=current)]
        heater = dict(name="trim", type="other", boundary_role="utilities", service="heating",
                      heat_duty_GJ_per_t=11.73, electricity_GJ_per_t=11.97)
        self.assertEqual(kinds(heater, False), ["heat_exchanger"])
        self.assertEqual(kinds(heater), ["fired_heater"])
        self.assertEqual(kinds(heater), kinds(dict(heater, boundary_role="reaction")))
        self.assertEqual(kinds(dict(heater, electricity_GJ_per_t=.2)), ["heat_exchanger"])
        self.assertEqual(kinds(dict(heater, heat_duty_GJ_per_t=0)), [])
        sep = dict(name="product PSA", type="separation", stages=8, energy_method="unitops.separator_energy",
                   feed={"kmol_per_t": 754, "P_bar": 20}, outlets=[{}, {}])
        self.assertIn("trays", kinds(sep, False))
        self.assertEqual(kinds(sep), kinds(dict(sep, stages=None)))
        self.assertTrue(kinds(sep) and set(kinds(sep)) == {"vessel_vertical"})
        self.assertEqual(kinds(dict(sep, name="purifier", computed_by=["unitops.psa_energy"])), kinds(sep))
        self.assertIn("trays", kinds(dict(sep, name="light ends column")))
        self.assertIn("trays", kinds(dict(sep, name="PSA feed distillation", reflux_ratio=1.0)))

    def test_descriptor_coverage_counts_solutions_only(self):
        import atomic_layer as al
        import numpy as np
        grid = np.linspace(-1, 1, 201)
        a = SimpleNamespace(DESCRIPTORS={"X": {"value": -.5}}, rate_from_descriptor=lambda d, rec: 2-d*d)
        rows = [al.effective_descriptor(a, grid, dict(catalyst="toy", r=r), "X") for r in (1.25, 2., 4., .5)]
        rankings = [(1, 1, 1), (2, 3, -1), (5, 4, 4), (3, 9, 2)]
        report = al.descriptor_support(rows, [{}], rankings, rows[2])
        self.assertEqual([report[k] for k in ("usable", "attempted", "matched", "above_peak",
                          "no_root_on_selected_branch", "no_metal_descriptor")], [5, 4, 2, 1, 1, 1])
        self.assertEqual(report["reference_multiplier"], 2)
        self.assertEqual(report["pairwise_matched_only"]["lab_vs_industrial"]["disagreements"], 1)
        self.assertEqual(report["pairwise_matched_only"]["atomic_vs_lab"]["denominator"], 1)
        empty = al.descriptor_support(rows[2:], [], rankings[2:], rows[3])
        self.assertEqual(empty["pairwise_matched_only"]["atomic_vs_lab"]["denominator"], 0)

    def test_traced_inventory_uses_kg_per_h(self):
        import equipment_auto as ea
        import model_isolation as mi
        import unitops_equipment as ue
        calc = mi._traced("catalyst_inventory", ue.catalyst_inventory)
        def validate(production, rate, gross=1.0, scaled=1.0):
            mi.start_trace()
            try:
                result = calc(production, rate, 0.8)
            finally:
                calls = mi.stop_trace()
            units = [dict(type="reactor", catalyst_kg=result["catalyst_kg"] * scaled)]
            engineering = dict(failures=[], reaction={"gross_product_t_per_t": gross})
            ea.inventory_balance(calls, units, 12.5, engineering)
            self.assertEqual(ea.trace_audit(calls, units, 12.5), ([], []))
            return engineering["failures"]
        self.assertFalse(validate(12500, 2))
        self.assertFalse(validate(15000, 2, 1.2))
        self.assertIn("12500", validate(12.5, 2)[0])
        self.assertTrue(validate(12.5 / 2, 0.8))
        self.assertFalse(validate(12.5, 2, scaled=1000))

    def test_selectivity_compression_is_a_diagnostic(self):
        def plant(rec):
            out = output()
            out["accounting"] = {"engineering": {"reaction": {"selectivity": {"actual_key_selectivity": .9}}}}
            return out
        model = SimpleNamespace(plant_cost=plant)
        self.audit.check(model, None, plant(None), "ref")
        for i, s in enumerate((.25, .25)):
            r = dict(S=s, catalyst=f"C{i}")
            self.audit.check(model, r, plant(r), str(i))
        self.assertNotIn("largest_shared", self.audit.selectivity_transfer())
        r = dict(S=.6, catalyst="C2")
        self.audit.check(model, r, plant(r), "last")
        t = self.audit.selectivity_transfer()
        self.assertEqual([t["records"], t["lab_values"], t["plant_values"]], [3, 2, 1])
        self.assertEqual(t["largest_shared"], dict(plant_S=.9, records=3, lab_S=[.25, .6], catalysts=3))
        self.assertFalse(any(self.failures.values()))

    def test_replay_retains_task_stoichiometry(self):
        import replay_a32
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            src = Path(a)
            (src / "ledger.json").write_text('{"reaction":"water synthesis (2 H2 + O2 -> 2 H2O)"}')
            (src / "build_version.json").write_text('{"version":"V3.6","amendment":"A34","reaction_key":"example"}')
            (src / "trace.jsonl").write_text('{"tool":"check_records","args":{"key":"O2","product":"H2O"}}')
            (src / "ocr").mkdir()
            (src / "ocr" / "paper.md").write_text("total pressure maintained at atmospheric pressure")
            h = replay_a32.harness(src, Path(b))
            self.assertEqual((h.ws / "ocr" / "paper.md").read_bytes(), (src / "ocr" / "paper.md").read_bytes())
            self.assertEqual(h._card_cfg(*h.card)["stoich"]["product_per_key"], 2.)

    def test_price_changes_and_choice_changes_are_distinct(self):
        m = SimpleNamespace(plant_cost=lambda rec: output(cost=2100 if rec["catalyst"] == "A" else 2000))
        for paper, costs in (("switch", [2000, 2100]), ("stable", [2200, 2100]), ("one", [2100])):
            for catalyst, price in zip(("A", "B"), costs):
                rec = dict(paper=paper, catalyst=catalyst)
                self.audit.check(m, rec, output(cost=price), paper)
        self.assertEqual(self.audit.choice_transfer(), dict(multi_candidate_papers=2, changed_first_choice=1,
                                                            examples=["switch"]))
        self.assertFalse(any(self.failures.values()))

    def test_matched_transfer_uses_declared_bounds_and_intact_groups(self):
        # A paper-specific fit and a shared selectivity floor can each change a local winner.
        params = {"selectivity.floor": .8, "price": 1}
        points = dict(T_K=500., P_bar=10., per_pass_conversion=.4)
        recs = [dict(paper="p", idx=i, catalyst=c, S=s) for i, (c, s) in enumerate([("A", .2), ("B", .6)])]
        rows = [dict(r, plant_T_K=500., plant_P_bar=10., per_pass=.4, cost=c) for r, c in zip(recs, [10., 12.])]
        ids = {("p", r["idx"]): r for r in recs}
        def evaluate(r):
            a = r["catalyst"] == "A"
            cost = (10. if "paper" in r else 15.) if a else 12.
            if a and params["selectivity.floor"] < .8:
                cost += 5
            point = dict(points)
            if a and params["selectivity.floor"] > .8:
                point["P_bar"] = 20.
            return dict(cost_usd_per_t=cost, operating=point)

        m = SimpleNamespace(PARAMS=params, reference=lambda:dict(cost_usd_per_t=10.), plant_cost=evaluate)
        ranges = [("selectivity.floor", .6, .9, "assumption"), ("price", .5, 2., "price_table")]
        out = a35.matched_transfer(m, [rows], ids, dict.fromkeys(ids, .8), ranges)
        self.assertEqual(out["summary"]["collapsed_S"], 1)
        self.assertEqual(out["reduced"]["changes"][0]["after"], ["b"])
        low, high = out["selectivity_endpoints"]
        self.assertEqual((low["changed"], low["comparable"]), (1, 1))
        self.assertAlmostEqual(low["max_extra_pct"], 25.)
        import a22
        focus = a22.focus(dict(parameters=[dict(parameter="selectivity.floor", cost_swing_pct=.2,
                                                 matched_changes=bool(low["changed"]))]))
        self.assertEqual(focus["items"][0]["tier"], "act")
        self.assertIsNone(high["max_extra_pct"])
        self.assertEqual((high["changed"], high["comparable"], len(high["excluded"])), (0, 0, 1))
        self.assertEqual(params, {"selectivity.floor": .8, "price": 1})

    def test_ties_and_invalid_costs_never_create_a_switch(self):
        rows = [dict(paper="p", idx=i, catalyst=str(i), S=.4, cost=10., plant_T_K=500., plant_P_bar=10.,
                     per_pass=.4) for i in range(2)]
        ids = {("p", r["idx"]): r for r in rows}
        params = {"selectivity.coeff": 0.}
        def evaluate(r):
            return dict(cost_usd_per_t=float("nan") if params["selectivity.coeff"] else 10.+int(r["catalyst"])*1e-10,
                        operating=dict(T_K=500., P_bar=10., per_pass_conversion=.4))
        m = SimpleNamespace(PARAMS=params, reference=lambda:dict(cost_usd_per_t=10.), plant_cost=evaluate)
        out = a35.matched_transfer(m, [rows], ids, dict.fromkeys(ids, .8), [("selectivity.coeff", 0., .1, "assumption")])
        self.assertEqual((out["summary"]["collapsed_S"], out["reduced"]["changed"]), (0, 0))
        self.assertEqual(len(out["selectivity_endpoints"]), 1)
        self.assertEqual(out["selectivity_endpoints"][0]["comparable"], 0)
        self.assertEqual(params["selectivity.coeff"], 0.)

    def test_atomic_checks(self):
        self.assertIn("check_atomic", a35.stage_additions("analysis"))
        self.assertNotIn("web_search", a35.stage_additions("feedback"))
        self.assertFalse(a35.stage_additions("report"))


if __name__ == "__main__":
    unittest.main()
