"""A26 routing and failure isolation regressions (offline)."""

import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))

import a24
import a26
import a23
import audit_holdout
import evaluate_builds
import equipment_auto
from validate_a24 import REACTION, expect_error, reactor


def stream(name, start, end, *species):
    return {"name": name, "from": start, "to": end, "species": list(species)}


def pressure_routing():
    units = [dict(name="H2 compressor", type="compressor", P_in_bar=20, P_out_bar=40, power_GJ_per_t=.2),
             dict(name="mixer", type="other"), dict(name="R", type="reactor")]
    physics = dict(units=units, reactor={"P_bar": 40}, boundary={"in_t_per_t": {"CO2": 2, "H2": .2}})
    flow = {"streams": [stream("carbon", "boundary", "mixer", "CO2"),
                        stream("hydrogen", "boundary", "H2 compressor", "H2"),
                        stream("boosted", "H2 compressor", "mixer", "H2"),
                        stream("mix", "mixer", "R", "CO2", "H2")]}
    feeds = {"CO2": (1, 300), "H2": (20, 300)}
    rows = a26.feed_routes(physics, flow, feeds)
    assert not rows["CO2"]["passed"] and rows["CO2"]["reachable_P_bar"] == 1
    assert rows["H2"]["passed"]
    units.extend([dict(name="C1", type="compressor", P_in_bar=1, P_out_bar=8, power_GJ_per_t=.05),
                  dict(name="C2", type="compressor", P_in_bar=8, P_out_bar=40, power_GJ_per_t=.1)])
    flow["streams"][0:1] = [stream("carbon", "boundary", "C1", "CO2"),
                             stream("inter-stage", "C1", "C2", "CO2"),
                             stream("C2 outlet", "C2", "mixer", "CO2")]
    assert a26.feed_routes(physics, flow, feeds)["CO2"]["passed"]
    units[-1]["P_in_bar"] = 20
    assert not a26.feed_routes(physics, flow, feeds)["CO2"]["passed"]


def fuel_routing():
    sep = dict(name="separator", type="separation", feed={"kmol_per_t": 2, "mol_frac": {"H2": 1}},
               outlets=[{"stream_name": "product", "kmol_per_t": 1, "mol_frac": {"H2": 1}},
                        {"stream_name": "tail", "kmol_per_t": 1, "mol_frac": {"H2": 1}}])
    split = dict(name="split", type="other", material_inlets_kmol_per_t={"tail": {"H2": 1}},
                 material_outlets_kmol_per_t={"fuel": {"H2": .5}, "vent": {"H2": .5}})
    burner = dict(name="burner", type="furnace", heat_duty_GJ_per_t=.1, internal_fuel_GJ_per_t=.115,
                  fuel_from_streams_GJ_per_t={"fuel": .115})
    phys = {"units": [sep, split, burner]}
    flow = {"streams": [stream("product", "separator", "boundary", "H2"), stream("tail", "separator", "split", "H2"),
                        stream("fuel", "split", "burner", "H2"), stream("vent", "split", "boundary", "H2")]}
    fuel = a24.fuel_balance(phys["units"], flow)
    assert a26.fuel_source_balance(phys, flow, fuel) == ["split"]
    split["material_inlets_kmol_per_t"]["tail"]["H2"] = 2
    split["material_outlets_kmol_per_t"]["fuel"]["H2"] = 1.5
    fuel = a24.fuel_balance(phys["units"], flow)
    expect_error(lambda: a26.fuel_source_balance(phys, flow, fuel), "upstream unit outlet")
    split["material_inlets_kmol_per_t"]["tail"]["H2"] = 1
    expect_error(lambda: a26.fuel_source_balance(phys, flow, fuel), "inlet and outlet species do not balance")


def thermal_and_capital():
    furnace = dict(name="burner", type="furnace", heat_duty_GJ_per_t=3, purchased_fuel_GJ_per_t=4)
    cold = dict(name="cold box", type="separation", cooling_medium="refrigeration", cooling_duty_GJ_per_t=2,
                T_process_out_K=275, T_ambient_K=298.15, approach_K=10)
    phys = dict(reactor={"name": "R"}, units=[furnace, cold, dict(name="R", type="reactor")],
                thermal_service_owners={"heat": dict(unit="burner", field="heat_duty_GJ_per_t", source="fuel", sink="dryer")})
    react = dict(heat_GJ_per_t=3)
    expect_error(lambda: a26.heat_supply(phys, react, set()), "assigned by thermal service sink")
    phys["thermal_service_owners"]["heat"]["sink"] = "R"
    expect_error(lambda: a26.heat_supply(phys, react, set()), "below reversible work")
    cold["electricity_GJ_per_t"] = .5
    assert math.isclose(a26.heat_supply(phys, react, set()), 3)
    items = [dict(unit="R", role="reactor", installed_usd=3000), dict(unit="burner", role="heat", installed_usd=2000),
             dict(unit="cold box", role="exchange", installed_usd=1000)]
    scope = a26.capital_scope(phys, items)
    assert sum(scope["installed_usd_by_role"].values()) == 6000
    assert scope["units_without_separate_primary_equipment"] == [
        dict(unit="cold box", scope="vessel", priced_roles=["exchange"])]


def knockout_costing(ws):
    cooler = dict(name="cooler and drum", type="knockout", cooling_duty_GJ_per_t=1.5,
                  cooling_medium="air", vapor_kmol_per_t={"H2": 400}, T_K=300, P_bar=20)
    old = equipment_auto.unit_items(cooler, 4.125)
    new = equipment_auto.unit_items(cooler, 4.125, size_knockout=True)
    assert [i["role"] for i in old] == ["exchange"]
    assert [i["role"] for i in new] == ["exchange", "vessel"]
    assert new[-1]["size"] > 0 and math.isclose(new[-1]["pressure_barg"], 20 - 1.01325)
    low_pressure = equipment_auto.unit_items(dict(cooler, P_bar=10), 4.125, size_knockout=True)[-1]
    assert math.isclose(low_pressure["size"], 2 * new[-1]["size"])
    cooler.pop("vapor_kmol_per_t")
    acct = equipment_auto.account({"parts": {}, "physics": {"units": [cooler]},
                                    "balances": {"capacity_t_per_y": 33_000}},
                                   ws, engineering={"failures": []}, size_knockout=True)
    assert "knockout sizing" in acct["accounting"]["engineering"]["failures"][0]


def normal_accounting(ws):
    (ws / "build_version.json").write_text('{"amendment":"A26"}', encoding="utf-8")
    (ws / "flowsheet.json").write_text('{"streams":[]}', encoding="utf-8")
    (ws / "prices.json").write_bytes((A / "prices.json").read_bytes())
    r = reactor()
    recovery = 1 / a24.reactor_balance(r, REACTION)["gross_product_t_per_t"]
    rec = {"components": [["Cu", 1.0]]}

    def cost(rec):
        units = [dict(name="R", type="reactor"), dict(name="K", type="knockout", cooling_duty_GJ_per_t=1,
                     cooling_medium="air", vapor_kmol_per_t={"H2": 100}, T_K=320, P_bar=30,
                     thermal_service_ids={"cooling_duty_GJ_per_t": "cooling"})]
        physics = dict(reactor=dict(r, name="R"), units=units, catalyst_replacement_kg_per_t=.1,
                       thermal_service_owners={"cooling": dict(unit="K", field="cooling_duty_GJ_per_t", source="ambient_air")})
        return dict(physics=physics, operating={"product_recovery": recovery}, parts={"feed": 10},
                    balances={"capacity_t_per_y": 30_000})

    m = SimpleNamespace(REACTION=REACTION, PARAMS={}, plant_cost=cost)
    m.reference = lambda: dict(m.plant_cost(rec), record=rec)
    a23.wrap_model(m, ws)
    out = m.reference()
    closure = out["accounting"]["engineering"]
    assert not closure["failures"], closure
    assert closure["capital_scope"]["installed_usd_by_role"]["vessel"] > 0


def evaluation_isolation(ws):
    (ws / "build_version.json").write_text('{"amendment":"A26"}', encoding="utf-8")
    (ws / "three_optima.json").write_text('{"bad":true}', encoding="utf-8")
    targets = {"atom": dict(quantity="atomic_optimum_D", value=1, tol=[-.1, .1], source="fixture"),
               "feed": dict(quantity="feed_t_per_t", value=2, tol=[-.1, .1], source="fixture")}
    scores = evaluate_builds.evaluate_targets({"balances": {"key_feed_t_per_t": 2}, "parts": {},
                                                "cost_usd_per_t": 100}, targets, ws)
    assert scores["feed"]["within"] and not scores["atom"]["within"]
    assert "KeyError" in scores["atom"]["reason"]
    manifest = ws / "synthetic.json"
    manifest.write_text('{"dois":[]}', encoding="utf-8")
    (ws / "trace.jsonl").write_text('{"holdout_named":"refused","refused":true}\n', encoding="utf-8")
    assert audit_holdout.audit(ws, "fixture", manifest)["eligible"]
    (ws / "trace.jsonl").write_text('{"holdout_hit":"observed by runtime"}\n', encoding="utf-8")
    assert audit_holdout.audit(ws, "fixture", manifest)["leak"]


if __name__ == "__main__":
    for test in (pressure_routing, fuel_routing, thermal_and_capital):
        test()
        print(f"{test.__name__}: PASS")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        knockout_costing(folder)
        print("knockout_costing: PASS")
        normal_accounting(folder)
        print("normal_accounting: PASS")
        evaluation_isolation(folder)
    print("evaluation_isolation: PASS")
