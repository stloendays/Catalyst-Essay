"""Offline checks for amendment A22 (no API or LLM call).

1 module_outputs: .get(key, fallback) on an agent module's output is flagged; out[key] and harness modules are not
2 activity_transfer: a model that ignores the lab temperature is flagged; an Arrhenius transfer passes
3 transfer_spread: a wrong activation energy against a paper's temperature series is flagged; the paper's own apparent
  activation energy (kinetics_fit) passes; stability (cycle time) does not count as spread
4 near equilibrium: X >= 0.9 X_eq marks a record as a lower bound
5 separator_pressure and the task card (purity, pressure, capacity, purchased fuel, hours)
6 design variables: assumption with a design key fails; capital/price keys and task-card values do not
7 kinetics_fit: rate_constant of an integral record; Ea recovered from synthetic data; nearest_record
8 ranking on the catalyst-dependent cost (ideal-catalyst plant subtracted), leading group within 10 %, near-equilibrium
  records apart; rank_changed only when the groups do not overlap
9 wiring: amendment A22 stamped; A22 reviewer checklist and instructions; stoichiometric minimum with nu; deferred
  answers; task cards for the five reactions
11 audit strings, design-search module order, finish without a feasible design point
13 cost metrics (variance attribution, one-factor perturbation, counterfactual Shapley parts) and figures
12 canonical setting names (alignment across runs), design envelope, approach to equilibrium, recommended order
10 replay (when the A21 workspaces exist): the two known defects of nh3dec_a21_r1b (silent fallback, no transfer) and
   nh3dec_a21_r2 (PSA product recompressed from the tail pressure, purchased fuel) are caught
"""
import csv
import json
import math
import sys
import tempfile
import types
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A / "tests_v3"))
import a22  # noqa: E402
import kinetics_fit  # noqa: E402

R = 8.314462618
NH3 = {"key": "NH3", "product": "H2", "MW": {"NH3": 17.03052, "H2": 2.01588, "N2": 28.0134},
       "nu": {"NH3": -2.0, "N2": 1.0, "H2": 3.0}}


class H:
    amendment = "A22"

    def __init__(self, ws):
        self.ws = Path(ws)


def _model(rate_fn, Tp=900.0):
    m = types.SimpleNamespace(REACTION=NH3)

    def plant_cost(rec):
        rate = rate_fn(rec, Tp)
        life = rec.get("t_cycle_h") or 1e9
        cat = 100.0 / rate * (1 + 1e4 / life)
        parts = {"feed": 3000.0, "catalyst": cat, "energy": 10.0}
        return {"cost_usd_per_t": sum(parts.values()), "parts": parts, "operating": {"T_K": Tp, "P_bar": 20.0}}
    m.plant_cost = plant_cost
    m.reference = lambda: plant_cost(dict(r=1.0, T_K=Tp, X=0.1, paper="ref", catalyst="ref"))
    return m


def _series(paper, cat, Ea, k0, Ts, X=0.1, t_cycle=None):
    return [dict(paper=paper, idx=i, catalyst=cat, T_K=T, P_bar=1.0, X=X, S=1.0, y_key=1.0, y_cofeed=0.0,
                 r=k0 * math.exp(-Ea / (R * T)), t_cycle_h=t_cycle) for i, T in enumerate(Ts)]


def t1_module_outputs(tmp):
    ws = tmp / "w1"
    (ws / "modules").mkdir(parents=True)
    (ws / "modules" / "transfer.py").write_text("def compute(**x):\n    return {'rate_out': 1.0}\n", encoding="utf-8")
    (ws / "unitops.py").write_text("def split(*a): return {}\n", encoding="utf-8")
    (ws / "model.py").write_text(
        "import transfer as m\nimport unitops\n"
        "def plant_cost(rec):\n"
        "    tr = m.compute(r=rec['r'])\n"
        "    rate = tr.get('rate_plant', tr.get('rate', rec['r']))\n"
        "    u = unitops.split().get('x', 0)\n"
        "    return rate\n", encoding="utf-8")
    f = a22.module_output_failures(ws)
    assert len(f) == 2 and all("module output" in x for x in f), f
    (ws / "model.py").write_text("import transfer as m\ndef plant_cost(rec):\n    tr = m.compute(r=rec['r'])\n"
                                 "    return tr['rate_out'] + {'a': 1}.get('a', 0)\n", encoding="utf-8")
    assert a22.module_output_failures(ws) == []
    (ws / "model.py").write_text("from transfer import compute\ndef plant_cost(rec):\n"
                                 "    return compute(r=1).get('rate', rec['r'])\n", encoding="utf-8")
    assert len(a22.module_output_failures(ws)) == 1


def t2_activity_transfer(tmp):
    recs = _series("p1", "c1", 80e3, 1e6, [600, 650, 700, 750])
    no_T = _model(lambda rec, Tp: rec["r"])
    live, _ = a22.transfer_failures(no_T, recs, no_T.reference())
    assert live and "lab temperature" in live[0], live
    arr = _model(lambda rec, Tp: rec["r"] * math.exp(-80e3 / R * (1 / Tp - 1 / rec["T_K"])))
    live, spread = a22.transfer_failures(arr, recs, arr.reference())
    assert not live and not spread, (live, spread)


def t3_transfer_spread(tmp):
    recs = _series("p1", "c1", 40e3, 1e3, [550, 600, 650, 700, 750])
    wrong = _model(lambda rec, Tp: rec["r"] * math.exp(-150e3 / R * (1 / Tp - 1 / rec["T_K"])))
    _, spread = a22.transfer_failures(wrong, recs, wrong.reference())
    assert spread and "p1" in spread[0], spread
    ws = tmp / "w3"
    ws.mkdir()
    with open(ws / "records.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["paper", "catalyst", "T_K", "P_bar", "X", "r", "y_key", "usable"])
        w.writeheader()
        for r in recs:
            w.writerow(dict(paper=r["paper"], catalyst=r["catalyst"], T_K=r["T_K"], P_bar=1.0, X=r["X"], r=r["r"],
                            y_key=1.0, usable="True"))
    fitted = _model(lambda rec, Tp: rec["r"] * math.exp(-kinetics_fit.apparent_Ea(rec, 150e3, ws=ws) / R *
                                                        (1 / Tp - 1 / rec["T_K"])))
    _, spread = a22.transfer_failures(fitted, recs, fitted.reference())
    assert not spread, spread
    # stability differs along the series: not an activity spread
    stab = [dict(r, t_cycle_h=(10.0 if i % 2 else 1e6)) for i, r in enumerate(recs)]
    ok = _model(lambda rec, Tp: rec["r"] * math.exp(-40e3 / R * (1 / Tp - 1 / rec["T_K"])))
    _, spread = a22.transfer_failures(ok, stab, ok.reference())
    assert not spread, spread


def t4_saturation(tmp):
    m = types.SimpleNamespace(REACTION=NH3)
    xe = a22.x_eq(m, dict(T_K=800.0, P_bar=1.0, y_key=1.0))
    assert 0.99 < xe <= 1.0, xe
    assert a22.saturated(m, dict(T_K=800.0, P_bar=1.0, y_key=1.0, X=0.95))
    assert not a22.saturated(m, dict(T_K=800.0, P_bar=1.0, y_key=1.0, X=0.5))
    xe_low = a22.x_eq(m, dict(T_K=550.0, P_bar=20.0, y_key=1.0))
    assert xe_low < 0.9 and a22.saturated(m, dict(T_K=550.0, P_bar=20.0, y_key=1.0, X=0.92 * xe_low))


def t5_separator_and_card(tmp):
    bad = {"physics": {"units": [{"name": "PSA", "type": "separation", "energy_method": "unitops.separator_energy",
                                  "P_in_bar": 20.0, "outlet_pressures": [{"P_out_bar": 1.3}, {"P_out_bar": 1.3}]}]}}
    good = {"physics": {"units": [{"name": "PSA", "type": "separation", "energy_method": "unitops.separator_energy",
                                   "P_in_bar": 20.0, "outlet_pressures": [{"P_out_bar": 19.5}, {"P_out_bar": 1.3}]}]}}
    vac = {"physics": {"units": [{"name": "VPSA", "type": "separation", "energy_method": "unitops.separator_energy",
                                  "P_in_bar": 1.2, "outlet_pressures": [{"P_out_bar": 0.2}, {"P_out_bar": 0.2}]}]}}
    assert a22.separator_failures(bad) and not a22.separator_failures(good) and not a22.separator_failures(vac)
    card = json.loads((A / "task_cards" / "nh3dec.json").read_text(encoding="utf-8"))
    out = {"physics": {"boundary": {"product": {"H2": {"P_bar": 20.0, "mol_frac": 0.9998}}},
                       "units": [{"name": "fired heater", "type": "furnace", "purchased_energy_GJ_per_t": 0.0},
                                 {"name": "cooler", "type": "heat_exchanger", "service": "cooling",
                                  "purchased_energy_GJ_per_t": 0.1},
                                 {"name": "compressor", "type": "compressor", "power_GJ_per_t": 1.0,
                                  "purchased_energy_GJ_per_t": 2.5}]},
           "balances": {"capacity_t_per_y": card["capacity_t_per_y"]}}
    assert a22.card_failures(card, out) == [], a22.card_failures(card, out)
    out["physics"]["units"][0]["purchased_energy_GJ_per_t"] = 22.0
    out["physics"]["boundary"]["product"]["H2"]["P_bar"] = 10.0
    out["balances"]["capacity_t_per_y"] = 18250.0
    f = a22.card_failures(card, out)
    assert len(f) == 3 and any("fuel" in x for x in f) and any("bar" in x for x in f), f
    assert a22.basis_failures(card, {"operating_hours_per_y": {"value": 7972}})
    assert not a22.basis_failures(card, {"operating_hours_per_y": {"value": 8000}})
    assert "NOT allowed" in a22.card_text(card)


def t6_design_variables(tmp):
    rows = [dict(parameter="design.psa_H2_recovery", type="assumption", note="x" * 60),
            dict(parameter="capital.share.product_and_recycle_splitter", type="assumption", note=""),
            dict(parameter="capital.share.moving_bed_reactor_train", type="assumption", note=""),
            dict(parameter="basis.feeds.NH3.T_K", type="assumption", note=""),
            dict(parameter="design.reactor_P_bar", type="published", note="", source="task_card.json"),
            dict(parameter="recycle_ratio", type="assumption", note="fixed by task_card.json field x"),
            dict(parameter="purge_fraction", type="assumption", note="")]
    f = a22.source_failures(rows)
    assert len(f) == 2 and f[0].startswith("design.psa_H2_recovery") and f[1].startswith("purge_fraction"), f


def t7_kinetics_fit(tmp):
    assert abs(kinetics_fit.rate_constant(1.0, 1e-4, 1.0) - 1.0) < 1e-3
    assert kinetics_fit.rate_constant(1.0, 0.8, 0.85) > 1.0 * 2
    assert kinetics_fit.rate_constant(1.0, 0.9, 0.85) is None
    ws = tmp / "w7"
    ws.mkdir()
    recs = _series("p", "Cat A", 70e3, 1e5, [600, 640, 680, 720])
    recs.append(dict(paper="p", catalyst="Cat A", T_K=760.0, X=0.97, r=1e9, P_bar=1.0, y_key=1.0))   # saturated: ignored
    with open(ws / "records.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["paper", "catalyst", "T_K", "P_bar", "X", "r", "y_key", "usable"])
        w.writeheader()
        for r in recs:
            w.writerow(dict(paper=r["paper"], catalyst=r["catalyst"], T_K=r["T_K"], P_bar=1.0, X=r["X"], r=r["r"],
                            y_key=1.0, usable="True"))
    ea, n, span = kinetics_fit.fit("p", "cat  a", ws=ws)
    assert abs(ea - 70e3) < 1.0 and n == 4 and span == 120, (ea, n, span)
    assert kinetics_fit.apparent_Ea(dict(paper="q", catalyst="x"), 123.0, ws=ws) == 123.0
    near = kinetics_fit.nearest_record(dict(paper="p", catalyst="Cat A"), 700.0, ws=ws)
    assert near["T_K"] == 680.0, near


def t8_ranking(tmp):
    """Leading group on the catalyst-dependent cost (plant cost - ideal-catalyst plant), near-equilibrium apart."""
    import pandas as pd
    ref_rec = dict(paper="ref", catalyst="ref", T_K=700.0, P_bar=1.0, X=0.1, S=0.9, r=1.0, y_key=1.0, t_cycle_h=None)
    m = types.SimpleNamespace(REACTION=NH3)
    m.plant_cost = lambda rec: {"cost_usd_per_t": 95.0 + 5.0 / rec["r"] + 10 * (1 - rec["S"])}
    ref = {"cost_usd_per_t": 101.0, "parts": {"catalyst": 1.0}, "record": ref_rec}
    assert abs(a22.ideal_cost(m, ref) - 95.0) < 1e-3
    df = pd.DataFrame([dict(paper="p1", catalyst="A", T_K=700, P_bar=1.0, y_key=1.0, X=0.2, cost=100.0, part_catalyst=1.0),
                       dict(paper="p1", catalyst="B", T_K=700, P_bar=1.0, y_key=1.0, X=0.2, cost=100.4, part_catalyst=1.5),
                       dict(paper="p2", catalyst="C", T_K=700, P_bar=1.0, y_key=1.0, X=0.2, cost=103.0, part_catalyst=4.0),
                       dict(paper="p2", catalyst="D", T_K=800, P_bar=1.0, y_key=1.0, X=0.999, cost=90.0, part_catalyst=0.1)])
    rk = a22.ranking(m, df, ref)
    assert rk["n_saturated"] == 1 and rk["leading_group_size"] == 2 and abs(rk["best_catalyst_dependent"] - 5.0) < 2e-3, rk
    assert {g["catalyst"] for g in rk["leading_group"]} == {"A", "B"} and rk["runner_up_outside"]["catalyst"] == "C"
    assert abs(rk["ideal_plant_cost"] - 95.0) < 2e-3 and abs(rk["catalyst_dependent_share_of_cost"] - 0.05) < 1e-4
    # on the total cost all three would tie within 10 %; on the catalyst-dependent cost only A and B do
    assert len(a22.group_of([("A", 100.0), ("B", 100.4), ("C", 103.0)])) == 3
    assert a22.group_of([("A", 100.0), ("B", 100.4), ("C", 103.0)], 95.0) == {"a", "b"}
    assert not a22.rank_changed([("A", 100.0), ("B", 100.4), ("C", 103)], [("A", 100.5), ("B", 100.0), ("C", 103)], 95.0, 95.0)
    assert a22.rank_changed([("A", 100.0), ("B", 100.4), ("C", 103)], [("A", 110.0), ("B", 110.5), ("C", 103)], 95.0, 95.0)


def t12_canonical_and_envelope(tmp):
    """Setting names aligned across runs; design bounds inside the general envelope; approach to equilibrium."""
    p1 = {"design.reactor_temperature_K": 1073.0, "design.max_reactor_T_K": 1100.0, "design.reactor_pressure_bar": 20.0,
          "design.per_pass_conversion": 0.99, "design.psa_h2_recovery": 0.9, "separation.psa_n2_recovery_to_product": 0.003,
          "design.nh3_recovery": 0.99, "capital.share.psa": 0.3}
    cm = a22.canonical_map(p1, "H2")
    assert cm == {"design.reactor_T_K": ["design.reactor_temperature_K"], "design.reactor_P_bar": ["design.reactor_pressure_bar"],
                  "design.per_pass_conversion": ["design.per_pass_conversion"],
                  "design.product_recovery": ["design.psa_h2_recovery"]}, cm
    p2 = dict(p1, **{"design.reactor_T_K": 973.0, "design.product_recovery": 0.85})
    cm2 = a22.canonical_map(p2, "H2")
    assert cm2["design.reactor_T_K"] == ["design.reactor_T_K"] and cm2["design.product_recovery"] == ["design.product_recovery"]
    m = types.SimpleNamespace(REACTION=NH3, PARAMS={c: 1.0 for c in a22.CANON})
    recs = [dict(T_K=600.0), dict(T_K=800.0)]
    ref = {"operating": {"T_K": 900.0, "P_bar": 20.0, "per_pass_conversion": 0.5}}
    rows = [dict(parameter="design.reactor_T_K", type="design", low="550", value="900", high="900"),
            dict(parameter="design.reactor_P_bar", type="design", low="10", value="20", high="40"),
            dict(parameter="design.per_pass_conversion", type="design", low="0.3", value="0.5", high="0.9"),
            dict(parameter="design.product_recovery", type="design", low="0.8", value="0.9", high="0.99"),
            dict(parameter="design.heat_recovery_fraction", type="design", low="0.5", value="0.8", high="0.9")]
    assert a22.envelope_failures(rows, m, ref, recs) == [], a22.envelope_failures(rows, m, ref, recs)
    bad = [dict(r) for r in rows]
    bad[0]["high"] = "1000"                       # hotter than the hottest record + 100 K
    bad[3]["value"] = bad[3]["low"] = "0.75"      # recovery below the general range
    bad[4]["high"] = "0.99"                       # heat recovery above the general range
    f = a22.envelope_failures(bad[:4] + [bad[4]], m, ref, recs)
    assert len(f) == 3 and all("outside the general range" in x for x in f), f
    pub = [dict(r) for r in bad]
    pub[3]["type"] = "published"
    assert len(a22.envelope_failures(pub, m, ref, recs)) == 2
    near_eq = {"operating": {"T_K": 973.15, "P_bar": 20.0, "per_pass_conversion": 0.995}}
    f = a22.envelope_failures(rows, m, near_eq, recs + [dict(T_K=950.0)])
    assert any("approach" in x for x in f), f
    f = a22.envelope_failures(rows[:3], m, ref, recs)
    assert any(x.startswith("design.product_recovery: declare it") for x in f), f
    assert "Recommended order" in a22.PROMPT


def t9_wiring(tmp):
    sys.path.insert(0, str(A.parent))
    sys.path.insert(0, str(A.parents[1] / "extraction"))
    for k in [k for k in sys.modules if k in ("unitops", "physics_gate", "unitops_equipment", "model")]:
        del sys.modules[k]                     # workspace copies loaded by a replay must not shadow the harness
    import build_mode as bm
    import a20
    assert bm.FEEDBACK_AMENDMENT == "A22"
    h = types.SimpleNamespace(amendment="A22", build_version="V3.6-hybrid-workflow", ws=tmp)
    import registry
    if registry.enabled(h):
        cl = dict(a20.checklist_for(h))
        assert "NOT" in cl["C3"] and "a failure" in cl["C3"]
        assert a22.CRITIC_ADD.strip() in a20.instructions_for(h)
    old = types.SimpleNamespace(amendment="A21", build_version="V3.6-hybrid-workflow", ws=tmp)
    assert dict(a20.checklist_for(old))["C3"] == dict(a20.CHECKLIST)["C3"]
    assert a20.instructions_for(old) == a20.CRITIC_INSTRUCTIONS
    src = (A / "build_mode.py").read_text(encoding="utf-8")
    assert 'abs(nu[key]) / abs(nu[product])' in src and '"deferred"' in src
    for k in ("nh3dec", "nh3", "meoh", "ch4", "pdh"):
        c = json.loads((A / "task_cards" / f"{k}.json").read_text(encoding="utf-8"))
        assert c["reaction_key"] == k and c["capacity_t_per_y"] > 0 and c["purchased_fuel"] in ("allowed", "not_allowed")
    rsrc = (A / "runner.py").read_text(encoding="utf-8")
    assert "a22.install(self, self.build)" in rsrc and '"task_card.json", "kinetics_fit.py"' in rsrc
    for word in ("ammonia", "methanol", "propane", "ruthenium", "PSA "):
        assert word.lower() not in (a22.PROMPT + a22.CRITIC_ADD + a22.CHECKLIST_C3[1]).lower(), word


def t11_audit_strings_and_design_search(tmp):
    """Harness text never matches the holdout audit; the design search loads harness modules before the workspace;
    finish refuses a design search without a feasible point."""
    for f in ("runner.py", "a21.py"):
        assert "catalyst-essay" not in (A / f).read_text(encoding="utf-8"), f
    rsrc = (A / "runner.py").read_text(encoding="utf-8")
    assert 'led["named_withheld_sources"]' in rsrc and 'led["holdout_named"]' not in rsrc
    dsrc = (A / "design_opt.py").read_text(encoding="utf-8")
    assert dsrc.index("import registry, interfaces, unitops_equipment") < dsrc.index("sys.path.insert(0, str(ws))")
    bsrc = (A / "build_mode.py").read_text(encoding="utf-8")
    assert 'shutil.copyfile(HERE / "unitops_equipment.py", self.ws / "unitops_equipment.py")' in bsrc
    ws = tmp / "w11"
    ws.mkdir()
    (ws / "design_opt.json").write_text(json.dumps({"status": "no_feasible_point", "optimum": None,
                                                    "rejected_points": [{"reason": "x"}]}), encoding="utf-8")
    (ws / "analysis.json").write_text(json.dumps({"a22_ranking": {"ideal_plant_cost": 1.0}}), encoding="utf-8")
    errs = a22.finish_errors(H(ws))
    assert errs and "no feasible point" in errs[0], errs
    (ws / "design_opt.json").write_text(json.dumps({"status": "ok", "optimum": {"cost_usd_per_t": 100.0}}), encoding="utf-8")
    (ws / "model_check.json").write_text(json.dumps({"reference": {"cost": 100.5}}), encoding="utf-8")
    assert a22.finish_errors(H(ws)) == []
    (ws / "model_check.json").write_text(json.dumps({"reference": {"cost": 102.0}}), encoding="utf-8")
    assert a22.finish_errors(H(ws))


def t13_cost_metrics_and_figures(tmp):
    """Three named metrics: variance attribution, one-factor perturbation, counterfactual (Shapley parts add up);
    the two report figures are drawn; a negative part (credit) keeps the net total."""
    import pandas as pd
    import a22_metrics as am
    price = {"Ru": 100.0, "Ni": 1.0}

    def pc(rec):
        metal = price.get((rec.get("components") or [["Ni", 1]])[0][0], 1.0)
        life = rec.get("t_cycle_h") or 8000.0
        cat = metal / rec["r"] * math.exp(30e3 / R * (1 / rec["T_K"] - 1 / 700.0)) * 8000.0 / life
        feed = 100.0 / max(rec["S"], 1e-3)
        parts = {"feed": feed, "catalyst": cat, "energy": 10.0, "other": -5.0}
        return {"cost_usd_per_t": sum(parts.values()), "parts": parts, "operating": {"T_K": 700.0, "P_bar": 1.0}}
    m = types.SimpleNamespace(REACTION=NH3, plant_cost=pc)
    base = dict(paper="ref", idx=0, catalyst="ref", T_K=700.0, P_bar=1.0, X=0.1, S=0.9, r=1.0, y_key=1.0, y_cofeed=0.0,
                t_cycle_h=None, components=[["Ni", 1]])
    ref = dict(pc(base), record=base)
    recs = []
    for i, (S, r, T, metal) in enumerate([(0.95, 2.0, 650, "Ni"), (0.80, 0.5, 700, "Ru"), (0.99, 1.0, 720, "Ni"),
                                          (0.90, 4.0, 680, "Ru"), (0.85, 1.5, 690, "Ni")]):
        recs.append(dict(base, paper=f"p{i}", idx=i, catalyst=f"C{i}", S=S, r=r, T_K=float(T), components=[[metal, 1]]))
    va = am.variance_attribution(m, base, recs)
    assert set(va["shares"]) == set(am.GROUPS) and va["n_records"] == 5 and va["shares"]["stability"] == 0.0
    of = am.one_factor(m, base)["changes_usd_per_t"]
    assert of["activity (rate) x2"] < 0 and of["selectivity +0.01"] < 0 and of["catalyst life x2"] is None
    cf = am.counterfactual(m, base, recs[1])
    assert abs(sum(cf["contributions_usd_per_t"].values()) - cf["difference"]) < 1e-2 and abs(cf["unexplained"]) < 1e-6, cf
    assert cf["contributions_usd_per_t"]["stability"] == 0.0 and cf["contributions_usd_per_t"]["metal"] > 0
    rows = [dict(r, cost=pc(r)["cost_usd_per_t"], **{"part_" + k: v for k, v in pc(r)["parts"].items()}) for r in recs]
    df = pd.DataFrame(rows)
    rk = a22.ranking(m, df, ref)
    mt, table = am.analyse(m, df, ref, recs, rk)
    assert len(table) == 5 and {"variance_attribution", "one_factor_perturbation", "counterfactual_contribution",
                                "definitions", "lab_vs_plant"} <= set(mt)
    ws = tmp / "w13"
    ws.mkdir()
    files = am.figures(ws, ref, rk, table, a22.ideal_plant(m, ref)["parts"], pc(recs[2])["parts"], pc(recs[0])["parts"])
    assert files == ["fig_cost_breakdown.png", "fig_ranking.png"] and all((ws / f).stat().st_size > 10000 for f in files)
    (ws / "analysis.json").write_text(json.dumps({"a22_metrics": mt, "a22_ranking": rk}, default=str), encoding="utf-8")
    text = chr(10).join(am.report_lines(ws))
    for name in ("variance attribution", "one factor perturbation", "counterfactual contribution", "fig_ranking.png"):
        assert name in text, name
    assert "Attribution of cost differences" not in text


def t10_replay(tmp):
    import a22_replay
    runs = Path(r"D:\agent_runs")
    if not (runs / "nh3dec_a21_r1b").exists():
        return "skipped (no A21 workspaces)"
    r1 = a22_replay.replay(runs / "nh3dec_a21_r1b", "nh3dec")["failures"]
    assert r1.get("module_outputs") and r1.get("activity_transfer") and r1.get("transfer_spread"), list(r1)
    r2 = a22_replay.replay(runs / "nh3dec_a21_r2", "nh3dec")["failures"]
    assert r2.get("separator_pressure") and any("fuel" in x for x in r2.get("task_card", [])), list(r2)
    assert not r2.get("activity_transfer") and not r2.get("module_outputs")
    return "ok"


if __name__ == "__main__":
    results = {}
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        tests = [(k, v) for k, v in globals().items() if k[:1] == "t" and k[1:2].isdigit()]
        for name, fn in sorted(tests, key=lambda kv: int(kv[0][1:].split("_")[0])):
            try:
                out = fn(tmp)
                results[name] = out or "ok"
            except Exception as e:  # noqa: BLE001
                import traceback
                results[name] = f"FAIL {type(e).__name__}: {e}"
                traceback.print_exc()
    print(json.dumps(results, indent=1))
    n_ok = sum(1 for v in results.values() if not str(v).startswith("FAIL"))
    print(f"validate_a22: {n_ok}/{len(results)}")
    sys.exit(0 if n_ok == len(results) else 1)
