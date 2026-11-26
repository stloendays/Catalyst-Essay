"""Offline checks for amendment A21 (no API or LLM call).

1 source weights: venue, citations per year, recency, classic floor; cached venue statistics; paper_weights.json keyed by
  DOI and paper stem; weighted catalyst medians
2 semantic fingerprint: reformatting JSON/CSV/py keeps the A21 fingerprint (and the flowsheet hash); a content change
  does not; A20 builds keep the byte fingerprint
3 knowledge cache: exact hit without computing, interpolation inside a bracket, computed outside it (no silent
  extrapolation), stale entries recomputed after a database-version change; exact cache of correlation estimates
4 compact outputs: sensitivity and assumption summaries keep every debt item; errors and failed checks verbose; text
  head/tail; short outputs and list tools unchanged; full text saved
5 check_model: passing on new inputs chains run_analysis, run_sensitivity, assess_assumptions in one call; unchanged
  inputs return the stored result; no chain in a close-out or before the analysis stage
6 wiring: amendment A21 stamped; runner passes the screening model and the A21 prompt; generic text
7 query_dft: reduced formulas, Alexandria then JARVIS, light model only for a request in words, cache, citable rows
"""
import json
import sys
import tempfile
import types
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A.parent))
sys.path.insert(0, str(A.parents[1] / "extraction"))
import a21  # noqa: E402
import build_mode as bm  # noqa: E402


def t1_weights(tmp):
    w_top = a21.weight(cites=150, year=2022, citedness=15.0, now_year=2026)
    w_low = a21.weight(cites=3, year=2022, citedness=1.0, now_year=2026)
    w_old = a21.weight(cites=900, year=2001, citedness=3.0, now_year=2026)
    w_unknown = a21.weight(cites=0, year=None, citedness=None, now_year=2026)
    assert w_top["weight"] > 0.75 > w_low["weight"], (w_top, w_low)
    assert w_old["classic"] and w_old["weight"] >= 0.85
    assert w_unknown["weight"] >= a21.WEIGHT_FLOOR and not w_unknown["classic"]
    old = a21.LIB
    a21.LIB = tmp / "lib"
    a21.LIB.mkdir()
    (a21.LIB / a21.VENUE_FILE).write_text(json.dumps({"journal a": {"citedness": 12.0}, "journal b": {"citedness": 0.8}}),
                                          encoding="utf-8")
    try:
        ws = tmp / "w1"
        ws.mkdir()
        rows = [dict(doi="10.1/AAA", venue="Journal A", cites="200", year="2021"),
                dict(doi="10.1/bbb", venue="Journal B", cites="4", year="2023"),
                dict(doi="10.1/ccc", venue="Unknown venue", cites="10", year="2019")]
        w = a21.paper_weights(ws, rows, fetch=False)
        assert set(w) == {"10.1/aaa", "10.1/bbb", "10.1/ccc"} and w["10.1/aaa"]["weight"] > w["10.1/bbb"]["weight"]
        assert w["10.1/ccc"]["venue_score"] == 0.5
        bp = a21.weight_by_paper(ws)
        assert bp["10_1_AAA"] == w["10.1/aaa"]["weight"]
    finally:
        a21.LIB = old
    rows = [dict(catkey="x", catalyst="X", paper="p1", cost=100.0), dict(catkey="x", catalyst="X", paper="p2", cost=300.0),
            dict(catkey="x", catalyst="X", paper="p2", cost=320.0), dict(catkey="y", catalyst="Y", paper="p3", cost=200.0)]
    out = a21.weighted_catalysts(rows, {"p1": 0.9, "p2": 0.3, "p3": 0.5})
    x = next(o for o in out if o["catalyst"] == "X")
    assert x["weighted_median_cost"] == 100.0 and x["papers"] == 2 and x["min_cost"] == 100.0, x
    out2 = a21.weighted_catalysts(rows, {"p1": 0.2, "p2": 0.9, "p3": 0.5})
    assert next(o for o in out2 if o["catalyst"] == "X")["weighted_median_cost"] == 300.0


class Stub(bm.BuildMixin):
    def __init__(self, ws, amendment="A21"):
        ws.mkdir(parents=True, exist_ok=True)
        self.ws, self.tok = ws, {}
        self.stage, self.build_version, self.amendment, self.trace = "model_checks", "V3.6-hybrid-workflow", amendment, []
        self.calls = []

    def log(self, rec):
        self.trace.append(rec)

    def _check_model(self):
        self.calls.append("check_model")
        (self.ws / "model_check.json").write_text(json.dumps(dict(passed=True, failures={},
                                                                  input_fingerprint=self._fingerprint())), encoding="utf-8")
        return json.dumps(dict(passed=True, failures={}))

    def b_run_analysis(self):
        self.calls.append("run_analysis")
        (self.ws / "analysis.json").write_text(json.dumps(dict(reference=dict(cost=100.0), n_usable=3,
                                                               cheapest=dict(catalyst="c"))), encoding="utf-8")
        return "{}"

    def b_run_sensitivity(self):
        self.calls.append("run_sensitivity")
        return "{}"

    def b_assess_assumptions(self):
        self.calls.append("assess_assumptions")
        (self.ws / "evidence_debt.json").write_text(json.dumps(dict(items=[dict(item="k", status="open")])), encoding="utf-8")
        return "{}"


def _files(ws):
    (ws / "basis.json").write_text(json.dumps({"b": 1, "a": {"x": 2}}, indent=2), encoding="utf-8")
    (ws / "flowsheet.json").write_text(json.dumps({"units": [1, 2]}), encoding="utf-8")
    (ws / "sources.csv").write_text("parameter,value\nk,1\n", encoding="utf-8")
    (ws / "model.py").write_text("PARAMS = {'k': 1}\n", encoding="utf-8")


def t2_fingerprint(tmp):
    h = Stub(tmp / "w2")
    _files(h.ws)
    f0, fl0 = h._fingerprint(), h._flow_hash(h.ws / "flowsheet.json")
    (h.ws / "basis.json").write_text('{"a": {"x": 2},\n   "b": 1}\n', encoding="utf-8")
    (h.ws / "flowsheet.json").write_text('{ "units" : [1,2] }', encoding="utf-8")
    (h.ws / "sources.csv").write_text("parameter,value  \r\nk,1\r\n\r\n", encoding="utf-8")
    (h.ws / "model.py").write_text("PARAMS = {'k': 1}   \n\n", encoding="utf-8")
    assert h._fingerprint() == f0 and h._flow_hash(h.ws / "flowsheet.json") == fl0
    (h.ws / "basis.json").write_text('{"a": {"x": 3}, "b": 1}', encoding="utf-8")
    assert h._fingerprint() != f0
    h20 = Stub(tmp / "w2b", "A20")
    _files(h20.ws)
    g0 = h20._fingerprint()
    (h20.ws / "basis.json").write_text('{"a": {"x": 2}, "b": 1}', encoding="utf-8")
    assert h20._fingerprint() != g0


def t3_cache(tmp):
    old = a21.CACHE_DIR, a21._db_version
    a21.CACHE_DIR = tmp / "kc"
    calls = []

    def compute(species, props, T):
        calls.append((tuple(props), T))
        vals = {"Tc_K": 304.13, "Cp_gas_J_mol_K": 30.0 + 0.01 * (T or 0), "Psat_bar": 1e-3 * (T or 0)}
        return {"species": species, "values": {p: vals[p] for p in props}}
    try:
        a21._db_version = lambda: "db v1"
        r = a21.cached_lookup(tmp, "CO2", ["Tc_K", "Cp_gas_J_mol_K"], 600.0, compute)
        assert r["cache"] == {"Tc_K": "computed", "Cp_gas_J_mol_K": "computed (outside the stored range)"}, r["cache"]
        r = a21.cached_lookup(tmp, "carbon dioxide", ["Tc_K", "Cp_gas_J_mol_K"], 600.0, compute)
        assert r["cache"] == {"Tc_K": "exact", "Cp_gas_J_mol_K": "exact"} and len(calls) == 1
        a21.cached_lookup(tmp, "CO2", ["Cp_gas_J_mol_K"], 620.0, compute)
        n = len(calls)
        r = a21.cached_lookup(tmp, "CO2", ["Cp_gas_J_mol_K"], 610.0, compute)
        assert r["cache"]["Cp_gas_J_mol_K"].startswith("interpolated") and len(calls) == n
        assert abs(r["values"]["Cp_gas_J_mol_K"] - 36.1) < 1e-9
        r = a21.cached_lookup(tmp, "CO2", ["Cp_gas_J_mol_K"], 700.0, compute)
        assert r["cache"]["Cp_gas_J_mol_K"].startswith("computed") and len(calls) == n + 1
        a21._db_version = lambda: "db v2"
        r = a21.cached_lookup(tmp, "CO2", ["Tc_K"], None, compute)
        assert r["cache"]["Tc_K"].startswith("stale") and r["database_version"] == "db v2"
        est = []
        f = lambda ws, m, i: est.append(1) or {"value": 2.0, "method": m}   # noqa: E731
        assert a21.cached_estimate(tmp, "m1", {"a": 1}, f, "v1")["value"] == 2.0
        assert a21.cached_estimate(tmp, "m1", {"a": 1}, f, "v1")["cache"] == "exact" and len(est) == 1
        a21.cached_estimate(tmp, "m1", {"a": 1}, f, "v2")
        assert len(est) == 2
    finally:
        a21.CACHE_DIR, a21._db_version = old


def t4_compact(tmp):
    h = types.SimpleNamespace(ws=tmp / "w4")
    h.ws.mkdir()
    sens = dict(reference_cost=624.3, reference_energy_GJ_per_t=7.1, base_cheapest="c1", n_records=80,
                parameters=[dict(parameter=f"p{i}", cost_swing_pct=float(i), min_spearman=0.99, cheapest_changes=(i == 3),
                                 low={"value": 1, "cost": 1.0}, high={"value": 2, "cost": 2.0}) for i in range(60)],
                conclusion_robust={"cheapest_unchanged": 59, "n": 60}, infeasible_bounds=[])
    s = json.dumps(sens)
    out = json.loads(a21.compact(h, "run_sensitivity", s, 7))
    assert out["status"] == "ok" and out["result"]["largest_swings"][0]["parameter"] == "p59"
    assert out["result"]["cheapest_changes"] == ["p3"] and (h.ws / out["full_output"]).read_text(encoding="utf-8") == s
    assert len(json.dumps(out)) < 2500
    debt = dict(reference={"cost": 1}, items=[dict(item=f"d{i}", status="open", cost_swing_pct=11.0, energy_swing_pct=1.0)
                                              for i in range(12)], probes=[{"x": "y" * 300}] * 30)
    out = json.loads(a21.compact(h, "assess_assumptions", json.dumps(debt), 8))
    assert [x["item"] for x in out["result"]["debt_items"]] == [f"d{i}" for i in range(12)]
    bad = json.dumps(dict(passed=False, failures={"x": ["y" * 3000]}))
    assert a21.compact(h, "check_atomic", bad, 9) == bad
    text = "\n".join(f"line {i}" for i in range(500))
    c = a21.compact(h, "run_python", text, 10)
    assert c.startswith("line 0") and c.endswith("line 499") and "tool_outputs/010_run_python.txt" in c and len(c) < len(text)
    err = text + "\nTraceback (most recent call last):\nValueError: x"
    assert a21.compact(h, "run_python", err, 11) == err
    assert a21.compact(h, "download_papers", "x" * 9000, 12) == "x" * 9000
    assert a21.compact(h, "run_analysis", '{"a": 1}', 13) == '{"a": 1}'


def t5_chain(tmp):
    h = Stub(tmp / "w5")
    _files(h.ws)
    out = json.loads(h.b_check_model())
    assert "chained" not in out and h.calls == ["check_model"]            # model_checks stage, no analysis yet
    h.stage = "feedback"
    (h.ws / "model.py").write_text("PARAMS = {'k': 2}\n", encoding="utf-8")
    out = json.loads(h.b_check_model())
    assert h.calls[1:] == ["check_model", "run_analysis", "run_sensitivity", "assess_assumptions"], h.calls
    assert out["chained"]["key_results"]["open_debt"] == ["k"] and "resolve" in out["chained"]["next_action"]
    n = len(h.calls)
    out = json.loads(h.b_check_model())
    assert out["unchanged"] and len(h.calls) == n                          # stored result, nothing recomputed
    (h.ws / "basis.json").write_text('{"b":1,"a":{"x":2}}', encoding="utf-8")   # formatting only
    assert json.loads(h.b_check_model())["unchanged"]
    h.closeout = True
    (h.ws / "model.py").write_text("PARAMS = {'k': 3}\n", encoding="utf-8")
    out = json.loads(h.b_check_model())
    assert "chained" not in out and h.calls[-1] == "check_model"


def t7_dft(tmp):
    import correlations
    import dft_db
    assert [dft_db.reduced(f) for f in ("O2Ce", "Fe4O6", "Ni", "Al2O3")] == ["CeO2", "Fe2O3", "Ni", "Al2O3"]
    old = a21.CACHE_DIR, dft_db._fetch
    a21.CACHE_DIR = tmp / "kc7"
    fetched = []

    def fake(provider, formula, timeout=40):
        fetched.append((provider, formula))
        if provider == "alexandria" and formula == "CeO2":
            return dict(id="agm1", formation_energy_eV_per_atom=-3.93, e_above_hull_eV_per_atom=None,
                        functional="pbe", n_entries=5), "1.1.0"
        if provider == "jarvis" and formula == "NiO":
            return dict(id="JVASP-1", formation_energy_eV_per_atom=-1.1, e_above_hull_eV_per_atom=0.0,
                        functional="OptB88vdW", n_entries=2), "1.1.0"
        return None, "1.1.0"
    dft_db._fetch = fake
    try:
        ws = tmp / "w7"
        ws.mkdir()
        calls = []
        h = types.SimpleNamespace(ws=ws, tok={}, reaction="r", log=lambda r: None,
                                  _critic_call=lambda p, instructions=None: calls.append(p) or ({"formulas": ["CeO2"]}, 5, 5))
        r = dft_db.query(h, "", ["O2Ce", "NiO", "Qq2"])
        res = {x["formula"]: x for x in r["results"]}
        assert res["CeO2"]["provider"] == "alexandria" and res["NiO"]["provider"] == "jarvis" and "missing" in res["Qq"]
        assert not calls and not r["formulas_from_model"]                  # formulas given: no model call
        n = len(fetched)
        r = dft_db.query(h, "the most stable oxide of the support", [])
        assert calls and r["formulas_from_model"] and r["results"][0]["cache"] == "exact" and len(fetched) == n
        assert "json" in json.dumps(calls[0])
        row = dict(res["CeO2"]["sources_row"], parameter="dHf_support")
        assert correlations.source_failures(ws, [row]) == []
        assert correlations.source_failures(ws, [dict(row, value=-3.5)]) != []
    finally:
        a21.CACHE_DIR, dft_db._fetch = old


def t6_wiring():
    assert bm.FEEDBACK_AMENDMENT >= "A21"
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert "a21.PROMPT" in src and "model=model or self.model" in src and "a21.compact(" in src
    assert "a21.SCREEN_MODEL" in (A / "full_mode.py").read_text(encoding="utf-8")
    text = (A / "a21.py").read_text(encoding="utf-8").lower()
    for word in ("ammonia", "methanol", "methanation", "propane", "nh3", "ch3oh"):
        assert word not in text, word
    assert not a21.a21_on(types.SimpleNamespace(amendment="A20")) and a21.a21_on(types.SimpleNamespace(amendment="A21"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="a21-") as t:
        tmp = Path(t)
        t1_weights(tmp)
        print("1 source weights: PASS")
        t2_fingerprint(tmp)
        print("2 semantic fingerprint: PASS")
        t3_cache(tmp)
        print("3 knowledge cache: PASS")
        t4_compact(tmp)
        print("4 compact outputs: PASS")
        t5_chain(tmp)
        print("5 chained deterministic steps: PASS")
        t6_wiring()
        print("6 wiring and generic text: PASS")
        t7_dft(tmp)
        print("7 open DFT databases (query_dft): PASS")
    print("A21 validation: 7/7 PASS")
