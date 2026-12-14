"""A36 offline checks: species data, prices and the reaction registry for ODHE, OCM, propylene oxidation and glycerol
dehydration."""
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "holdout"), str(HERE.parent)]   # HERE.parent holds chain.py
import physics_gate as pg  # noqa: E402
import unitops  # noqa: E402
import unitops_equipment as ue  # noqa: E402

NEW = ("CH2CHCHO", "HOCH2CHOHCH2OH", "CH2CHCOOH", "CH3COOH", "CH3COCH2OH", "CH3CHO", "HCHO", "CH3CH2CHO", "CH2CHCH2OH",
       "CH3COCH3")


def cp(species, T):
    row = next(r for r in pg.SHOMATE[species] if r[0] <= T <= r[1])
    a, b, c, d, e = row[2][:5]
    t = T / 1000
    return a + b * t + c * t * t + d * t**3 + e / t / t


class Species(unittest.TestCase):
    def test_new_species_complete(self):
        for s in NEW:
            self.assertIn(s, pg.THERMO)
            self.assertIn(s, pg.SHOMATE)
            self.assertIn(s, unitops.LHV_MJ_PER_KG)
            self.assertIn(s, unitops.LATENT_KJ_PER_MOL)
            self.assertAlmostEqual(cp(s, 298.15), pg.THERMO[s][2], delta=0.05)
        self.assertEqual(pg.formula_mw("CH2CHCHO"), pg.formula_mw("C3H4O"))
        self.assertEqual(pg.formula_mw("HOCH2CHOHCH2OH"), pg.formula_mw("C3H8O3"))

    def test_reaction_enthalpies(self):
        cases = {  # kJ/mol at 298.15 K, gas phase; literature values from NIST/CRC formation enthalpies
            "ODHE": ({"C2H6": -1, "O2": -0.5, "C2H4": 1, "H2O": 1}, -105.5, 2),
            "OCM to ethane": ({"CH4": -2, "O2": -0.5, "C2H6": 1, "H2O": 1}, -175.8, 2),
            "propylene to acrolein": ({"C3H6": -1, "O2": -1, "CH2CHCHO": 1, "H2O": 1}, -342.0, 6),
            "propylene to acrylic acid": ({"C3H6": -1, "O2": -1.5, "CH2CHCOOH": 1, "H2O": 1}, -592.0, 6),
            "glycerol to acrolein": ({"HOCH2CHOHCH2OH": -1, "CH2CHCHO": 1, "H2O": 2}, 13.0, 6),
        }
        for name, (nu, ref, tol) in cases.items():
            self.assertAlmostEqual(pg.reaction_dH(nu, 298.15) / 1000, ref, delta=tol, msg=name)

    def test_high_temperature_cp_on_trc(self):
        # TRC ideal-gas tables (thermo TRCIG): the A16 fits overstated these by 3-9 %
        trc = {"C2H6": (115.8, 122.6), "C3H8": (165.3, 174.5), "C3H6": (137.2, 144.4), "CH3OH": (85.0, 89.5),
               "C2H5OH": (135.9, 142.6)}
        for s, (c900, c1000) in trc.items():
            self.assertAlmostEqual(cp(s, 900), c900, delta=0.006 * c900, msg=s)
            self.assertAlmostEqual(cp(s, 1000), c1000, delta=0.006 * c1000, msg=s)
        for s in ("C2H6", "C3H8", "C3H6", "CH2CHCHO"):
            pg.species_thermo(s, 1123.15)        # OCM reactor temperature is inside the fitted range
        h1, h2 = pg.species_thermo("C2H6", 999.9)[0], pg.species_thermo("C2H6", 1000.1)[0]
        self.assertLess(abs(h2 - h1), 50, "enthalpy continuous across the 1000 K segment boundary")

    def test_wide_range_vapour_pressure(self):
        for s, T, p in (("C2H4", 250, 23.277), ("C3H6", 320, 19.324), ("HOCH2CHOHCH2OH", 500, 0.16033),
                        ("CH2CHCHO", 330, 1.1596), ("CH3COOH", 400, 1.3204)):
            self.assertAlmostEqual(ue.antoine_psat(s, T)["P_sat_bar"], p, delta=0.001 * p, msg=s)
        self.assertIn("webbook", ue.antoine_psat("H2O", 300)["source"], "NIST rows keep priority")
        k = ue._k_values({"C2H4": 1.0, "C3H6": 1.0}, 300.0, 20.0)
        self.assertEqual(k["C2H4"], 1e12, "ethylene above its critical point behaves like methane")
        self.assertLess(k["C3H6"], 1.0)


class Prices(unittest.TestCase):
    def test_entries(self):
        prices = json.loads((HERE / "prices.json").read_text(encoding="utf-8"))["prices"]
        for key in ("ethane", "ethylene", "propylene", "oxygen", "glycerol_crude"):
            e = prices[key]
            self.assertEqual(e["unit"], "USD/t")
            self.assertTrue(e["low"] <= e["value"] <= e["high"] and e["source"])

    def test_every_new_reactant_priced(self):
        import a35
        import fresh_feed
        for nu in ({"C2H6": -1, "O2": -0.5, "C2H4": 1, "H2O": 1}, {"CH4": -2, "O2": -1, "C2H4": 1, "H2O": 2},
                   {"C3H6": -1, "O2": -1, "CH2CHCHO": 1, "H2O": 1}, {"HOCH2CHOHCH2OH": -1, "CH2CHCHO": 1, "H2O": 2}):
            audit = a35.RecordAudit({"nu": nu}, HERE, {})
            self.assertEqual(audit.summary["unpriced_reactants"], [], nu)
        self.assertAlmostEqual(fresh_feed.per_tonne("CH4", {"unit": "USD/GJ"}), 55.5)
        self.assertIsNone(fresh_feed.per_tonne("H2", {"unit": "USD/GJ"}))
        out = fresh_feed.account({"in_t_per_t": {"C2H6": 1.2, "O2": 0.6}}, json.loads(
            (HERE / "prices.json").read_text(encoding="utf-8"))["prices"], {}, {})
        self.assertTrue(out["complete"])


class Registry(unittest.TestCase):
    def test_files_and_roles(self):
        import development_gate
        import reactions
        self.assertEqual(reactions.check(), [])
        self.assertEqual(development_gate.DEVELOPMENT, {"pdh": False, "ch4": True})
        self.assertEqual(set(reactions.keys("test", "historical")), {"nh3dec", "nh3", "meoh"})
        self.assertEqual(reactions.keys("test", "new"), ("odhe", "ocm", "acro_c3", "acro_gly"))
        self.assertTrue(set(reactions.keys("test")) <= development_gate.BLIND)
        for k, v in reactions.REACTIONS.items():
            self.assertEqual(reactions.key_of(v["question"]), k)

    def test_cards_and_holdouts(self):
        import a22
        import reactions
        for k in reactions.keys("test", "new"):
            card = json.loads((HERE / "task_cards" / f"{k}.json").read_text(encoding="utf-8"))
            self.assertEqual(card["reaction_key"], k)
            self.assertIn(card["product"]["species"], pg.THERMO)
            self.assertIn("task card", a22.card_text(card))
            self.assertIn("type=assumption with source 'task_card.json'", a22.card_text(card))   # gate-consistent
            hold = json.loads((HERE / "holdout" / f"{k}.json").read_text(encoding="utf-8"))
            self.assertTrue(hold["dois"] and hold["keyword_sets"] and hold["targets"])
            for t in hold["targets"].values():
                self.assertTrue(t["value"] > t["bound"] >= 0 and t["source"] and "tol" not in t)   # formula only
                if t["quantity"].startswith("boundary_in:"):
                    self.assertIn(t["quantity"].split(":", 1)[1], pg.THERMO)
                else:
                    self.assertIn(t["quantity"], ("total_cost", "capex_usd_per_t_y"))
            self.assertEqual(hold["pass_rule"]["min_within"], len(hold["targets"]))
            self.assertEqual(hold["price_basis"]["price_year"], 2024)

    def test_target_scoring(self):
        import evaluate_builds
        hold = json.loads((HERE / "holdout" / "acro_gly.json").read_text(encoding="utf-8"))
        ref = dict(balances=dict(capacity_t_per_y=40000.0), parts={}, cost_usd_per_t=1.0,
                   physics=dict(boundary=dict(in_t_per_t={"HOCH2CHOHCH2OH": 2.2})))
        ref["cost_usd_per_t"] = 900.0
        scored = evaluate_builds.evaluate_targets(ref, hold["targets"])
        g = scored["glycerol per t acrolein"]
        self.assertTrue(g["within"])
        self.assertAlmostEqual(g["tol_abs"], 0.3 * (2.12 - g["bound"]))
        self.assertFalse(scored["plant cost 2024 USD per t acrolein"]["within"])     # 900 vs 802.9 +- 91.5
        ref["physics"]["boundary"]["in_t_per_t"]["HOCH2CHOHCH2OH"] = 2.30
        self.assertFalse(evaluate_builds.evaluate_targets(ref, hold["targets"])["glycerol per t acrolein"]["within"])
        nh3dec = json.loads((HERE / "holdout" / "nh3dec.json").read_text(encoding="utf-8"))
        self.assertTrue(all("bound" not in t for t in nh3dec["targets"].values()), "historical targets frozen")

    def test_atomic_report_only(self):
        import reactions
        import a18_state
        self.assertEqual(reactions.flags("odhe"), ["--atomic", "--atomic-report-only"])
        self.assertEqual(reactions.flags("nh3"), ["--atomic"])
        import tempfile
        ws = Path(tempfile.mkdtemp())
        (ws / "model_check.json").write_text('{"passed": true}')
        (ws / "atomic_check.json").write_text('{"passed": false}')
        h = SimpleNamespace(ws=ws, atomic=True, atomic_report_only=False, _fingerprint=lambda: None)
        self.assertFalse(a18_state.checks_passed(h))
        h.atomic_report_only = True
        self.assertTrue(a18_state.checks_passed(h), "a failed atomic check does not block a report-only build")

    def test_campaign_tasks(self):
        import run_a36_new_campaign as new
        c = SimpleNamespace(order=new.Campaign.order)
        prior = json.loads((HERE / "holdout" / "PREREG_A352_BLIND3.json").read_text(encoding="utf-8"))
        tasks = new.Campaign.tasks(c, prior)
        self.assertEqual(list(tasks), ["odhe", "ocm", "acro_c3", "acro_gly"])
        self.assertTrue(all("optimize_design" in t["reaction"] and t["flags"] == ["--atomic", "--atomic-report-only"]
                            for t in tasks.values()))


class Disabled(unittest.TestCase):
    """A36 (user 2026-12-14): a reaction can switch off catalyst property groups it does not need."""

    REC = dict(S=0.8, X=0.2, r=0.5, y_key=0.2, y_cofeed=0.1, P_bar=1.0, T_K=853.0, t_cycle_h=100.0,
               components=[["B", 1.0]], catalyst="c")

    def model(self, uses_life):
        def plant_cost(rec):
            life = float(rec["t_cycle_h"]) if uses_life else 1.0
            return dict(cost_usd_per_t=500.0 / rec["S"] + 10.0 / float(rec["r"]) + 5.0 / life)
        return SimpleNamespace(plant_cost=plant_cost)

    def test_card_and_validation(self):
        import a22
        import reactions
        self.assertEqual(a22.disabled({}), ())
        with self.assertRaises(ValueError):
            a22.disabled({"disabled_properties": ["selectivity"]})
        self.assertEqual(reactions.disabled("acro_c3"), ("stability",))
        self.assertEqual(reactions.disabled("acro_gly"), ())
        self.assertTrue(all(reactions.disabled(k) == () for k in reactions.keys("test", "historical")))

    def test_model_must_not_read_disabled_field(self):
        import a22
        for uses, n in ((True, 1), (False, 0)):
            m = self.model(uses)
            ref = dict(record=self.REC, cost_usd_per_t=m.plant_cost(self.REC)["cost_usd_per_t"])
            self.assertEqual(len(a22.disabled_failures(m, ref, ("stability",))), n)
        broken = SimpleNamespace(plant_cost=lambda rec: dict(cost_usd_per_t=1.0 / (len(rec["components"]) or 0)))
        self.assertIn("fails", a22.disabled_failures(broken, dict(record=self.REC, cost_usd_per_t=1.0), ("metal",))[0])

    def test_analysis_skips_disabled_groups(self):
        import a22_metrics
        m = self.model(False)
        rec = dict(self.REC, S=0.7, r=0.4, components=[["Bi", 2.0]])
        one = a22_metrics.one_factor(m, self.REC, ("stability", "activity"))
        self.assertEqual(set(one["changes_usd_per_t"]), {"selectivity +0.01"})
        cf = a22_metrics.counterfactual(m, self.REC, rec, ("stability",))
        self.assertEqual(set(cf["contributions_usd_per_t"]), {"selectivity", "activity", "metal"})
        self.assertAlmostEqual(sum(cf["contributions_usd_per_t"].values()), cf["difference"], places=6)
        va = a22_metrics.variance_attribution(m, self.REC, [rec, dict(rec, S=0.6), dict(rec, r=0.3)], disabled=("metal",))
        self.assertNotIn("metal", va)


class Oxidation(unittest.TestCase):
    """A36.1 oxidation pack."""

    def test_flammability_envelope(self):
        f = ue.flammability
        self.assertTrue(f({"CH4": 0.10, "O2": 0.189, "N2": 0.711}, 298.15, 1.0)["inside"])     # methane in air
        self.assertFalse(f({"CH4": 0.03, "O2": 0.204, "N2": 0.766}, 298.15, 1.0)["inside"])    # below the LFL
        self.assertFalse(f({"CH4": 0.30, "O2": 0.147, "N2": 0.553}, 298.15, 1.0)["inside"])    # beyond the UFL
        self.assertFalse(f({"CH4": 0.10, "O2": 0.10, "N2": 0.80}, 298.15, 1.0)["inside"])      # below the LOC (12 %)
        hot = f({"CH4": 0.03, "O2": 0.204, "N2": 0.766}, 1000.0, 1.0)
        self.assertTrue(hot["inside"] and hot["LFL_pct"] < 3.0, "the LFL falls with temperature")
        self.assertFalse(f({"C2H6": 0.20, "O2": 0.12, "H2O": 0.68}, 853.15, 1.0)["inside"])    # fuel-rich steam-diluted
        self.assertFalse(f({"H2": 0.5, "N2": 0.5}, 600.0, 10.0)["inside"])                    # no oxygen

    def test_asu_and_tubes(self):
        self.assertAlmostEqual(ue.air_separation(4.5, 250)["power_GJ_per_t"], 4.05)
        with self.assertRaises(ValueError):
            ue.air_separation(4.5, 100)
        t = ue.cooled_multitubular(100.0, 600.0, 560.0, 150.0)
        self.assertAlmostEqual(t["area_m2"], 100e9 / 3600 / (150 * 40), places=6)
        with self.assertRaises(ValueError):
            ue.cooled_multitubular(100.0, 600.0, 598.0, 150.0)

    def plant(self, **reactor):
        base = dict(T_K=853.15, P_bar=1.0, feed_mol_frac={"C2H6": 0.20, "O2": 0.12, "H2O": 0.68},
                    inlet_kmol_per_t={"C2H6": 50.0, "O2": 30.0, "H2O": 170.0}, heat_duty_GJ_per_t=-4.0)
        base.update(reactor)
        return dict(physics=dict(reactor=base, boundary=dict(in_t_per_t={"C2H6": 1.2}), units=[]))

    def test_checks(self):
        import a36
        self.assertTrue(a36.on(SimpleNamespace(amendment="A36.1")) and not a36.on(SimpleNamespace(amendment="A36")))
        none = a36.check(dict(physics=dict(reactor=dict(feed_mol_frac={"CO2": 0.25, "H2": 0.75}, T_K=500, P_bar=50))))
        self.assertFalse(any(none.values()), "no O2 in the feed: inactive")
        ref = self.plant()
        rise = a36.adiabatic_rise(ref["physics"]["reactor"])
        self.assertGreater(rise, 150)
        out = a36.check(ref)
        self.assertEqual(out["flammability"], [])
        self.assertEqual(len(out["oxidation_heat_removal"]), 1)
        ok = self.plant(heat_removal=dict(type="multitubular_molten_salt", U_W_m2K=150.0, coolant_T_K=830.0))
        self.assertEqual(a36.check(ok)["oxidation_heat_removal"], [])
        ocm = self.plant(T_K=1123.15, P_bar=10.0, feed_mol_frac={"CH4": 0.6, "O2": 0.2, "N2": 0.2},
                         heat_removal=dict(type="fluidized_bed"))
        self.assertEqual(len(a36.check(ocm)["flammability"]), 1)
        ocm["physics"]["reactor"]["flammability_basis"] = dict(measures="distributed O2 feed", source="https://doi.org/10.1/x")
        self.assertEqual(a36.check(ocm)["flammability"], [])
        both = self.plant(heat_removal=dict(type="fluidized_bed"))
        both["physics"]["boundary"]["in_t_per_t"]["O2"] = 0.6
        both["physics"]["units"] = [dict(name="Air separation unit", type="separation", power_GJ_per_t=4.0)]
        self.assertEqual(len(a36.check(both)["oxygen_supply"]), 1)
        both["physics"]["boundary"]["in_t_per_t"].pop("O2")
        both["physics"]["units"][0]["power_GJ_per_t"] = 0
        self.assertEqual(len(a36.check(both)["oxygen_supply"]), 1)


class MultiProductDeactivation(unittest.TestCase):
    """A36.2 multi-product selectivity and deactivation / regeneration."""

    def extracted_record(self, **extra):
        import chain
        nil = {"value": None, "unit": None, "qualifier": "missing"}
        num = lambda v, u: {"value": v, "unit": u, "qualifier": "="}   # noqa: E731
        x = {k: nil for k, v in chain.FIELDS_MP.items() if v is chain.NUM}
        x.update(entry_label="e", catalyst_name="HY(3.5)", components=[], feed_composition=None,
                 space_velocity_basis="unknown", product_rate_basis="per_g_catalyst", data_source_type="table",
                 location="Table 3", page=5, temperature=num(325, "C"), pressure=num(1, "bar"),
                 key_reactant_fraction=num(0.05, "mol/mol"), key_conversion=num(60, "%"),
                 product_selectivity=num(40, "%"), product_rate=num(0.5, "g/g/h"),
                 byproduct_selectivities=[{"species": "acetaldehyde", "selectivity": num(21.6, "%")},
                                          {"species": "Coke", "selectivity": num(20, "%")}],
                 selectivity_basis="carbon", deactivation_constant=num(5.659e-2, "min-1"), deactivation_order=1)
        x.update(extra)
        return x

    def test_extraction_profile_and_normalise(self):
        import chain
        import tempfile
        self.assertEqual(chain.profile(False), (chain.EXTRACT_PROMPT, chain.SCHEMA), "A36 cache keys unchanged")
        self.assertIn("byproduct_selectivities", chain.SCHEMA_MP["properties"]["records"]["items"]["required"])
        ws = Path(tempfile.mkdtemp())
        (ws / "extracted").mkdir()
        (ws / "extracted" / "p1.json").write_text(json.dumps({"records": [self.extracted_record()], "notes": ""}))
        cfg = {"stoich": {"key": "HOCH2CHOHCH2OH", "product": "CH2CHCHO", "product_per_key": 1.0},
               "species": {"HOCH2CHOHCH2OH": {"MW": 92.09}, "CH2CHCHO": {"MW": 56.06}},
               "lab_feed": {"default_y_key": None, "default_ratio": {}}, "multiproduct": True}
        rows, _ = chain.normalise(ws, cfg)
        r = rows[0]
        self.assertEqual(json.loads(r["S_by"]), {"CH3CHO": 0.216, "coke": 0.2})
        self.assertAlmostEqual(r["kd_h"], 5.659e-2 * 60)
        self.assertAlmostEqual(r["t_cycle_h"] * 60, 1.862, places=2)           # 10 % activity loss in ~1.9 min
        self.assertTrue(r["kd_printed"])

    def test_activity_functions(self):
        self.assertAlmostEqual(ue.mean_activity(5.659e-2 * 60, 0.5)["half_life_h"] * 60, 12.25, places=1)  # HY(3.5)
        self.assertAlmostEqual(ue.mean_activity(2.585e-3 * 60, 2.0, 0.25)["half_life_h"] * 60, 209.1, places=0)  # HY(60)
        self.assertEqual(ue.swing_beds(0.25, 0.5)["beds"], 3)
        burn = ue.coke_burn(0.05, H_mass_frac=0.08)
        self.assertAlmostEqual(burn["heat_GJ_per_t"], 0.046 * 32.8 + 0.004 * 120.0)

    def model(self, split=True, decay=True):
        def plant_cost(rec):
            sby = rec.get("S_by") or {}
            co = sby.get("CO", 0.1) if split else 0.15
            c2 = sby.get("C2H6", 0.2) if split else 0.15
            act = math.exp(-float(rec.get("kd_h") or 0) * 10) if decay else 1.0
            return dict(cost_usd_per_t=500 / rec["S"] + 100 * co + 50 * c2 + 20 / act,
                        physics=dict(reactor=dict(outlet_kmol_per_t={"C2H4": 36.0, "CO": 100 * co, "C2H6": 100 * c2})))
        return SimpleNamespace(plant_cost=plant_cost, REACTION={"nu": {"CH4": -2, "O2": -1, "C2H4": 1, "H2O": 2}})

    def test_checks(self):
        import math as _m  # noqa: F401
        import a362
        self.assertTrue(a362.on(SimpleNamespace(amendment="A36.2")) and not a362.on(SimpleNamespace(amendment="A36.1")))
        rec = dict(paper="p", idx=1, S=0.5, S_by={"CO": 0.1, "C2H6": 0.3}, selectivity_basis="carbon", kd_h=0.01,
                   t_cycle_h=10.0)
        bad = dict(rec, idx=2, S_by={"CO": 0.4, "C2H6": 0.3})
        self.assertEqual(len(a362.closure_failures([rec, bad])), 1)
        for split, n in ((True, 0), (False, 1)):
            m = self.model(split)
            ref = dict(record=rec, cost_usd_per_t=m.plant_cost(rec)["cost_usd_per_t"])
            self.assertEqual(len(a362.outlet_failures(m, ref, [rec])), n)
        for decay, n in ((True, 0), (False, 1)):
            m = self.model(decay=decay)
            ref = dict(record=rec, cost_usd_per_t=m.plant_cost(rec)["cost_usd_per_t"])
            self.assertEqual(len(a362.stability_failures(m, ref, [rec])), n)
        phys = dict(boundary=dict(out_t_per_t={"C2H4": 1.0, "CO": 0.4, "C2H6": 0.2, "H2O": 1.3, "CO2": 0.5}),
                    reactor={}, units=[])                                       # CO2 defaults to vented
        ref = dict(physics=phys)
        self.assertEqual(len(a362.fate_failures(ref, self.model().REACTION)), 2)
        phys["boundary"]["byproduct_fate"] = {"CO": "burned", "C2H6": "sold"}
        self.assertEqual(len(a362.fate_failures(ref, self.model().REACTION)), 1)
        phys["boundary"]["byproduct_price"] = {"C2H6": {"usd_per_t": 141.4, "source": "https://example.org/x"}}
        self.assertEqual(a362.fate_failures(ref, self.model().REACTION), [])
        self.assertEqual(len(a362.regeneration_failures(ref, [rec])), 1)
        phys["reactor"]["regeneration"] = {"type": "swing_fixed_bed", "t_cycle_h": 0.25}
        self.assertEqual(len(a362.regeneration_failures(ref, [rec])), 1)
        phys["units"] = [{"name": "R-regen", "type": "regenerator"}]
        self.assertEqual(a362.regeneration_failures(ref, [rec]), [])
        out = a362.check(None, self.model(), dict(record=rec, cost_usd_per_t=1.0, physics=phys), [rec], ("stability",))
        self.assertNotIn("regeneration", out)
        self.assertEqual(a362.check(None, self.model(), dict(physics={}), [dict(paper="q", idx=0, S=0.9)])["byproduct_fate"], [])

    def test_disabled_stability_covers_kd(self):
        import a22
        self.assertEqual(a22.DISABLEABLE["stability"], ("t_cycle_h", "kd_h"))
        m = self.model(decay=True)
        rec = dict(S=0.5, S_by={}, kd_h=0.05, t_cycle_h=None)
        ref = dict(record=rec, cost_usd_per_t=m.plant_cost(rec)["cost_usd_per_t"])
        self.assertEqual(len(a22.disabled_failures(m, ref, ("stability",))), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
