"""Offline checks for amendment A23 (no API or LLM call).

1 isolation: a model that replaces unitops.pump is recorded (library_patch) and the next build loaded in the same
  process computes with the original function; nothing from a build stays in sys.modules
2 equipment from unit fields, whatever the type label: electric heater typed "other", fired heater by internal fuel,
  utility cooler (its fan/pump power is not a compressor), compressor with intercooler, separator vessels, steam heater
3 closures: endothermic reactor heat without a heater; a reactor above the fresh-feed pressure without a feed machine
4 unit-operation trace: a compressor() the model computes but does not list is priced and fails when material; a call
  split over two units matches
5 accounting: balances.energy_GJ_per_t = sum of the units' purchased energy (primary basis), balances.capex_usd = sum of
  the units' capex, parts.energy = final electricity and purchased fuel at the price table, cost = sum of the parts
6 bounded impact steps: a fraction at 0.95 gets its elasticity from the valid side with the domain limit named; a model
  that fails on both sides is UNSTABLE
7 wiring: A23 stamped on new builds, a22.wrap_model dispatches on the stamp, instructions, a23_on
8 replay (when the A22 workspaces exist): nh3dec_a22_r1b's unitops.pump patch is found; the electric heaters of r2/r3 are
  priced; the evaluation of r1b, r2, r3 in one process (r1b first, the order that failed on 2026-11-28) runs and reads a
  nonzero capital for every build; the physics gate's accounting rule holds on the accounted development builds
"""
import json
import math
import sys
import tempfile
import types
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
import a23  # noqa: E402
import equipment_auto as ea  # noqa: E402
import model_isolation as mi  # noqa: E402

RUNS = Path(r"D:\agent_runs")
TPH = 33000 / 8000


def _ws(tmp, name, model):
    ws = tmp / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "model.py").write_text(model, encoding="utf-8")
    return ws


def t1_isolation(tmp):
    bad = _ws(tmp, "bad", "import unitops\n_orig = unitops.pump\n"
                          "def _p(*a, **k):\n    return {'shaft': _orig(*a, **k)}\n"
                          "setattr(unitops, 'pump', _p)\nPARAMS = {}\n"
                          "def run():\n    return unitops.pump(10.0, 17.0, 600.0, 10.0)\n")
    good = _ws(tmp, "good", "from unitops import pump\nPARAMS = {}\n"
                            "def run():\n    return pump(10.0, 17.0, 600.0, 10.0)\n")
    before = set(sys.modules)
    m1 = mi.load(bad)
    assert "unitops.pump" in m1._library_patches, m1._library_patches
    assert isinstance(m1.run(), dict)
    m2 = mi.load(good)
    assert m2._library_patches == [], m2._library_patches
    assert isinstance(m2.run(), float), m2.run()
    left = [n for n in set(sys.modules) - before if n in mi.LIBRARY or n == "atomic"]
    assert not left, left
    import a23 as _a
    h = types.SimpleNamespace(ws=bad)
    assert "library_patch" in _a.check(h, m1, {}), "patch not failed"


def _items(u):
    return [(i["role"], i["kind"]) for i in ea.unit_items(u, TPH)]


def t2_equipment_fields(tmp):
    eh = dict(name="trim heater", type="other", boundary_role="heat_integration", electricity_GJ_per_t=30.0,
              purchased_energy_GJ_per_t=30.0)
    assert _items(eh) == [("heat", "fired_heater")], _items(eh)
    fh = dict(name="H-1", type="other", boundary_role="heat_integration", internal_fuel_GJ_per_t=35.0,
              heat_duty_GJ_per_t=30.0)
    it = ea.unit_items(fh, TPH)
    assert [(i["role"], i["kind"]) for i in it] == [("heat", "fired_heater")]
    assert abs(it[0]["size"] - 30.0 * TPH * 1e6 / 3600) < 1e-6 * it[0]["size"]
    cool = dict(name="knockout", type="knockout", cooling_duty_GJ_per_t=7.0, cooling_medium="cooling_water",
                power_GJ_per_t=0.08)
    assert _items(cool) == [("exchange", "heat_exchanger")], _items(cool)
    comp = dict(name="feed compressor", type="compressor", power_GJ_per_t=3.0, cooling_duty_GJ_per_t=2.0,
                kmol_per_t=100, T_in_K=300, P_in_bar=1, P_out_bar=30)
    assert sorted(_items(comp)) == [("exchange", "heat_exchanger"), ("shaft", "compressor")], _items(comp)
    pump = dict(name="feed pump", type="pump", power_GJ_per_t=0.02, electricity_GJ_per_t=0.02)
    assert _items(pump) == [("shaft", "pump")], _items(pump)
    sep = dict(name="PSA", type="other", feed=dict(kmol_per_t=500, P_bar=20, mol_frac={"H2": 0.75, "N2": 0.25}),
               outlets=[dict(kmol_per_t=375, mol_frac={"H2": 1.0}), dict(kmol_per_t=125, mol_frac={"N2": 1.0})])
    assert set(r for r, _ in _items(sep)) == {"vessel"}, _items(sep)
    steam = dict(name="reboiler", type="heat_exchanger", heat_duty_GJ_per_t=2.0)
    assert _items(steam) == [("exchange", "heat_exchanger")], _items(steam)
    offs = dict(name="offsites", type="offsites", boundary_role="offsites", electricity_GJ_per_t=0.2)
    assert _items(offs) == [], _items(offs)


def _plant(units, reactor=None, boundary=None):
    return dict(cost_usd_per_t=1000.0, parts=dict(feed=900.0, energy=50.0, capital=10.0),
                balances=dict(capacity_t_per_y=33000.0, operating_hours_per_y=8000.0, capex_usd=0.0, energy_GJ_per_t=0.0),
                physics=dict(units=units, reactor=reactor or dict(T_K=800, P_bar=20, heat_duty_GJ_per_t=0.0),
                             boundary=boundary or {}))


def t3_closures(tmp):
    ws = tmp / "close"
    ws.mkdir()
    units = [dict(name="reactor", type="reactor", catalyst_kg=5000.0, P_bar=20, T_K=800)]
    out = ea.account(_plant([dict(u) for u in units], dict(T_K=800, P_bar=20, heat_duty_GJ_per_t=15.0)), ws, 8000.0, 33000.0)
    acc = out["accounting"]
    assert any(i["source"] == "closure: reactor heat" for i in acc["equipment"]), acc["equipment"]
    assert any("reactor heat" in f for f in acc["failures"]), acc["failures"]
    (ws / "basis.json").write_text(json.dumps({"feeds": {"H2": {"P_bar": {"value": 1.0}, "T_K": {"value": 298.15}}}}),
                                   encoding="utf-8")
    out = ea.account(_plant([dict(u) for u in units], dict(T_K=550, P_bar=30, heat_duty_GJ_per_t=-5.0),
                            dict(in_t_per_t={"H2": 0.5})), ws, 8000.0, 33000.0)
    acc = out["accounting"]
    assert any(i["source"] == "closure: feed pressure" and i["kind"] == "compressor" for i in acc["equipment"]), acc["equipment"]
    assert any("raises the pressure" in f for f in acc["failures"]), acc["failures"]


def t4_trace(tmp):
    ws = tmp / "trace"
    ws.mkdir()
    units = [dict(name="reactor", type="reactor", catalyst_kg=5000.0, P_bar=20, T_K=800)]
    calls = [dict(function="compressor", role="shaft", GJ_per_t=2.0)]
    acc = ea.account(_plant(units), ws, 8000.0, 33000.0, calls)["accounting"]
    assert any(i["source"] == "unit-operation trace" for i in acc["equipment"]), acc["equipment"]
    assert any("compressor() computed" in f for f in acc["failures"]), acc
    split = [dict(name="cooler a", type="heat_exchanger", cooling_duty_GJ_per_t=1.5, cooling_medium="cooling_water"),
             dict(name="cooler b", type="heat_exchanger", cooling_duty_GJ_per_t=2.5, cooling_medium="cooling_water")] + \
        [dict(u) for u in units]
    calls = [dict(function="cooling_utility", role="exchange", GJ_per_t=4.0)]
    acc = ea.account(_plant(split), ws, 8000.0, 33000.0, calls)["accounting"]
    assert not acc["failures"] and not acc["warnings"], acc


def t5_accounting(tmp):
    ws = tmp / "acct"
    ws.mkdir()
    units = [dict(name="pump", type="pump", power_GJ_per_t=0.02, purchased_energy_GJ_per_t=0.02),
             dict(name="heater", type="other", electricity_GJ_per_t=30.0, purchased_energy_GJ_per_t=75.0),
             dict(name="furnace", type="furnace", purchased_energy_GJ_per_t=4.0, heat_duty_GJ_per_t=3.4),
             dict(name="reactor", type="reactor", catalyst_kg=5000.0, P_bar=20, T_K=800)]
    out = ea.account(_plant(units, dict(T_K=800, P_bar=20, heat_duty_GJ_per_t=20.0)), ws, 8000.0, 33000.0)
    b, u = out["balances"], out["physics"]["units"]
    assert abs(b["energy_GJ_per_t"] - sum(x["purchased_energy_GJ_per_t"] for x in u)) < 1e-9
    assert abs(b["energy_GJ_per_t"] - (4.0 + 30.02 / ea.PRIMARY_EFF)) < 1e-9, b
    assert abs(b["capex_usd"] - sum(x["capex_usd"] for x in u)) < 1e-6 * b["capex_usd"]
    pe, pf = ea._prices(ws)
    assert abs(out["parts"]["energy"] - (30.02 * pe + 4.0 * pf)) < 1e-9, out["parts"]
    assert abs(out["cost_usd_per_t"] - sum(out["parts"].values())) < 1e-9
    assert b["capex_usd"] > 0 and out["accounting"]["equipment"]
    again = ea.account(out, ws, 8000.0, 33000.0)            # idempotent (reference() may call plant_cost())
    assert again["cost_usd_per_t"] == out["cost_usd_per_t"]


def t9_internal_fuel_furnace(tmp):
    duty = 15.5
    furnace = dict(name="furnace", type="furnace", duty_GJ_per_t=duty,
                   power_GJ_per_t=duty, electricity_GJ_per_t=0.0,
                   internal_fuel_GJ_per_t=duty / ea.FIRED_EFF,
                   purchased_energy_GJ_per_t=0.0)
    out = ea.account(_plant([dict(furnace)]), tmp, furnace_duty=True)
    acc = out["accounting"]
    (unit,) = out["physics"]["units"]
    assert unit["furnace_absorbed_GJ_per_t"] == duty
    assert 50 < unit["capex_usd"] / ea.cf._kw(duty, TPH) < 3000
    assert unit["purchased_energy_GJ_per_t"] == 0.0
    assert acc["energy"]["electricity_final_GJ_per_t"] == 0.0
    assert acc["energy"]["internal_fuel_GJ_per_t"] == furnace["internal_fuel_GJ_per_t"]
    assert [item["kind"] for item in acc["equipment"]] == ["fired_heater"]

    scaled = dict(furnace, power_GJ_per_t=duty * ea.PRIMARY_EFF)
    scaled_result = ea.account(_plant([scaled]), tmp, furnace_duty=True)
    assert scaled_result["balances"]["electricity_GJ_per_t"] == 0.0

    shaft_driven = dict(furnace, shaft_power_GJ_per_t=0.2, power_GJ_per_t=0.2,
                        electricity_GJ_per_t=0.2)
    shaft_result = ea.account(_plant([shaft_driven]), tmp, furnace_duty=True)
    assert shaft_result["balances"]["electricity_GJ_per_t"] == 0.2

    legacy = ea.account(_plant([dict(furnace)]), tmp)
    assert legacy["accounting"]["energy"]["electricity_final_GJ_per_t"] == duty
    assert "furnace_capex_basis" not in legacy["accounting"]

    mixed = dict(furnace, power_GJ_per_t=0.2, electricity_GJ_per_t=0.2,
                 purchased_fuel_GJ_per_t=2.0, fuel_fired_GJ_per_t=duty / ea.FIRED_EFF)
    mix = ea.account(_plant([mixed]), tmp, furnace_duty=True)
    assert mix["balances"]["electricity_GJ_per_t"] == 0.2
    assert mix["balances"]["purchased_fuel_GJ_per_t"] == 2.0
    assert mix["physics"]["units"][0]["furnace_absorbed_GJ_per_t"] == duty


def t6_bounded(tmp):
    import a22_impact
    m = types.SimpleNamespace(PARAMS={"design.recovery": 0.95, "x.broken": 1.0})

    def ref():
        r = m.PARAMS["design.recovery"]
        if r > 1:
            raise ValueError("invalid recoveries")
        if abs(m.PARAMS["x.broken"] - 1.0) > 1e-12:
            raise ValueError("breaks")
        return {"cost_usd_per_t": 1000.0 / r}
    m.reference = ref
    E, un, note = a23.bounded_elasticity(m, "design.recovery", 0.95, 1000 / 0.95, 0.1, a22_impact._cost_err)
    assert not un and E is not None and -1.3 < E < -0.8 and "domain limit" in note and "invalid recoveries" in note, (E, note)
    E, un, note = a23.bounded_elasticity(m, "x.broken", 1.0, 1000 / 0.95, 0.1, a22_impact._cost_err)
    assert un and E is None and "both sides" in note, note
    assert m.PARAMS == {"design.recovery": 0.95, "x.broken": 1.0}


def t7_wiring(tmp):
    import build_mode
    import a22
    assert build_mode.FEEDBACK_AMENDMENT >= a23.FURNACE_DUTY_AMENDMENT
    ws = tmp / "stamp"
    ws.mkdir()
    (ws / "build_version.json").write_text(json.dumps({"version": "V3.6-hybrid-workflow", "amendment": "A23"}), encoding="utf-8")
    assert a23.on_ws(ws)
    m = types.SimpleNamespace(plant_cost=lambda r: None, reference=lambda: None)
    a22.wrap_model(m, ws)
    assert getattr(m, "_a23_wrapped", False)
    for w in ("electric heater", "library", "domain limit", "energy_GJ_per_t"):
        assert w in a23.PROMPT, w
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert "a23.install(self)" in src
    bm = (A / "build_mode.py").read_text(encoding="utf-8")
    assert "a23.check(self, m, ref)" in bm and "bounded=a23_on(self)" in bm and "model_isolation.load(self.ws)" in bm


def t8_replay(tmp):
    runs = [RUNS / f"nh3dec_a22_{r}" for r in ("r1b", "r2", "r3")]
    if not all((r / "model.py").exists() for r in runs):
        return "skipped (A22 workspaces absent)"
    m = mi.load(runs[0], quiet=True)
    assert "unitops.pump" in m._library_patches
    for r in runs[1:]:
        m = mi.load(r, quiet=True)
        a23.wrap_model(m, r)
        ref = m.reference()
        heaters = [i for i in ref["accounting"]["equipment"] if "electric" in i["note"]]
        assert heaters and all(i["bare_module_usd"] > 0 for i in heaters), ref["accounting"]["equipment"]
    import evaluate_builds
    out = evaluate_builds.main("nh3dec", [str(r) for r in runs], output_dir=str(tmp / "eval"))
    assert not out.get("build_errors"), out.get("build_errors")
    caps = {Path(k).name: v["tea"]["installed capital per annual t H2"]["model"] for k, v in out["builds"].items()}
    assert all(c and c > 100 for c in caps.values()), caps
    from physics_gate import check_physics
    res = {"capital": caps}
    for name in ("ch4_a22_d1", "pdh_a22_d1"):
        ws = RUNS / name
        if not (ws / "model.py").exists():
            continue
        m = mi.load(ws, quiet=True)
        a23.wrap_model(m, ws)
        ref = m.reference()
        fl = json.loads((ws / "flowsheet.json").read_text(encoding="utf-8"))
        bad = [f for f in check_physics(m, ref, fl) if f.startswith("accounting")]
        assert not bad, (name, bad)
        res[name] = round(ref["accounting"]["capex_usd_per_t_y"], 1)
    return json.dumps(res)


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
    print(f"validate_a23: {n_ok}/{len(results)}")
    sys.exit(0 if n_ok == len(results) else 1)
