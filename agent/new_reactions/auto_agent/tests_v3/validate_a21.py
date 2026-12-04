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
    assert a21.weight(cites=10, year=2022, citedness=None, now_year=2026, kind="no_journal")["venue_score"] \
        == a21.NO_JOURNAL_SCORE < 0.5
    old = a21.LIB
    a21.LIB = tmp / "lib"
    a21.LIB.mkdir()
    # journal statistics are resolved from the DOI (cached "doi:" and "id:" entries), never from the hit's venue name:
    # "Some Repository" is where the open copy of 10.1/AAA lies, its journal is S1
    (a21.LIB / a21.VENUE_FILE).write_text(json.dumps({
        "doi:10.1/aaa": {"kind": "journal", "source": "S1", "journal": "Journal A"},
        "doi:10.1/bbb": {"kind": "journal", "source": "S2", "journal": "Journal B"},
        "doi:10.1/ddd": {"kind": "no_journal"},
        "id:S1": {"journal": "Journal A", "citedness": 12.0}, "id:S2": {"journal": "Journal B", "citedness": 0.8},
        "some repository": {"citedness": 0.1}}), encoding="utf-8")
    try:
        ws = tmp / "w1"
        ws.mkdir()
        rows = [dict(doi="10.1/AAA", venue="Some Repository", cites="200", year="2021"),
                dict(doi="10.1/bbb", venue="Journal B", cites="4", year="2023"),
                dict(doi="10.1/ccc", venue="Unknown venue", cites="10", year="2019"),
                dict(doi="10.1/ddd", venue="A preprint server", cites="10", year="2019")]
        w = a21.paper_weights(ws, rows, fetch=False)
        assert set(w) == {"10.1/aaa", "10.1/bbb", "10.1/ccc", "10.1/ddd"} and w["10.1/aaa"]["weight"] > w["10.1/bbb"]["weight"]
        assert w["10.1/aaa"]["venue"] == "Journal A" and w["10.1/aaa"]["venue_citedness"] == 12.0
        assert w["10.1/ccc"]["venue_kind"] == "pending" and w["10.1/ccc"]["venue_score"] == 0.5
        assert w["10.1/ddd"]["venue_score"] == a21.NO_JOURNAL_SCORE
        bp = a21.weight_by_paper(ws)
        assert bp["10_1_AAA"] == w["10.1/aaa"]["weight"]
        # a pending entry is resolved on a later call once its journal is known
        cur = json.loads((a21.LIB / a21.VENUE_FILE).read_text(encoding="utf-8"))
        cur["doi:10.1/ccc"] = {"kind": "journal", "source": "S1", "journal": "Journal A"}
        (a21.LIB / a21.VENUE_FILE).write_text(json.dumps(cur), encoding="utf-8")
        w = a21.paper_weights(ws, rows, fetch=False)
        assert w["10.1/ccc"]["venue_kind"] == "journal" and w["10.1/ccc"]["venue_citedness"] == 12.0
    finally:
        a21.LIB = old
    # each paper counts once (its best record) in the weighted median: p2's three records do not outvote p1
    rows = [dict(catkey="x", catalyst="X", paper="p1", cost=100.0), dict(catkey="x", catalyst="X", paper="p2", cost=300.0),
            dict(catkey="x", catalyst="X", paper="p2", cost=320.0), dict(catkey="x", catalyst="X", paper="p2", cost=330.0),
            dict(catkey="y", catalyst="Y", paper="p3", cost=200.0)]
    out = a21.weighted_catalysts(rows, {"p1": 0.6, "p2": 0.4, "p3": 0.5})
    x = next(o for o in out if o["catalyst"] == "X")
    assert x["weighted_median_cost"] == 100.0 and x["papers"] == 2 and x["records"] == 4 and x["min_cost"] == 100.0, x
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
    import correlations
    calls = []
    gap = {"on": False}

    def compute(species, props, T):          # the real database lookup (local), optionally without a value at T
        calls.append((tuple(props), T))
        if gap["on"]:
            return {"species": species, "values": {}, "missing": list(props)}
        return correlations.lookup(ws_a, species, props, T)
    ws_a, ws_b = tmp / "w3a", tmp / "w3b"
    ws_a.mkdir()
    ws_b.mkdir()
    try:
        a21._db_version = lambda: "db v1"
        r = a21.cached_lookup(ws_a, "CO2", ["Tc_K", "Cp_gas_J_mol_K"], 600.0, compute)
        assert r["cache"] == {"Tc_K": "computed", "Cp_gas_J_mol_K": "computed"}, r["cache"]
        tc = r["values"]["Tc_K"]
        # exact hit in another run: same format (value, id, sources_row), logged in that run, row passes the source check
        r = a21.cached_lookup(ws_b, "carbon dioxide", ["Tc_K", "Cp_gas_J_mol_K"], 600.0, compute)
        assert r["cache"] == {"Tc_K": "exact", "Cp_gas_J_mol_K": "exact"} and len(calls) == 1
        assert r["values"]["Tc_K"]["value"] == tc["value"] and r["values"]["Tc_K"]["id"]
        assert correlations.source_failures(ws_b, [dict(r["values"]["Tc_K"]["sources_row"], parameter="Tc")]) == []
        a21.cached_lookup(ws_a, "CO2", ["Cp_gas_J_mol_K"], 620.0, compute)
        # inside a bracket the database is still read (it is local): no interpolation while it has a value
        n = len(calls)
        r = a21.cached_lookup(ws_a, "CO2", ["Cp_gas_J_mol_K"], 610.0, compute)
        assert r["cache"]["Cp_gas_J_mol_K"] == "computed" and len(calls) == n + 1
        # interpolation only where the database gives no value; marked, logged, citable
        gap["on"] = True
        r = a21.cached_lookup(ws_b, "CO2", ["Cp_gas_J_mol_K"], 605.0, compute)
        assert r["cache"]["Cp_gas_J_mol_K"].startswith("interpolated between 600.0 K and 610.0 K"), r["cache"]
        assert not r["missing"] and correlations.source_failures(
            ws_b, [dict(r["values"]["Cp_gas_J_mol_K"]["sources_row"], parameter="cp")]) == []
        log = json.loads((ws_b / correlations.ESTIMATES_FILE).read_text(encoding="utf-8"))
        assert "interpolated" in log[r["values"]["Cp_gas_J_mol_K"]["id"]]["applicability"]
        # outside the stored range: no value, never extrapolated
        r = a21.cached_lookup(ws_b, "CO2", ["Cp_gas_J_mol_K"], 700.0, compute)
        assert r["missing"] == ["Cp_gas_J_mol_K"] and "Cp_gas_J_mol_K" not in r["values"]
        gap["on"] = False
        a21._db_version = lambda: "db v2"
        r = a21.cached_lookup(ws_a, "CO2", ["Tc_K"], None, compute)
        assert r["cache"]["Tc_K"].startswith("stale") and r["database_version"] == "db v2"
        # correlation estimates: a hit is logged in the new run under the same id, so its sources_row is accepted
        e1 = a21.cached_estimate(ws_a, "trouton_dHvap", {"Tb_K": 351.4}, correlations.estimate, "v1")
        e2 = a21.cached_estimate(ws_b, "trouton_dHvap", {"Tb_K": 351.4}, correlations.estimate, "v1")
        assert e2["cache"] == "exact" and e2["id"] == e1["id"]
        assert correlations.source_failures(ws_b, [dict(e2["sources_row"], parameter="hv")]) == []
        est = []
        f = lambda ws, m, i: est.append(1) or {"id": "e1", "value": 2.0, "method": m}   # noqa: E731
        assert a21.cached_estimate(ws_a, "m1", {"a": 1}, f, "v1")["value"] == 2.0
        assert a21.cached_estimate(ws_b, "m1", {"a": 1}, f, "v1")["cache"] == "exact" and len(est) == 1
        assert "e1" in json.loads((ws_b / correlations.ESTIMATES_FILE).read_text(encoding="utf-8"))
        a21.cached_estimate(ws_a, "m1", {"a": 1}, f, "v2")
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
    # a failed gate nested inside an output without a tool summary is returned in full
    nested = json.dumps(dict(result=dict(gates=[dict(name="g1", passed=True), dict(name="g2", passed=False)]),
                             filler=["z" * 200] * 30))
    assert a21.compact(h, "run_three_optima", nested, 14) == nested
    # sensitivity bounds the model rejects are results, kept in the summary, not a reason to stay verbose
    sens2 = dict(sens, infeasible_bounds=[dict(parameter="p1", bound="low", error="ValueError: below ambient")])
    out = json.loads(a21.compact(h, "run_sensitivity", json.dumps(sens2), 15))
    assert out["status"] == "ok" and out["result"]["infeasible_bounds"][0]["parameter"] == "p1"
    # a few very long lines: each kept once, shortened
    long3 = "\n".join(f"row {i} " + "v" * 2000 for i in range(3))
    c = a21.compact(h, "run_python", long3, 16)
    assert [x[:5] for x in c.splitlines()] == ["row 0", "row 1", "row 2"] and len(c) < 1500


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
    # a new logged estimate (the source check reads estimates.json) or another record card is a real change
    (h.ws / "estimates.json").write_text('{"e1": {"value": 1}}', encoding="utf-8")
    assert "unchanged" not in json.loads(h.b_check_model())
    assert json.loads(h.b_check_model())["unchanged"]
    h.card = ("k", "p", None)
    assert "unchanged" not in json.loads(h.b_check_model())
    # a failing chained step stops the chain, is returned in full and named in next_action
    h.b_run_sensitivity = lambda: json.dumps(dict(error="ValueError: model failed at a bound"))
    (h.ws / "model.py").write_text("PARAMS = {'k': 4}\n", encoding="utf-8")
    n = len(h.calls)
    out = json.loads(h.b_check_model())
    steps = out["chained"]["steps"]
    assert steps[0] == "run_analysis: ok" and steps[1].startswith("run_sensitivity: FAILED") and len(steps) == 2, steps
    assert "run_sensitivity" in out["chained"]["next_action"] and "assess_assumptions" not in h.calls[n:]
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


class ToolTimeout(Exception):
    pass


TOOL_TIMEOUT_S = 900


def run_with_deadline(fn, seconds):          # found by _chain through the class's module, as runner's is in a run
    DEADLINES.append((getattr(fn, "__name__", "?"), seconds))
    if getattr(fn, "__name__", "") == "slow_sensitivity":
        raise ToolTimeout()
    return fn()


DEADLINES = []


def t8_turns(tmp):
    # literature stages follow the tool; leaving them (or coming back) stays an explicit set_stage
    h = types.SimpleNamespace(stage="search", moves=[])
    h.b_set_stage = lambda s, note: (h.moves.append(s), setattr(h, "stage", s))
    assert a21.auto_stage(h, "screen_papers") == "screening" and h.stage == "screening"
    assert a21.auto_stage(h, "screen_papers") is None
    assert a21.auto_stage(h, "download_papers") == "download_ocr" and a21.auto_stage(h, "extract_papers") == "extraction"
    assert a21.auto_stage(h, "search_papers") == "search"
    h.stage = "parameters"
    assert a21.auto_stage(h, "check_records") is None and a21.auto_stage(h, "search_papers") is None
    assert a21.auto_stage(h, "write_file") is None and h.moves == ["screening", "download_ocr", "extraction", "search"]
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert "a21.auto_stage(self, c.name)" in src
    # extract_papers finishes OCR first (no ocr_papers turn); nothing to parse: no OCR call
    s = Stub(tmp / "w8")
    (s.ws / "pdf").mkdir()
    (s.ws / "ocr").mkdir()
    (s.ws / "pdf" / "p1.pdf").write_bytes(b"%PDF")
    order = []
    def fake_ocr():
        order.append("ocr")
        (s.ws / "ocr" / "p1.md").write_text("x", encoding="utf-8")
        return json.dumps(dict(returncode=0, parsed_now=[{"f": "p1"}], from_library=[], md_files=["p1.md"]))
    s.b_ocr_papers = fake_ocr
    import lean_chem
    real_extract = lean_chem.extract_papers
    lean_chem.extract_papers = lambda h, *a, **k: (order.append("extract" if k.get("trim") else "untrimmed")
                                                   or json.dumps([dict(paper="p1", n_records=3)]))
    try:
        out = json.loads(s.b_extract_papers("r", "a", "b", "none", "s"))
        assert order == ["ocr", "extract"] and out["ocr_first"]["parsed_now"] == 1 and out["extracted"][0]["n"] == 3
        out = json.loads(s.b_extract_papers("r", "a", "b", "none", "s"))
        assert order[2:] == ["extract"] and "ocr_first" not in out
    finally:
        lean_chem.extract_papers = real_extract
    s20 = Stub(tmp / "w8b", "A20")
    s20.f_extract_papers = lambda *a: "{}"
    s20.b_ocr_papers = lambda: order.append("ocr20") or "{}"
    (s20.ws / "pdf").mkdir()
    (s20.ws / "pdf" / "p1.pdf").write_bytes(b"%PDF")
    s20.b_extract_papers("r", "a", "b", "none", "s")
    assert "ocr20" not in order
    # every chained step and check_model itself keep their own deadline; a timed-out step is named
    h = Stub(tmp / "w8c")
    _files(h.ws)
    h.stage = "feedback"

    def slow_sensitivity():
        return "{}"
    h.b_run_sensitivity = slow_sensitivity
    DEADLINES.clear()
    out = json.loads(h.b_check_model())
    assert [d[1] for d in DEADLINES] == [900, 900, 900] and DEADLINES[0][0] == "_check_model", DEADLINES
    assert out["chained"]["steps"][1].startswith("run_sensitivity: FAILED: timeout: run_sensitivity exceeded 900 s")
    assert "check_model\" else 1" not in src and "chain_x = 6 if (c.name == \"check_model\"" in src


def t9_review_fixes(tmp):
    import os
    import time as _t
    import urllib.error
    # check_model: a record correction, a helper module or the chain becoming due are real changes
    h = Stub(tmp / "w9")
    _files(h.ws)
    json.loads(h.b_check_model())
    assert json.loads(h.b_check_model())["unchanged"]
    (h.ws / "corrections.json").write_text('{"p1#3": {"field": "X", "value": 0.5}}', encoding="utf-8")
    assert "unchanged" not in json.loads(h.b_check_model()) and json.loads(h.b_check_model())["unchanged"]
    (h.ws / "helpers.py").write_text("K = 1\n", encoding="utf-8")
    assert "unchanged" not in json.loads(h.b_check_model()) and json.loads(h.b_check_model())["unchanged"]
    h.stage = "feedback"                                          # same inputs, chain now due: it runs
    out = json.loads(h.b_check_model())
    assert "chained" in out and list(out)[0] == "chained", list(out)
    # a long failure keeps the reply valid JSON inside the output limit, chain results first
    h.b_run_sensitivity = lambda: json.dumps(dict(error="E" * 9000))
    (h.ws / "model.py").write_text("PARAMS = {'k': 9}\n", encoding="utf-8")
    txt = h.b_check_model()
    assert len(txt) <= 7000 and json.loads(txt)["chained"]["next_action"].startswith("fix the failure of run_sensitivity")
    # OCR inside extract_papers: a failing OCR pass does not stop the extraction, a PDF that failed is not retried
    s = Stub(tmp / "w9b")
    (s.ws / "pdf").mkdir()
    (s.ws / "ocr").mkdir()
    (s.ws / "pdf" / "bad.pdf").write_bytes(b"%PDF")
    n_ocr = []

    def broken_ocr():
        n_ocr.append(1)
        raise TimeoutError("docling")
    s.b_ocr_papers = broken_ocr
    import lean_chem
    real_extract = lean_chem.extract_papers
    lean_chem.extract_papers = lambda h, *a, **k: json.dumps([])
    try:
        out = json.loads(s.b_extract_papers("r", "a", "b", "none", "s"))
        assert "TimeoutError" in out["ocr_first"]["error"] and out["ocr_first"]["not_parsed"] == ["bad.pdf"]
        s.b_extract_papers("r", "a", "b", "none", "s")
        assert len(n_ocr) == 1
    finally:
        lean_chem.extract_papers = real_extract
    # after the feedback stage, literature tools do not switch the stage (each switch would reset the context)
    hh = types.SimpleNamespace(stage="search", feedback_entered=True, b_set_stage=lambda *a: 1 / 0)
    assert a21.auto_stage(hh, "screen_papers") is None
    # two calls of one tool in one turn keep two full outputs
    hc = types.SimpleNamespace(ws=tmp / "w9c")
    hc.ws.mkdir()
    a = json.loads(a21.compact(hc, "run_three_optima", json.dumps(dict(v=["a" * 300] * 20)), 5))
    b = json.loads(a21.compact(hc, "run_three_optima", json.dumps(dict(v=["b" * 300] * 20)), 5))
    assert a["full_output"] != b["full_output"] and "a" * 300 in (hc.ws / a["full_output"]).read_text(encoding="utf-8")
    # journal statistics: one failing batch leaves the others resolved; DOIs with ',' or '|' looked up one by one; a
    # DOI listed twice keeps its journal copy
    old_lib, old_get = a21.LIB, a21._oa_get
    a21.LIB = tmp / "lib9"
    a21.LIB.mkdir()
    calls = []
    dois = [f"10.1/x{i}" for i in range(45)] + ["10.1/a,b"]

    def fake_get(path, timeout=30):
        calls.append(path)
        if path.startswith("/works?filter=doi:"):
            if "x0|" in path or path.endswith("x0&select"):
                raise urllib.error.URLError("down")
            ds = [d for d in dois if a21.urllib.parse.quote(d, safe="/") in path]
            res = [dict(doi="https://doi.org/" + d, primary_location=dict(source=dict(type="repository", id="R1"))) for d in ds]
            res += [dict(doi="https://doi.org/" + d, primary_location=dict(source=dict(type="journal", id="S9",
                                                                                     display_name="J"))) for d in ds]
            return dict(results=res)
        if path.startswith("/works/doi:"):
            return dict(doi="https://doi.org/10.1/a,b", primary_location=dict(source=dict(type="journal", id="S9")))
        if path.startswith("/sources?filter=openalex:"):
            return dict(results=[dict(id="https://openalex.org/S9", display_name="J", summary_stats={"2yr_mean_citedness": 9.0})])
        raise AssertionError(path)
    a21._oa_get = fake_get
    try:
        st = a21.journal_stats(dois)
        assert st["10.1/x0"]["kind"] == "pending" and st["10.1/x44"]["kind"] == "journal"   # batch 1 down, batch 2 ok
        assert st["10.1/x44"]["citedness"] == 9.0 and st["10.1/a,b"]["kind"] == "journal"
        assert any(c.startswith("/works/doi:10.1%2Fa%2Cb") for c in calls)
        assert not any("a,b" in c or "a%2Cb" in c for c in calls if c.startswith("/works?filter"))
    finally:
        a21.LIB, a21._oa_get = old_lib, old_get
    # cross-process lock: a stale lock (a run that died) is taken over; writes go through
    target = tmp / "kc9" / "cache.json"
    target.parent.mkdir()
    lock = Path(str(target) + ".lock")
    lock.write_text("1")
    os.utime(lock, (_t.time() - 120, _t.time() - 120))
    assert a21._update_json(target, {"k": 1}) and json.loads(target.read_text(encoding="utf-8")) == {"k": 1}
    assert not lock.exists()
    # lookup_price: 'CO' is not cobalt
    import a17_tools
    pj = tmp / "prices9.json"
    pj.write_text(json.dumps({"prices": {"metal_Co": dict(value=56.0, unit="USD/kg"), "carbon_dioxide": dict(value=1.0, unit="USD/t")}}),
                  encoding="utf-8")
    assert "metal_Co" not in a17_tools.lookup_price("CO", pj).split(";")[0] and '"item": "metal_Co"' in a17_tools.lookup_price("Co", pj)
    # query_dft: all pages compared, entries without a hull value rank last, dropped formulas named
    import dft_db
    import requests
    pages = {"p1": dict(data=[dict(id="a", attributes={"_alexandria_formation_energy_per_atom": -9.0,
                                                          "_alexandria_e_above_hull": None})],
                        links=dict(next="p2"), meta=dict(api_version="1")),
             "p2": dict(data=[dict(id="b", attributes={"_alexandria_formation_energy_per_atom": -3.0,
                                                          "_alexandria_e_above_hull": 0.0})], links=dict(next=None))}
    old_req = requests.get
    requests.get = lambda url, params=None, timeout=None: types.SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: pages["p1" if params else url])
    try:
        rec, _ = dft_db._fetch("alexandria", "CeO2")
        assert rec["id"] == "b" and rec["n_entries"] == 2 and rec["complete"]
    finally:
        requests.get = old_req


PAPER = """=== PAGE 1 ===
A catalyst paper
Abstract: Ni catalysts were tested.
1. Introduction
Earlier work reached 55% conversion [3].
2. Experimental
Tests at 350 °C, 1 bar, GHSV 20000 h-1.
[TABLE 1]
| Catalyst | X (%) |
| Ni/Al2O3 | 72.4 |

Acknowledgements
We thank the funding agency 4711.
References
[1] A. Author, J. Catal. 2019, 371, 108.
[2] B. Author, Appl. Catal. B 2020, 270, 118846.
=== PAGE 9 ===
[TABLE 2]
| Catalyst | S (%) |
| Ni/CeO2 | 98.7 |

Fig. 5 Stability of Ni/CeO2 at 400 °C for 100 h.
Supporting Information
Table S1 lists 66.6% conversion.
"""


def t10_extraction(tmp):
    import md_trim
    import lean_chem
    import full_mode
    t, dropped = md_trim.trim(PAPER)
    for kept in ("Earlier work reached 55%", "350 °C", "72.4", "=== PAGE 9 ===", "98.7", "Fig. 5 Stability", "66.6%"):
        assert kept in t, kept
    for gone in ("funding agency 4711", "J. Catal. 2019", "118846"):
        assert gone not in t, gone
    assert dropped > 0
    # cross-run extraction cache: the second build with the same paper extracts nothing; the text sent is trimmed
    sent, calls = [], []
    real = full_mode.chain.extract

    def fake_extract(ws, factory, model, reaction, key, product, cofeed, scope, stems=None, workers=6, usage_csv=None,
                     effort="medium", text_fn=None):
        rows = []
        for st in stems:
            calls.append(st)
            sent.append(text_fn(((Path(ws) / "ocr" / f"{st}.md").read_text(encoding="utf-8"))) if text_fn else None)
            (Path(ws) / "extracted" / f"{st}.json").write_text(json.dumps(dict(records=[{"x": 1}], notes="")), encoding="utf-8")
            rows.append(dict(paper=st, prompt_tokens=100, completion_tokens=10, n_records=1))
        return rows
    full_mode.chain.extract = fake_extract

    def ws_with_paper(name):
        s = Stub(tmp / name)
        for sub in ("pdf", "ocr", "extracted"):
            (s.ws / sub).mkdir(exist_ok=True)
        (s.ws / "pdf" / "10_1_x.pdf").write_bytes(b"%PDF same bytes")
        (s.ws / "ocr" / "10_1_x.md").write_text(PAPER, encoding="utf-8")
        (s.ws / "ocr" / "10_1_x_figs.json").write_text("[]", encoding="utf-8")
        s.extract_model, s.extract_workers, s.extraction_cache_root = "m", 2, tmp / "xcache"
        s.tok = dict(extract_in=0, extract_out=0, extract_calls=0)
        return s
    try:
        a = ws_with_paper("w10a")
        out = json.loads(a.b_extract_papers("CO2 methanation", "CO2", "CH4", "H2", "scope A"))
        assert out["cache_hits"] == 0 and calls == ["10_1_x"] and "118846" not in sent[0] and "72.4" in sent[0]
        b = ws_with_paper("w10b")
        out = json.loads(b.b_extract_papers("Sabatier reaction (other wording)", "CO2", "CH4", "H2", "scope B"))
        assert out["cache_hits"] == 1 and calls == ["10_1_x"] and out["extracted"][0]["cache_hit"]
        assert (b.ws / "extracted" / "10_1_x.json").exists() and b.tok["extract_in"] == 0
        c = ws_with_paper("w10c")                      # another product: no hit
        json.loads(c.b_extract_papers("r", "CO2", "CO", "H2", "s"))
        assert calls == ["10_1_x", "10_1_x"]
        # a legacy entry keyed on the full text is still used
        d = ws_with_paper("w10d")
        stable = [full_mode.chain.EXTRACT_PROMPT, "CO2", "C2H6", "H2"]
        legacy = json.dumps([stable, full_mode.chain.SCHEMA, PAPER, [], "medium"], sort_keys=True)
        cache = lean_chem.ExtractionCache(tmp / "xcache")
        cache.put(cache.path(d.ws / "pdf" / "10_1_x.pdf", legacy, "m"), dict(records=[{"legacy": 1}], notes=""))
        out = json.loads(d.b_extract_papers("r", "CO2", "C2H6", "H2", "s"))
        assert out["cache_hits"] == 1 and calls == ["10_1_x", "10_1_x"]
    finally:
        full_mode.chain.extract = real


def t11_engineering_db(tmp):
    import correlations
    import engineering_db as edb
    version, entries = edb.load()
    assert version.startswith("ed-") and len(entries) >= 30 and all(e["status"] == "verified" for e in entries)
    assert all(e["category"] in edb.CATEGORIES for e in entries)
    # deterministic lookup, citable rows, nothing reaction-specific returned
    ws = tmp / "w11"
    ws.mkdir()
    logs = []
    h = types.SimpleNamespace(ws=ws, log=logs.append, holdout=None)
    r = edb.query(h, "compressor purchased cost correlation", [])
    names = [x["parameter"] for x in r["results"]]
    assert "capital.turton_centrifugal_compressor_K1" in names, names
    r = edb.query(h, "", ["capital.cepci_2019"])
    x = r["results"][0]
    assert x["parameter"] == "capital.cepci_2019" and x["value"] == 607.5
    assert correlations.source_failures(ws, [dict(x["sources_row"], parameter="cepci")]) == []
    assert correlations.source_failures(ws, [dict(x["sources_row"], parameter="cepci", value=600.0)]) != []
    r = edb.query(h, "annual operating hours of a continuous plant", [])
    assert r["results"] and r["results"][0]["value"] == 8000.0
    assert not edb.query(h, "catalyst turnover frequency kinetics", [])["results"]
    shown = json.dumps(edb.query(h, "cost index scaling exponent lang factor", []))
    assert "verification" not in shown and "evidence" not in shown and "origin" not in shown
    # entries naming a held-out source are withheld for the run
    import runner  # noqa: F401   (holdout_hit is taken from the run class's module, as for runner.Run)
    h2 = type("RunLike", (), {"__module__": "runner"})()
    h2.ws, h2.log, h2.holdout = ws, logs.append, {"url_fragments": ["chemengonline.com"]}
    r = edb.query(h2, "", ["capital.cepci_2019"])
    assert not r["results"] and logs[-1]["query_knowledge"]["withheld"] >= 1
    # harvest: generic published rows only; candidates are never returned to the agent
    old = edb.CANDIDATES
    edb.CANDIDATES = tmp / "edb" / "candidates.json"
    try:
        (ws / "sources.csv").write_text(
            "parameter,value,unit,type,source,location,low,high,note\n"
            "compressor.isentropic_efficiency,0.78,1,published,https://example.org/a.pdf,p3,,,\n"
            "kinetics.Ea,80,kJ/mol,published,https://example.org/b.pdf,p2,,,\n"
            "basis.capacity_t_per_y,1000,t/y,published,https://example.org/c.pdf,p1,,,\n"
            "equipment.pump_eta,0.7,1,assumption,,,,,\n", encoding="utf-8")
        assert edb.harvest(ws, "ch4_x", "r") == 1
        c = json.loads(edb.CANDIDATES.read_text(encoding="utf-8"))
        assert [v["parameter"] for v in c.values()] == ["compressor.isentropic_efficiency"]
        assert not any(x["value"] == 0.78 for x in edb.query(h, "compressor isentropic efficiency", [])["results"])
    finally:
        edb.CANDIDATES = old
    # wiring: tool and prompt for A21 builds, allowed in every stage, source check knows the prefix
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert "engineering_db.TOOL" in src and '"query_knowledge"}' in src
    assert edb.db_sha256() and "database:engineering/" in (A / "correlations.py").read_text(encoding="utf-8")


def t6_wiring():
    assert bm.FEEDBACK_AMENDMENT >= "A21"
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert "a21.PROMPT" in src and "model=model or self.model" in src and "a21.compact(" in src
    assert "a21.SCREEN_MODEL" in (A / "full_mode.py").read_text(encoding="utf-8")
    text = (A / "a21.py").read_text(encoding="utf-8").lower()
    for word in ("ammonia", "methanol", "methanation", "propane", "nh3", "ch3oh"):
        assert word not in text, word
    v36 = "V3.6-hybrid-workflow"
    assert not a21.a21_on(types.SimpleNamespace(amendment="A20", build_version=v36))
    assert a21.a21_on(types.SimpleNamespace(amendment="A21", build_version=v36))
    # one switch: an older build version stamped A21 gets none of A21 (not compact outputs without the cache, etc.)
    assert not a21.a21_on(types.SimpleNamespace(amendment="A21", build_version="V2-flowsheet-physics"))
    assert "getattr(self, \"amendment\", \"\") >= \"A21\"" not in src and "a21.a21_on(self)" in src
    # A20 and earlier: search venue and stage tools as before
    assert "primary_venue=a21.a21_on(self)" in src        # A31 refactor: the venue filter takes the switch itself
    import lean_chem
    assert "list_modules" not in lean_chem.stage_allowed("search", hybrid=True)
    import runner as rn
    assert "paper_weights.json" in rn.SEALED_OUTPUTS and "estimates.json" in rn.SEALED_OUTPUTS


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
        t8_turns(tmp)
        print("8 fewer turns: literature stages from the tool, OCR inside extract_papers, per-step deadlines: PASS")
        t9_review_fixes(tmp)
        print("9 independent-review fixes: PASS")
        t10_extraction(tmp)
        print("10 extraction: trimmed parse, cross-run cache: PASS")
        t11_engineering_db(tmp)
        print("11 engineering database (query_knowledge, harvest, holdout): PASS")
    print("A21 validation: 11/11 PASS")
