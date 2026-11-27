"""Offline checks for amendment A19 (no API or LLM call).

1 run_python runs the interpreter itself: works with a PATH whose only 'bash' is the WSL entry; UTF-8 output kept
2 run_python path guard: 'https://' is not a drive letter; 'C:/', '..' and chdir are still refused
3 feedback stop (a) waits for the review under A19 (unanswered major critique); A18 workspaces stop as before
4 declare_selectivity: short reason refused; declared S = 1 only for records without a printed selectivity/yield,
  marked 'stoichiometry'; no declaration or an A18 workspace: card and records unchanged
5 report template: rendered from the files (records, parameters, reference, ranking, sensitivity, uncertainties,
  warnings, critique); fill_report fields with limits; write_file on report.md refused for A19 only; empty fields are
  finish errors
6 close-out: started only with open review or empty fields; brief names the open items; ends at 3 USD or 12 turns;
  final close reruns the tools when inputs changed and marks unfilled fields
7 wiring and generic text: runner offers A19 tools/prompt, close-out tools in any stage; no reaction or catalyst names
8 close-out report window: the last 4 close-out turns allow only fill_report/read_file/workspace_digest/finish while a
  field is empty, with one notice; filled fields give the close-out menu back
9 run_sensitivity: a bound where the reference plant raises is recorded as infeasible and left out of the swing (A19);
  PARAMS restored; A18 workspaces still raise; report lists the infeasible bounds
10 reviewer check of rejections: one call per batch, reopened issues count as open, third rejection refused
11 correct_record: kind/location/reason/range checks, applied in records.csv (extraction untouched), cap, report
12 report numbers must be in the result files (rounding, %, K/degC, prefixes, cost shares); finish error wiring
13 module integration: traced reference() calls; declared but uncalled unitops/experimental modules fail
14 correlations (reference cases, bands, warnings), chemicals/thermo lookup, sources.csv citation checks, examples
15 every strict tool schema offered to the model obeys the strict rules (closed objects, all properties required)
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A.parent))
sys.path.insert(0, str(A.parents[1] / "extraction"))
import a18_state as s18  # noqa: E402
import a19  # noqa: E402
import a19_tools  # noqa: E402
import build_mode as bm  # noqa: E402
import chain  # noqa: E402
import lean_chem  # noqa: E402
import runner  # noqa: E402

RECORD = {"entry_label": "cat at 400 C", "catalyst_name": "20NiO-Al2O3",
          "components": [{"component": "NiO", "role": "active_oxide", "loading_wt_pct": 20},
                         {"component": "Al2O3", "role": "support", "loading_wt_pct": None}],
          "temperature": {"value": 400, "unit": "°C", "qualifier": "="}, "pressure": {"value": 1, "unit": "atm", "qualifier": "="},
          "feed_composition": "pure A", "key_reactant_fraction": {"value": 1.0, "unit": None, "qualifier": "="},
          "cofeed_ratio": {"value": None, "unit": None, "qualifier": "missing"},
          "space_velocity": {"value": 15000, "unit": "mL h^-1 g_cat^-1", "qualifier": "="}, "space_velocity_basis": "per_mass_catalyst",
          "catalyst_mass": {"value": 200, "unit": "mg", "qualifier": "="}, "total_flow": {"value": None, "unit": None, "qualifier": "missing"},
          "time_on_stream": {"value": None, "unit": None, "qualifier": "missing"},
          "key_conversion": {"value": 60, "unit": "%", "qualifier": "="},
          "product_selectivity": {"value": None, "unit": None, "qualifier": "missing"},
          "product_yield": {"value": None, "unit": None, "qualifier": "missing"},
          "product_rate": {"value": None, "unit": None, "qualifier": "missing"}, "product_rate_basis": "unknown",
          "stability_initial_conversion": {"value": None, "unit": None, "qualifier": "missing"},
          "stability_final_conversion": {"value": None, "unit": None, "qualifier": "missing"},
          "stability_duration": {"value": None, "unit": None, "qualifier": "missing"},
          "data_source_type": "text", "location": "Table 1", "page": 3}


class Stub(bm.BuildMixin):
    def __init__(self, ws, amendment="A19", atomic=False):
        ws.mkdir(parents=True, exist_ok=True)
        self.ws, self.tok = ws, {"agent_in": 0, "agent_out": 0, "extract_in": 0, "extract_out": 0}
        self.stage, self.stage_t0, self.stage_rows, self.stage_tok0 = "feedback", time.time(), [], dict(self.tok)
        self.build_version, self.amendment, self.stage_notes, self.trace = "V3.6-hybrid-workflow", amendment, [], []
        self.atomic, self.flowsheet_ok_time, self.calls, self.usd, self._turn = atomic, "now", [], 0.0, 10
        self.reaction = "C2H6 -> C2H4 + H2"
        self.feedback_entered = True

    def log(self, rec):
        self.trace.append(rec)

    def usd_now(self):
        return self.usd

    def build_finish_errors(self):
        return []

    def t_write_file(self, path, content):
        return "delegated write"

    def t_run_python(self, name, code, timeout_s):
        return "ran"

    def b_run_analysis(self):
        self.calls.append("run_analysis")
        (self.ws / "analysis.json").write_text(json.dumps(dict(
            n_usable=3, papers=2, below_reference=1, cheapest=dict(paper="p1", catalyst="cat1", T_C=400, cost=90.0),
            ranking={"conversion": {"point_level": dict(groups=2, papers=2, changed=1, fraction=0.5, ci95=[0, 1],
                                                        median_regret_changed=0.02)}},
            attribution_share={"activity": 0.7, "metal": 0.3}, cost_change_at_reference={"activity x2": -1.5})), encoding="utf-8")
        return "{}"

    def b_run_sensitivity(self):
        self.calls.append("run_sensitivity")
        (self.ws / "sensitivity.json").write_text(json.dumps(dict(
            input_fingerprint=self._fingerprint(), conclusion_robust={"cheapest_unchanged": 4, "n": 4},
            parameters=[dict(parameter="price.feed", low={"value": 1}, high={"value": 2}, cost_swing_pct=40.0,
                             cheapest_changes=0)])), encoding="utf-8")
        return "{}"

    def b_assess_assumptions(self):
        self.calls.append("assess_assumptions")
        return "{}"

    def b_check_atomic(self):
        self.calls.append("check_atomic")
        return "{}"

    def b_run_three_optima(self):
        self.calls.append("run_three_optima")
        (self.ws / "three_optima.json").write_text(json.dumps({"atomic": 1, "input_fingerprint": "x"}), encoding="utf-8")
        return "{}"


def files(h, answered=False):
    ws = h.ws
    (ws / "model.py").write_text("PARAMS = {'price.feed': 1.0}\n\ndef plant_cost(rec):\n    return {}\n", encoding="utf-8")
    (ws / "sources.csv").write_text("parameter,value,unit,type,source,location,low,high,note\nprice.feed,1,USD/kg,published,"
                                    "https://example.org/a,p.1,0.8,1.2,\n", encoding="utf-8")
    (ws / "records.csv").write_text("paper,idx,usable,S_src\np1,0,True,stoichiometry\np2,0,False,\n", encoding="utf-8")
    (ws / "model_check.json").write_text(json.dumps(dict(
        passed=True, failures={}, warnings=["w-model"], input_fingerprint=h._fingerprint(),
        reference=dict(name="ref plant", cost=100.0, parts={"feed": 80.0, "energy": 20.0}, operating={"T_K": 700.0}))),
        encoding="utf-8")
    (ws / "interface_check.json").write_text(json.dumps(dict(passed=True, warnings=["w-interface"])), encoding="utf-8")
    (ws / "evidence_debt.json").write_text(json.dumps(dict(items=[dict(item="debt-1", status="kept_as_uncertainty",
                                                                       note="kept because no plant data")])), encoding="utf-8")
    issue = dict(id="r1:balance", severity="major", issue="outlet product does not close the balance")
    if answered:
        issue["response"] = dict(action="fixed", note="balance closed")
    (ws / "critique.json").write_text(json.dumps(dict(rounds=[dict(completed=True, issues=[
        issue, dict(id="r1:minor", severity="minor", issue="wording")])])), encoding="utf-8")


def t1_run_python(tmp):
    ws = tmp / "rp"
    (ws / "scripts").mkdir(parents=True)
    me = SimpleNamespace(ws=ws, path=lambda rel: ws / rel, _model_import_check=lambda: "")
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = r"C:\Windows\System32"         # the only 'bash' here is the WSL entry
    try:
        out = runner.Run.t_run_python(me, "probe", "import sys\nprint('ok-\u00e9', sys.version_info[0])", 30)
    finally:
        os.environ["PATH"] = old
    assert "ok-\u00e9 3" in out and "[exit 0]" in out, out
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert '["bash", PY' not in src and "[sys.executable, str(p)]" in src


def t2_guard(tmp):
    h = Stub(tmp / "g")
    h.flowsheet_ok_time = "now"
    assert h.b_run_python("a", "row = 'x,https://www.example.org/a.pdf'\nprint(row)", 10) == "ran"
    for bad in ("open('C:/x')", "open(r'D:\\x')", "open('../x')", "import os; os.chdir('x')"):
        assert h.b_run_python("a", bad, 10).startswith("rejected"), bad


def t3_stop(tmp):
    for amend, expect_stop in (("A19", False), ("A18", True)):
        h = Stub(tmp / f"st{amend}", amend)
        files(h)
        h._a18_unchanged = 3
        h.checks_ok = True
        r = s18.stop_reason(h, lambda tok: 0.0)
        assert bool(r and r.startswith("feedback converged")) == expect_stop, (amend, r)
    h = Stub(tmp / "st2")
    files(h, answered=True)
    h._a18_unchanged = 3
    assert s18.stop_reason(h, lambda tok: 0.0).startswith("feedback converged")


def t4_selectivity(tmp):
    h = Stub(tmp / "sel")
    (h.ws / "extracted").mkdir()
    printed = copy.deepcopy(RECORD)
    printed["product_selectivity"] = {"value": 90, "unit": "%", "qualifier": "="}
    (h.ws / "extracted" / "p1.json").write_text(json.dumps({"records": [RECORD, printed]}), encoding="utf-8")
    cfg = h._card_cfg("C2H6", "H2", "none")
    assert "S_default" not in cfg["stoich"]
    rows, _ = chain.normalise(h.ws, cfg)
    assert not rows[0]["usable"] and rows[1]["usable"] and "S_src" not in rows[0]
    assert h.b_declare_selectivity("only one").startswith("refused")
    out = json.loads(h.b_declare_selectivity("Under the screened conditions the feed can only form the products of the "
                                             "single stoichiometric reaction."))
    assert out["S_default"] == 1.0 and (h.ws / a19.SELECTIVITY_FILE).exists()
    cfg = h._card_cfg("C2H6", "H2", "none")
    rows, _ = chain.normalise(h.ws, cfg)
    assert rows[0]["usable"] and rows[0]["S"] == 1.0 and rows[0]["S_src"] == "stoichiometry"
    assert rows[1]["S"] == 0.9 and rows[1]["S_src"] == "printed"
    old = Stub(tmp / "sel18", "A18")
    (old.ws / a19.SELECTIVITY_FILE).write_text((h.ws / a19.SELECTIVITY_FILE).read_text(), encoding="utf-8")
    assert "S_default" not in old._card_cfg("C2H6", "H2", "none")["stoich"]


def t5_report(tmp):
    h = Stub(tmp / "rep")
    files(h, answered=True)
    h.b_run_analysis()
    h.b_run_sensitivity()
    a19.render(h)
    text = (h.ws / "report.md").read_text(encoding="utf-8")
    for s in ("## Answer", "to be filled with fill_report answer", "| p1 | 1 | 1 | 1 |", "price.feed", "ref plant",
              "| feed | 80.0 | 80.0 |", "cat1", "| conversion | point_level | 2 | 2 | 1 |", "activity 0.7,",
              "| price.feed | 1 | 2 | 40.0 | 0 |", "debt-1", "WARNING: w-model", "WARNING: w-interface",
              "r1:balance", "answer: fixed: balance closed"):
        assert s in text, s
    assert a19.empty_fields(h.ws) == list(a19.FIELDS)
    assert h.b_fill_report("summary", "x").startswith("refused")
    assert h.b_fill_report("answer", "y" * 1501).startswith("refused")
    out = json.loads(h.b_fill_report("answer", "The plant cost is set by the feed price."))
    assert out["still_empty"] == ["papers_excluded", "model_choices", "interpretation"]
    assert "The plant cost is set by the feed price." in (h.ws / "report.md").read_text(encoding="utf-8")
    assert h.b_write_file("report.md", "x").startswith("refused")
    assert Stub(tmp / "rep18", "A18").b_write_file("report.md", "x") == "delegated write"
    src = (A / "build_mode.py").read_text(encoding="utf-8")
    assert 'errors += ["report field empty (fill_report): " + k for k in a19.empty_fields(self.ws)]' in src
    assert "a19.render(self)                   # A19" in src


def t6_closeout(tmp):
    h = Stub(tmp / "co", atomic=True)
    files(h)
    h.usd = 40.0
    log = a19.start_closeout(h, "feedback converged: test")
    assert log["closeout"] and log["open_review"] == ["r1:balance"] and len(log["empty_fields"]) == 4
    assert h.calls == ["run_analysis", "run_sensitivity", "assess_assumptions", "check_atomic", "run_three_optima"]
    assert "r1:balance" in h.closeout_brief and "fill_report" in h.closeout_brief and "3 USD" in h.closeout_brief
    assert "r1:minor" not in h.closeout_brief.split("critique.json (unanswered major issues):")[1]
    assert a19.closeout_over(h) is None
    h.usd = 43.2
    assert a19.closeout_over(h).startswith("close-out spend 3.20 USD")
    h.usd, h._turn = 41.0, 22
    assert a19.closeout_over(h).startswith("close-out reached 12 turns")
    h.calls = []
    (h.ws / "model.py").write_text("PARAMS = {'price.feed': 2.0}\n", encoding="utf-8")   # inputs changed in the close-out
    fin = a19.final_close(h)
    assert h.calls[:2] == ["run_analysis", "run_sensitivity"] and fin["open_review"] == ["r1:balance"]
    text = (h.ws / "report.md").read_text(encoding="utf-8")
    assert "not written: the run ended before this field was filled" in text
    done = Stub(tmp / "co2")
    files(done, answered=True)
    for k in a19.FIELDS:
        done.b_fill_report(k, "text for " + k)
    assert a19.start_closeout(done, "feedback converged: test") == dict(closeout=False, tools=[
        "check_model: ok", "run_analysis: ok", "run_sensitivity: ok", "assess_assumptions: ok"]) and not getattr(done, "closeout", None)
    blocked = Stub(tmp / "co3")
    files(blocked, answered=True)
    for k in a19.FIELDS:
        blocked.b_fill_report(k, "text for " + k)
    blocked.build_finish_errors = lambda: ["open debt: x", "report field empty (fill_report): answer"]
    log = a19.start_closeout(blocked, "feedback converged: test")
    assert log["closeout"] and log["finish_errors"] == ["open debt: x"]           # other finish errors open a close-out
    assert "Other finish errors: ['open debt: x']" in blocked.closeout_brief
    assert a19.final_close(blocked)["finish_errors"] == ["open debt: x"]


def t8_write_window(tmp):
    h = Stub(tmp / "ww")
    files(h, answered=True)
    h.usd, h._turn = 40.0, 10
    a19.start_closeout(h, "feedback converged: test")
    assert "the last 4 turns allow only" in h.closeout_brief
    for turn in range(11, 19):                     # close-out turns 1-8: full close-out menu
        h._turn = turn
        assert a19.closeout_write_only(h) == (None, None), turn
    h._turn = 19                                   # turn 9: report-only window opens, notice once
    tools, notice = a19.closeout_write_only(h)
    assert tools == a19.WRITE_TOOLS and "4 turns left" in notice and "answer" in notice
    h._turn = 20
    assert a19.closeout_write_only(h) == (a19.WRITE_TOOLS, None)
    for k in a19.FIELDS:
        h.b_fill_report(k, "text for " + k)
    assert a19.closeout_write_only(h) == (None, None)  # fields filled: menu back to the close-out tools
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert src.count("a19.closeout_write_only(self)") == 2


def t9_sensitivity_infeasible(tmp):
    class M:
        PARAMS = {"design.T": 500.0, "price.feed": 1.0}

        @staticmethod
        def reference():
            if M.PARAMS["design.T"] < 450:
                raise ValueError("selected conversion exceeds equilibrium")
            return {"cost_usd_per_t": 100 * M.PARAMS["price.feed"], "balances": {"energy_GJ_per_t": 1.0}}

        @staticmethod
        def plant_cost(r):
            return {"cost_usd_per_t": 100 * M.PARAMS["price.feed"] + r["k"]}

    items = [("design.T", 400.0, 600.0, "assumption"), ("price.feed", 0.5, 2.0, "price_table")]
    recs = [dict(k=i, catalyst=f"c{i}") for i in range(5)]
    old = bm._sensitivity_items
    bm._sensitivity_items = lambda h: items
    try:
        for amend, expect_ok in (("A19", True), ("A18", False)):
            h = Stub(tmp / f"sens-{amend}", amendment=amend)
            h._load_model, h._records = (lambda: M), (lambda: recs)
            try:
                out = bm.run_sensitivity(h)
            except ValueError:
                assert not expect_ok
                continue
            assert expect_ok and M.PARAMS == {"design.T": 500.0, "price.feed": 1.0}
            assert out["infeasible_bounds"] == [dict(parameter="design.T", side="low", value=400.0,
                                                     error="ValueError: selected conversion exceeds equilibrium")]
            byp = {p["parameter"]: p for p in out["parameters"]}
            assert byp["design.T"]["cost_swing_pct"] == 0 and byp["price.feed"]["cost_swing_pct"] == 150
            a19.render(h)
            assert "Bounds where the reference plant is infeasible" in (h.ws / "report.md").read_text(encoding="utf-8")
    finally:
        bm._sensitivity_items = old


def t10_rejection_check(tmp):
    h = Stub(tmp / "rc")
    files(h)
    crit = json.loads((h.ws / "critique.json").read_text(encoding="utf-8"))
    crit["rounds"][0]["issues"].append(dict(id="r1:inventory", severity="major", unit_or_item="reactor",
                                            issue="catalyst inventory too large", check_suggested="productivity"))
    (h.ws / "critique.json").write_text(json.dumps(crit), encoding="utf-8")

    class M:
        @staticmethod
        def reference():
            return {"physics": {"x": 1}, "parts": {"feed": 1.0}}
    h._load_model = lambda: M
    seen = []

    def critic(payload, instructions=None):
        seen.append((payload, instructions))
        return {"checks": [{"id": "r1:balance", "verdict": "upheld", "reason": "balance closes in flowsheet"},
                           {"id": "r1:inventory", "verdict": "reopened", "reason": "restates the model floor"}]}, 100, 20
    h._critic_call = critic
    out = json.loads(h.b_respond_critiques([dict(id="r1:balance", action="rejected", note="closes"),
                                            dict(id="r1:inventory", action="rejected", note="matches our floor")]))
    assert len(seen) == 1 and seen[0][1] == a19.CHECK_INSTRUCTIONS and len(seen[0][0]["rejected"]) == 2
    assert "model.py" in seen[0][0] and seen[0][0]["parts"] == {"feed": 1.0}
    verdicts = {c["id"]: c["verdict"] for c in out["reviewer_check"] if "id" in c}
    assert verdicts == {"r1:balance": "upheld", "r1:inventory": "reopened"}
    assert a19.open_review(h.ws) == ["r1:inventory"] and h.tok["critic_in"] == 100
    # second rejection is checked again; after two reopenings a third rejection is refused, 'fixed' is accepted
    json.loads(h.b_respond_critique("r1:inventory", "rejected", "still the floor"))
    assert a19.open_review(h.ws) == ["r1:inventory"]
    assert h.b_respond_critique("r1:inventory", "rejected", "again").startswith("refused: the reviewer reopened")
    h.b_respond_critique("r1:inventory", "fixed", "productivity from records")
    assert a19.open_review(h.ws) == [] and len(seen) == 2
    a19.render(h)
    text = (h.ws / "report.md").read_text(encoding="utf-8")
    assert "reviewer reopened: restates the model floor" in text and "reviewer check: upheld" in text
    # a failed reviewer call leaves the rejection answered and marks it unchecked
    h2 = Stub(tmp / "rc2")
    files(h2)
    h2._load_model = lambda: M
    h2._critic_call = lambda payload, instructions=None: (_ for _ in ()).throw(RuntimeError("quota"))
    r = json.loads(h2.b_respond_critique("r1:balance", "rejected", "closes"))
    assert r["reviewer_check"][0]["verdict"] == "unchecked" and a19.open_review(h2.ws) == []
    # A18 workspaces: no reviewer call
    h3 = Stub(tmp / "rc3", amendment="A18")
    files(h3)
    h3._critic_call = lambda *a, **k: 1 / 0
    assert json.loads(h3.b_respond_critique("r1:balance", "rejected", "closes"))["response"]["action"] == "rejected"


def t11_corrections(tmp):
    h = Stub(tmp / "corr")
    (h.ws / "extracted").mkdir(parents=True)
    rec = copy.deepcopy(RECORD)
    rec["product_selectivity"] = {"value": 90, "unit": "%", "qualifier": "="}
    (h.ws / "extracted" / "p1.json").write_text(json.dumps({"records": [rec]}), encoding="utf-8")
    good = dict(paper="p1", idx=0, field="key_conversion", value=6.0, unit="%", kind="transcription_error",
                location="Table 1 row 1", reason="Text on p.3 and Figure 2 give 6 % conversion; the table prints 60 by a shifted decimal.")
    for bad, msg in ((dict(good, kind="disagrees_with_model"), "kind"), (dict(good, reason="short"), "reason"),
                     (dict(good, value=160.0), "fraction"), (dict(good, idx=4), "idx"), (dict(good, field="catalyst_name"), "field")):
        assert a19_tools.correct_record(h, **bad).startswith("refused"), msg
    assert json.loads(a19_tools.correct_record(h, **good))["accepted"]
    rows, _ = chain.normalise(h.ws, h._card_cfg("C2H6", "C2H4", None))
    assert abs(rows[0]["X"] - 0.06) < 1e-9 and rows[0]["corrected"] == "key_conversion"
    orig = json.loads((h.ws / "extracted" / "p1.json").read_text(encoding="utf-8"))["records"][0]
    assert orig["key_conversion"]["value"] == 60                          # extraction file untouched
    a19.render(h)
    assert "Literature corrections (correct_record)" in (h.ws / "report.md").read_text(encoding="utf-8")
    h18 = Stub(tmp / "corr18", amendment="A18")
    assert "corrections" not in h18._card_cfg("C2H6", "C2H4", None)
    for i in range(4):                                                    # cap: max(5, 20 % of 1 record) = 5
        a19_tools.correct_record(h, **dict(good, field=a19_tools.CORRECTABLE[i + 3], value=5.0))
    assert a19_tools.correct_record(h, **dict(good, field="cofeed_ratio", value=2.0)).startswith("refused: at most 5")


def t12_numbers(tmp):
    h = Stub(tmp / "num")
    files(h, answered=True)
    (h.ws / "analysis.json").write_text(json.dumps(dict(reference=dict(cost=689.41, parts={"feed": 463.78}),
                                                        spearman=0.947, T=889.7)), encoding="utf-8")
    ok = "Cost 689.4 USD/t, feed 67.3 % of it, Spearman 0.95, at 616.5 °C (889.7 K), 10.1000/x.2020.123 and C3H8."
    assert a19_tools.unmatched_numbers(h.ws, ok) == []
    assert a19_tools.unmatched_numbers(h.ws, "Cost 731.6 USD/t and 42.7 % share.") == ["731.6", "42.7"]
    out = json.loads(h.b_fill_report("answer", "The plant cost is 731.6 USD/t."))
    assert out["numbers_not_in_result_files"] == ["731.6"]
    assert a19.unmatched_by_field(h.ws) == {"answer": ["731.6"]}
    assert "731.6" in (h.ws / "report.md").read_text(encoding="utf-8").split("not found in the result files")[1]
    h.b_fill_report("answer", "The plant cost is 689.4 USD/t.")
    assert a19.unmatched_by_field(h.ws) == {}
    src = (A / "build_mode.py").read_text(encoding="utf-8")
    assert "a19.unmatched_by_field(self.ws)" in src and "correlations.source_failures(self.ws" in src


def t13_integration(tmp):
    import types
    ws = (tmp / "integ").resolve()
    (ws / "modules").mkdir(parents=True)
    (ws / "modules" / "eff.py").write_text("def compute(phi):\n    return {'eta': 1 / (1 + phi)}\n", encoding="utf-8")
    sys.path.insert(0, str(ws))
    import importlib
    eff = importlib.import_module("modules.eff")
    import unitops
    m = types.SimpleNamespace()

    def reference():
        e = eff.compute(1.0)["eta"]
        q = unitops.sensible_heat({"H2": 1.0}, 300.0, 400.0)
        return {"physics": {"units": [
            {"name": "reactor", "computed_by": ["experimental:eff", "unitops.sensible_heat", "unitops.split"]},
            {"name": "other", "computed_by": ["experimental:missing", "mkm_solver.solve"]}]}, "e": e, "q": q}
    m.reference = reference
    ref, called = a19_tools.traced_reference(m, ws)
    assert ("modules/eff.py", "compute") in called and any(f.startswith("unitops") and fn == "sensible_heat" for f, fn in called)
    bad = a19_tools.integration_failures(ref, called)
    assert bad == ["other: declares experimental:missing but reference() never calls modules/missing.py",
                   "reactor: declares unitops.split but reference() never calls it; call the function or remove it from computed_by"]
    assert sys.getprofile() is None
    src = (A / "build_mode.py").read_text(encoding="utf-8")
    assert "a19_tools.traced_reference(m, self.ws)" in src and "a19_tools.integration_failures(out, called)" in src


def t14_correlations_and_database(tmp):
    import correlations as corr
    assert all(r["passed"] for r in corr.self_test())
    ws = tmp / "est"
    ws.mkdir()
    e = corr.estimate(ws, "lee_kesler_omega", {"Tb_K": 353.2, "Tc_K": 562.05, "Pc_bar": 48.95})
    assert abs(e["value"] - 0.208) < 0.002 and e["low"] < e["value"] < e["high"]
    w = corr.estimate(ws, "pitzer_virial_Z", {"T_K": 250.0, "P_bar": 60.0, "Tc_K": 304.2, "Pc_bar": 73.83, "omega": 0.224})
    assert w["warnings"]                                                   # outside the virial range
    row = dict(parameter="p", value=e["value"], low=e["low"], high=e["high"], source="correlation:lee_kesler_omega",
               location=e["sources_row"]["location"])
    assert corr.source_failures(ws, [row]) == []
    assert corr.source_failures(ws, [dict(row, high=0.5)]) and corr.source_failures(ws, [dict(row, location="estimates.json#x")])
    try:
        corr.estimate(ws, "no_such", {})
        raise AssertionError("unknown method accepted")
    except ValueError:
        pass
    db = corr.lookup(ws, "benzene", ["Tc_K", "Pc_bar", "omega", "Cp_gas_J_mol_K"], 500.0)
    assert abs(db["values"]["Tc_K"]["value"] - 562.0) < 1 and abs(db["values"]["Pc_bar"]["value"] - 49.0) < 0.5
    assert 130 < db["values"]["Cp_gas_J_mol_K"]["value"] < 145
    r = dict(parameter="tc", **db["values"]["Tc_K"]["sources_row"])
    assert corr.source_failures(ws, [r]) == [] and corr.source_failures(ws, [dict(r, value=600)])
    derived = dict(r, type="design", value=0.9965, location=r["location"] + "; computed from Tc")
    assert corr.source_failures(ws, [derived]) == []                       # design value computed from a lookup
    assert corr.source_failures(ws, [dict(derived, location="estimates.json#nope")])
    import re as _re
    assert _re.search(r"https?://", r["source"])                           # passes the published-source URL rule
    text = json.dumps(corr.catalogue()).lower() + json.dumps(a19_tools.EXAMPLES).lower()
    for word in ("ammonia", "nh3", "methan", "propane", "propylene", "ruthenium", "nickel", "platinum", "methanol"):
        assert word not in text, word
    assert set(a19_tools.EXAMPLES) == {"module", "estimate", "property", "correction", "critique_answer",
                                       "report_field", "selectivity"}
    assert a19_tools.show_example("nothing").startswith("topics:")


def strict_problems(schema, path="parameters"):
    """OpenAI strict function schema rules: every object closes additionalProperties and requires all its properties."""
    out = []
    types = schema.get("type")
    types = types if isinstance(types, list) else [types]
    if "object" in types:
        props = schema.get("properties")
        if props is None or schema.get("additionalProperties") is not False:
            out.append(path + ": object needs properties and additionalProperties false")
        elif sorted(schema.get("required", [])) != sorted(props):
            out.append(path + ": required must list every property")
        for k, v in (props or {}).items():
            out += strict_problems(v, path + "." + k)
    if "array" in types:
        out += strict_problems(schema.get("items") or {}, path + "[]")
    return out


def t15_strict_tool_schemas():
    import a17_tools
    pools = [a19.A19_TOOLS]
    for mod in (runner, bm, a17_tools, lean_chem):
        for v in vars(mod).values():
            if isinstance(v, list) and v and all(isinstance(t, dict) and t.get("type") == "function" for t in v):
                pools.append(v)
    seen, bad = set(), []
    for pool in pools:
        for t in pool:
            if t.get("strict"):
                seen.add(t["name"])
                bad += [t["name"] + ": " + x for x in strict_problems(t["parameters"])]
    assert {"estimate_constant", "lookup_property", "correct_record", "fill_report"} <= seen
    assert not bad, bad


def t7_wiring():
    src = (A / "runner.py").read_text(encoding="utf-8")
    for s in ("tools = tools + a19.A19_TOOLS", "instructions += a19.PROMPT", "a19.CLOSEOUT_TOOLS",
              'self.closeout_brief}]', "a19.start_closeout(self, reason)", "a19.closeout_over(self)", "a19.final_close(self)"):
        assert s in src, s
    assert all({"fill_report", "declare_selectivity"} <= lean_chem.stage_allowed(s, hybrid=True) for s in bm.STAGES)
    assert bm.FEEDBACK_AMENDMENT >= "A19" and bm.a19_on(Stub(Path(tempfile.mkdtemp()) / "w"))
    text = (a19.PROMPT + json.dumps(a19.A19_TOOLS) + json.dumps(a19.FIELDS)).lower()
    for word in ("ammonia", "nh3", "methan", "propane", "propylene", "co2", "ruthenium", " ru ", "nickel", " ni ",
                 "platinum", "methanol", "haber", "oleflex"):
        assert word not in text, word


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="a19-") as d:
        tmp = Path(d)
        for i, t in enumerate((t1_run_python, t2_guard, t3_stop, t4_selectivity, t5_report, t6_closeout), 1):
            t(tmp)
            print(f"{i} {t.__name__}: ok")
        t7_wiring()
        print("7 t7_wiring: ok")
        for i, t in enumerate((t8_write_window, t9_sensitivity_infeasible, t10_rejection_check, t11_corrections,
                               t12_numbers, t13_integration, t14_correlations_and_database), 8):
            t(tmp)
            print(f"{i} {t.__name__}: ok")
        t15_strict_tool_schemas()
        print("15 t15_strict_tool_schemas: ok")
    print("A19 validation: 15/15 PASS")
