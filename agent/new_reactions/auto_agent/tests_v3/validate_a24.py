"""Offline A24 regressions using synthetic cases and the fixed shared price table."""

import copy
import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))

import a23
import a24
import audit_holdout
import equipment_auto
import idaes_adapter
import replicate_compare as comparison
from unitops import reaction_heat, stream_lhv

PRIMARY = {"CO2": -1, "H2": -3, "CH3OH": 1, "H2O": 1}
SIDE = {"CO2": -1, "H2": -1, "CO": 1, "H2O": 1}
REACTION = {"nu": PRIMARY, "key": "CO2", "product": "CH3OH"}


def expect_error(fn, expected):
    try:
        fn()
    except ValueError as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError(f"expected {expected}")


def reactor():
    t, main, side = 503.15, 32, 28
    inlet = {"CO2": 200, "H2": 600}
    return dict(T_K=t, P_bar=70, feed_mol_frac={"CO2": .25, "H2": .75}, per_pass_conversion=.3,
                inlet_kmol_per_t=inlet,
                outlet_kmol_per_t={"CO2": 140, "H2": 476, "CO": 28, "CH3OH": 32, "H2O": 60},
                reaction_paths=[dict(nu=PRIMARY, extent_kmol_per_t=main), dict(nu=SIDE, extent_kmol_per_t=side)],
                heat_duty_GJ_per_t=reaction_heat(PRIMARY, main, t) + reaction_heat(SIDE, side, t),
                selectivity_basis=dict(kind="assumed", low=.45, high=.65, source="synthetic selectivity scenario"))


def reaction_closure():
    r = reactor()
    calculated = a24.reactor_balance(r, REACTION)
    assert calculated["path_heat_GJ_per_t"][0] < 0 < calculated["path_heat_GJ_per_t"][1]
    # A36: -0.743400 before the CH3OH Cp refit on the TRC tables (the A16 fit extrapolated HEOS_FIT above 620 K)
    assert math.isclose(calculated["heat_GJ_per_t"], -.742976, abs_tol=1e-6)
    assert calculated["primary_conversion"] == .16 and calculated["total_key_conversion"] == .3
    bad = dict(r, heat_duty_GJ_per_t=calculated["path_heat_GJ_per_t"][0])
    expect_error(lambda: a24.reactor_balance(bad, REACTION), "net reactor heat")
    bad = dict(r, outlet_kmol_per_t=dict(r["outlet_kmol_per_t"], CO=0))
    expect_error(lambda: a24.reactor_balance(bad, REACTION), "reactor CO flow")
    bad = dict(r, selectivity_basis=dict(kind="measured", source="fixture", value=32 / 60, T_K=503.15, P_bar=20))
    expect_error(lambda: a24.reactor_balance(bad, REACTION), "measured selectivity P_bar")


def fuel_and_thermal(tmp):
    gas = {"CO": 0.03}
    available = stream_lhv(gas)
    source = dict(name="purge", type="other", material_outlets_kmol_per_t={"tail gas": gas})
    heater = dict(name="heater", type="furnace", heat_duty_GJ_per_t=1.0, internal_fuel_GJ_per_t=available,
                  fuel_from_streams_GJ_per_t={"tail gas": available}, purchased_fuel_GJ_per_t=1.0 / .85 - available,
                  fuel_fired_GJ_per_t=1.0 / .85,
                  thermal_service_ids={"heat_duty_GJ_per_t": "column duty"})
    column = dict(name="column", type="heat_exchanger", heat_duty_GJ_per_t=1.0,
                  thermal_service_ids={"heat_duty_GJ_per_t": "column duty"})
    steam = dict(name="steam", type="heat_exchanger", recovered_heat_GJ_per_t=.4, cooling_duty_GJ_per_t=.4,
                 thermal_service_ids={"recovered_heat_GJ_per_t": "steam duty", "cooling_duty_GJ_per_t": "steam duty"})
    flow = dict(streams=[dict(name="tail gas", species=["CO"], **{"from": "purge", "to": "heater"})])
    unit_list = [source, heater, column, steam]
    assert a24.fuel_balance(unit_list, flow)["available_GJ_per_t"]["tail gas"] == available
    invalid = dict(heater, internal_fuel_GJ_per_t=4.69, fuel_from_streams_GJ_per_t={"tail gas": 4.69},
                   fuel_fired_GJ_per_t=4.69, purchased_fuel_GJ_per_t=0)
    expect_error(lambda: a24.fuel_balance([source, invalid], flow), "stream LHV")
    physical = dict(units=unit_list, reactor=reactor(),
                    thermal_service_owners={"column duty": dict(unit="heater", field="heat_duty_GJ_per_t"),
                                            "steam duty": dict(unit="steam", field="recovered_heat_GJ_per_t",
                                                               source="reaction_heat")})
    suppressed = a24.thermal_owners(physical, dict(heat_GJ_per_t=-.45))
    assert suppressed == {("column", "heat_duty_GJ_per_t"), ("steam", "cooling_duty_GJ_per_t")}
    for u in unit_list:
        u["purchased_energy_GJ_per_t"] = 0
    out = equipment_auto.account(dict(physics=physical, balances={"capacity_t_per_y": 100_000},
                                       parts={"catalyst": 800}), tmp, furnace_duty=True,
                                 engineering={"failures": [], "catalyst": {"usd_per_t_product": 10}},
                                 suppressed=suppressed)
    assert not out["accounting"]["engineering"]["failures"]
    assert out["parts"]["catalyst"] == 10
    assert [i["kind"] for i in out["accounting"]["equipment"] if i["role"] in ("heat", "exchange")] == [
        "fired_heater", "heat_exchanger"]
    assert math.isclose(sum(i["installed_usd"] for i in out["accounting"]["equipment"]), out["balances"]["capex_usd"])
    expect_error(lambda: a24.thermal_owners(physical, dict(heat_GJ_per_t=-.1)), "exceeds available")
    independent = copy.deepcopy(physical)
    u = independent["units"][3]
    u["thermal_service_ids"]["cooling_duty_GJ_per_t"] = "independent cooling"
    independent["thermal_service_owners"]["independent cooling"] = dict(unit="steam", field="cooling_duty_GJ_per_t")
    assert ("steam", "cooling_duty_GJ_per_t") not in a24.thermal_owners(independent, dict(heat_GJ_per_t=-.45))


def catalyst_pricing_and_build(tmp):
    prices = json.loads((A / "prices.json").read_text(encoding="utf-8"))["prices"]
    base = prices["catalyst_support_and_manufacturing"]["value"]
    rhenium = prices["metal_Re"]["value"]
    rec = {"components": [["Re", 1], ["Cu", .2], ["Pt", None]]}
    replacement = {"catalyst_replacement_kg_per_t": .2}
    params = {"catalyst.assumed_loading_wt_pct.Pt": .1}
    price = a24.catalyst_cost(replacement, rec, params, prices)
    expected = base + rhenium / 100 + .002 * prices["metal_Cu"]["value"] + .001 * prices["metal_Pt"]["value"]
    assert math.isclose(price["usd_per_kg_catalyst"], expected) and price["metals"][2]["loading_assumed"]
    expect_error(lambda: a24.catalyst_cost(replacement, rec, {}, prices), "missing Pt loading")
    expect_error(lambda: a24.catalyst_cost(replacement, {"components": [["Xx", 1]]}, {}, prices), "absent from prices")
    (tmp / "build_version.json").write_text('{"amendment":"A24"}', encoding="utf-8")
    (tmp / "flowsheet.json").write_text("{}", encoding="utf-8")
    (tmp / "prices.json").write_text(json.dumps({"prices": prices}), encoding="utf-8")
    r = reactor()
    from types import SimpleNamespace
    def model_cost(rec):
        u = dict(name="reactor", type="reactor", heat_duty_GJ_per_t=r["heat_duty_GJ_per_t"])
        recovery = 1 / a24.reactor_balance(r, REACTION)["gross_product_t_per_t"]
        return dict(physics=dict(reactor=r, units=[u], **replacement), balances={"capacity_t_per_y": 100_000},
                    parts={"feed": 100, "catalyst": 0}, operating={"product_recovery": recovery})
    def reference():
        return dict(m.plant_cost(rec), record=rec)
    m = SimpleNamespace(REACTION=REACTION, PARAMS=params, plant_cost=model_cost, reference=reference)
    a23.wrap_model(m, tmp)
    ref = m.reference()
    assert not ref["accounting"]["engineering"]["failures"]
    assert math.isclose(ref["parts"]["catalyst"], .2 * expected)
    assert ref["accounting"]["engineering"]["reaction"]["path_count"] == 2


def comparison_coverage(tmp):
    saved = comparison._run_worker
    x = "design.per_pass_conversion"
    setting = {"design.reactor_T_K": 493.15, "design.reactor_P_bar": 50, x: .35,
               "design.product_recovery": .995, "basis.capacity_t_per_y": 100_000}
    runs = [tmp / n for n in ("a", "b", "c")]
    upper = {"a": .2687, "b": .2806, "c": .2368}

    def run_worker(run, request, records):
        def actual(vals):
            return dict(vals, **{x: min(vals[x], upper[run.name])})
        def probe(vals):
            if run.name == "b" and vals[x] > upper[run.name]:
                return dict(failures=["conversion exceeds equilibrium limit"])
            applied = actual(vals)
            return dict(actual=applied, failures=comparison.mismatch(vals, applied))
        own = dict(cost=800.0, parts={"feed": 550}, actual=actual(setting), ideal=750)
        if "probes" in request:
            return dict(probes=[probe(vals) for vals in request["probes"]])
        if "common" in request:
            return dict(own=own, common=dict(own, actual=actual(request["common"]), cost=800 + 10 * len(run.name)),
                        common_costs={}, single={})
        return dict(own=own, own_settings=setting, settings_map={k: [k] for k in setting}, own_costs={})
    try:
        comparison._run_worker = run_worker
        result = comparison.compare(tmp / "acceptable", runs)
        assert result["comparison_coverage"]["complete"] and result["common_setting"][x] <= upper["c"]
        assert any(t["runs"]["b"]["failures"] for t in result["common_probes"][:1])
        assert comparison.mismatch(setting, {"design.per_pass_conversion": .22})
        def fail_run(run, request, records):
            if run.name == "b" and "probes" in request:
                return dict(error="refuses every setting")
            return run_worker(run, request, records)
        comparison._run_worker = fail_run
        result = comparison.compare(tmp / "incomplete", runs)
        assert result["comparison_coverage"]["common"] == 0 and result["reference_spread"]["common_setting"] is None
        assert "0/3 models verified" in (tmp / "incomplete" / "replicates.md").read_text(encoding="utf-8")
    finally:
        comparison._run_worker = saved


def audit_provenance(tmp):
    holdout = tmp / "manifest.json"
    holdout.write_text(json.dumps({"dois": ["10.9999/fictional"], "keyword_sets": [["validation", "construction"]],
                                  "pass_rule": {}}),
                       encoding="utf-8")
    run = tmp / "run"
    run.mkdir()
    (run / "build_version.json").write_text('{"amendment":"A24"}', encoding="utf-8")
    (run / "trace.jsonl").write_text('{"holdout_withheld": true, "result": "10.9999/fictional"}\n', encoding="utf-8")
    (run / "report.md").write_text("## Validation and construction\n", encoding="utf-8")
    first = audit_holdout.audit(run, "example", holdout_path=holdout, output_dir=tmp / "audit")
    assert first["eligible"] and first["searches_withheld"] == 1 and first["hits"][0]["kind"] == "notice"
    (run / "sources.csv").write_text("source,parameter\nhttps://doi.org/10.9999/fictional,test\n", encoding="utf-8")
    second = audit_holdout.audit(run, "example", holdout_path=holdout, output_dir=tmp / "audit")
    assert not second["eligible"] and second["leak"] and second["confirmed_hits"]
    from evaluate_builds import main
    scored = main("example", [run], holdout_path=holdout, output_dir=tmp / "scored")
    assert scored["primary_build_median_reference"] is None
    assert scored["build_errors"][run.name].startswith("confirmed source exposure")


def idaes_scope():
    r = reactor()
    physical = dict(reactor=r, units=[dict(name="R", type="reactor"), dict(name="U", type="offsites")])
    ref = dict(physics=physical, accounting={"engineering": {}})
    case, _, _ = idaes_adapter.reference_case(ref)
    spec = case["units"][0]
    assert spec["type"] == "StoichiometricReactor" and spec["extents_kmol_per_t"] == [32, 28]
    solved = dict(ok=True, solver_status="optimal", units=[dict(name="R", heat_duty_GJ_per_t=r["heat_duty_GJ_per_t"])])
    with patch.object(idaes_adapter, "run", return_value=solved):
        result = idaes_adapter.idaes_check(ref)
        assert result["unit_coverage"]["R"]["status"] == "PASS"
        assert result["unit_coverage"]["U"]["status"] == "NOT_COVERED"
        assert result["status"] == "WARNING"
        physical["units"][0]["idaes_case"] = {"feed": {"CO2": 100, "H2": 300}}
        result = idaes_adapter.idaes_check(ref)
        assert result["unit_coverage"]["R"]["status"] == "INCOMPARABLE" and not result["comparisons"]


if __name__ == "__main__":
    reaction_closure()
    print("reaction enthalpy, species closure and measurement conditions: PASS")
    idaes_scope()
    print("IDAES coverage and comparable basis: PASS")
    for test in (fuel_and_thermal, catalyst_pricing_and_build, comparison_coverage, audit_provenance):
        with TemporaryDirectory() as folder:
            test(Path(folder))
        print(f"{test.__name__}: PASS")
