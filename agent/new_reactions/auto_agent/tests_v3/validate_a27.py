"""A27 numerical and reporting regressions, with a deterministic build-mode integration test."""
import csv
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pandas as pd

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import a19
import a22
import a22_impact
import a22_metrics
import a25
import a27
import build_mode
from physics_gate import equilibrium_conversion


RX = dict(key="CO2", cofeed="H2", product="CH4", nu={"CO2": -1, "H2": -4, "CH4": 1, "H2O": 2})
OP = dict(T_K=600., P_bar=6., per_pass_conversion=.22)


def row(idx, name, rate, sel, **extra):
    rec = dict(paper="p", idx=idx, catalyst=name, T_K=523., P_bar=1., y_key=.1, y_cofeed=.4, X=.1, S=sel, r=rate,
               components=[["Ni", 2]], t_cycle_h=240, location="Table 1", page=3, sv="1000 1/h", sv_basis="per_volume",
               lab_pressure_reported=True, plant_T_K=600., plant_P_bar=6., per_pass=.22, lab_equilibrium_status="below_limit")
    rec.update(extra)
    rec["cost"] = plant_cost(rec)["cost_usd_per_t"]
    return rec


def plant_cost(r):
    cost = 100 + (1 - r["S"]) * 300 + 10 / r["r"]
    return dict(cost_usd_per_t=cost, operating=dict(OP), parts=dict(feed=cost))


def test_feed():
    hours = build_mode.chain.comparison_age_hours
    assert hours(dict(value=1800, unit="s")) == hours(dict(value=30, unit="min")) == .5
    assert hours(dict(value=0, unit="")) == 0 and hours(dict(value=10, unit="unknown")) is None
    rec = row(0, "A", 8, .88)
    limit = a27.record_limit(RX, rec)
    independent = equilibrium_conversion(RX["nu"], "CO2", {"CO2": .1, "H2": .4, "Ar": .5}, 523, 1)
    assert math.isclose(independent, limit, rel_tol=1e-12) and 0 < limit < 1
    assert a27.record_limit(RX, dict(rec, y_cofeed=.2)) < .51
    assert a27.record_limit(RX, dict(rec, y_cofeed=0)) == 0
    for changes in (dict(y_cofeed=None), dict(y_cofeed=.95), dict(y_key=0), dict(lab_pressure_reported=False)):
        assert a27.record_limit(RX, dict(rec, **changes)) is None
    borderline = dict(rec, X=(limit + 1) * .5 * a22.SAT_FRAC)
    assert not a22.saturated(SimpleNamespace(REACTION=RX), borderline)
    assert a22.saturated(SimpleNamespace(REACTION=RX, _a27_research=True), borderline)


def test_choices():
    m = SimpleNamespace(plant_cost=plant_cost, REACTION=RX)
    fast, cheap = row(1, "fast", 12., .78), row(2, "selective", 8., .98)
    other = [row(3, "near", 100., 1., lab_equilibrium_status="lower_bound"),
             row(4, "unknown", 70., 1., lab_equilibrium_status="unassessed"),
             row(5, "diff temp", 4., .8, T_K=520.), row(6, "diff plant", 4., .8, per_pass=.10),
             row(7, "diff cofeed", 4., .8, y_cofeed=.25), row(8, "diff sv basis", 4., .8, sv_basis="per_mass"),
             row(9, "aged", 4., .8, time_on_stream_h=30.)]
    result = a27.matched_choices(m, [cheap, *other, fast])
    assert (result["groups"], result["switches"], result["above_5pct"], result["matched_records"]) == (1, 1, 1, 2)
    assert sum(result["excluded_records"].values()) + result["matched_records"] == len(other) + 2
    example = result["example"]
    gap = fast["cost"] - cheap["cost"]
    assert math.isclose(example["gap_usd_per_t"], gap)
    assert example["property_test"]["priority"] == "selectivity"
    trial = next(t for t in example["property_test"]["trials"] if t["property"] == "selectivity")
    assert math.isclose(trial["increase_usd_per_t"], 60) and trial["remaining_gap_usd_per_t"] < 0
    assert "paired measurement" in "\n".join(a27.report_lines(result))
    assert a27.matched_choices(m, list(reversed([cheap, *other, fast]))) == result
    assert a27.matched_choices(m, [cheap, dict(fast, r=cheap["r"])])["switches"] == 0
    assert a27.matched_choices(m, [cheap, dict(fast, cost=cheap["cost"])])["switches"] == 0
    assert a27.matched_choices(m, [fast, dict(cheap, paper="elsewhere")])["groups"] == 0
    drift = a27.matched_choices(m, [cheap, dict(fast, cost=fast["cost"] + 1)])["example"]
    assert drift["property_test"]["priority"] is None and drift["property_test"]["status"] != "evaluated"
    # The cheapest record of a laboratory leader can differ from its rate anchor.
    repeat = dict(fast, idx=11, r=11., S=.8)
    repeat["cost"] = plant_cost(repeat)["cost_usd_per_t"]
    example = a27.matched_choices(m, [fast, cheap, repeat])["example"]
    assert example["lab_choice"]["idx"] == 11 and example["lab_rate_record"]["idx"] == 1


def test_table():
    m = SimpleNamespace(_a27_research=True)
    df = pd.DataFrame([row(1,"A",4.,.8), row(2,"a ",100.,.99), row(1,"A",4.,.8,paper="q"), row(3,"B",3.,.75)])
    df["saturated"] = [False, True, False, False]
    table = a22_metrics.catalyst_table(m, df, 0, {("p", "a")})
    assert len(table) == 3 and sum(r["leading"] for r in table) == 1
    assert [r["lab_rank"] for r in table] == [1, 1, 3]
    assert {r["lab_rate_max"] for r in table} == {3., 4.}
    assert all(r["plant_T_K_of_best"] == 600. and r["lab_T_K_of_best"] == 523. for r in table)


def test_entry(ws, version="A27"):
    class Harness(build_mode.BuildMixin):
        amendment = "A27"
        build_version = "V3.6-hybrid-workflow"
        def _fingerprint(self):
            return "fixture"
        def _check_inputs_key(self, fp):
            return fp
        def _records(self):
            return recs
        def _load_model(self):
            return model

    h = Harness()
    h.amendment = version
    h.ws = ws
    recs = [row(1, "fast", 12., .78), row(2, "selective", 8., .98), row(3, "third", 6., .9)]
    model = SimpleNamespace(_a27_research=True, REACTION=RX, plant_cost=plant_cost, PARAMS={"zero": 0.})
    ref = dict(plant_cost(recs[0]), record=recs[0], name="fixture")
    model.reference = lambda: ref
    (ws/"model.py").write_text("# fixture model supplied by the test harness\n")
    (ws/"build_version.json").write_text(json.dumps(dict(amendment=version, version=h.build_version)))
    (ws/"model_check.json").write_text(json.dumps(dict(passed=True, check_inputs_key="fixture", input_fingerprint="fixture")))
    (ws/"sources.csv").write_text("parameter,type\nzero,assumption\n")
    assert a22_impact.compute(ws, model, ref, recs, bounded=True)["undefined_relative_elasticity_at_zero"] == ["zero"]
    reply = json.loads(h.b_run_analysis())
    assert reply["productivity_switches"] == 1 and "matched_choices" not in reply
    an = a25.checkpoint(h, "run_analysis")
    if version >= a27.ACCOUNT_VERSION:
        assert an["cheapest"]["lab_P_bar"] == 1. and an["cheapest"]["plant_P_bar"] == 6.
        assert an["matched_choices"]["example"]["cost_bridge"]["status"] == "reconciled"
    assert an["matched_choices"]["example"]["property_test"]["priority"] == "selectivity"
    assert "a22_metrics_error" not in an and an["a22_metrics"]["lab_vs_plant"]["tied_ranks"]
    assert (ws/"fig_ranking.png").stat().st_size > 0
    assert json.loads(h.b_run_analysis())["reused"]
    with (ws/"costs.csv").open(encoding="utf8") as f:
        assert all(r["lab_equilibrium_status"] == "below_limit" for r in csv.DictReader(f))
    a19.render(h)
    assert "paired measurement" in (ws/"report.md").read_text(encoding="utf-8")
    df = pd.DataFrame(recs)
    df["r"] = 1.
    mt, _ = a22_metrics.analyse(model, df, ref, recs, an["a22_ranking"])
    assert mt["lab_vs_plant"]["spearman_lab_rate_vs_plant"] is None and mt["lab_vs_plant"]["lab_top_is_plant_top"]


if __name__ == "__main__":
    test_feed()
    test_choices()
    test_table()
    with TemporaryDirectory() as tmp:
        test_entry(Path(tmp))
    with TemporaryDirectory() as tmp:
        test_entry(Path(tmp), a27.ACCOUNT_VERSION)
    print("A27 PASS: feed equilibrium, paired choices, property replay, ranked table, build and report")
