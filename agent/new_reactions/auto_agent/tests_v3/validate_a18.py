"""Offline checks for amendment A18 (no API or LLM call).

1 run_state.json: all ten fields; changed definitions reported; a docstring/comment-only edit is not a substantive change
2 updates: after check_model, replace_function and any change of model.py; not after a read that changes nothing
3 context reset: entering feedback and every later stage change resets to run_state.json + model.py summary + check result;
  earlier stages keep the V3.3 milestone rule; A17 workspaces replay unchanged
4 feedback stop: (a) 3 iterations without a substantive change, (b) only report wording left, (c) feedback spend > 15 USD;
  never before the checks pass (model_check on current inputs, atomic_check for atomic runs) or before feedback
5 close: run_analysis, run_sensitivity (and run_three_optima) run by the harness; report.md gets the required lines
6 ledger: stop_reason and feedback_usd written for A18 builds only; 80 USD cap unchanged
7 generic: prompt, state file and handoff name no reaction, catalyst or plant
"""
import json
import sys
import tempfile
import time
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A.parents[1] / "extraction"))
import a18_state as s18  # noqa: E402
import build_mode as bm  # noqa: E402
import runner  # noqa: E402

MODEL = '''"""Plant model."""
PARAMS = {"price.feed": 1.0, "capacity": 100.0}


def reference():
    """Reference plant."""
    return plant_cost({})


def plant_cost(rec):
    """Cost per tonne."""
    return {"cost_usd_per_t": PARAMS["price.feed"] * 2}
'''


class Stub(bm.BuildMixin):
    def __init__(self, ws, amendment="A18", atomic=False):
        ws.mkdir(parents=True, exist_ok=True)
        self.ws, self.tok = ws, {"agent_in": 0, "agent_out": 0, "extract_in": 0, "extract_out": 0}
        self.stage, self.stage_t0, self.stage_rows, self.stage_tok0 = "model_checks", time.time(), [], dict(self.tok)
        self.build_version, self.amendment, self.stage_notes, self.trace = "V3.6-hybrid-workflow", amendment, [], []
        self.atomic, self.flowsheet_ok_time, self.errors, self.calls = atomic, "now", ["missing evidence_debt.json"], []

    def log(self, rec):
        self.trace.append(rec)

    def build_finish_errors(self):
        return list(self.errors)

    def b_run_analysis(self):
        self.calls.append("run_analysis")
        (self.ws / "analysis.json").write_text(json.dumps({"n_usable": 3}), encoding="utf-8")
        return "{}"

    def b_run_sensitivity(self):
        self.calls.append("run_sensitivity")
        return "{}"

    def b_run_three_optima(self):
        self.calls.append("run_three_optima")
        return "{}"


def passed_check(h, cost=2.0, passed=True):
    (h.ws / "model_check.json").write_text(json.dumps(dict(
        passed=passed, failures={} if passed else {"physics": ["unit X: compressor P_out <= P_in"]},
        reference=dict(name="ref", cost=cost, parts={"feed": cost}, operating={"T_K": 500}),
        input_fingerprint=h._fingerprint())), encoding="utf-8")


def t1_state(tmp):
    h = Stub(tmp / "s1")
    (h.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h)
    st = s18.update(h, "check_model")
    fields = ["run_id", "stage", "model_check", "model_version", "key_parameters", "key_results", "completed_tasks",
              "unresolved_issues", "last_iteration_changes", "next_action"]
    assert all(f in st for f in fields), [f for f in fields if f not in st]
    assert st["key_parameters"]["capacity"] == 100.0 and st["key_results"]["reference_cost_usd_per_t"] == 2.0
    assert st["model_check"]["passed_on_current_inputs"] is True and st["next_action"] == "assess_assumptions", st
    fp = s18.model_fingerprint(h.ws)
    (h.ws / "model.py").write_text(MODEL.replace('"""Cost per tonne."""', '"""Cost per tonne of product."""  # note'),
                                   encoding="utf-8")
    assert s18.model_fingerprint(h.ws) == fp                     # wording only: not substantive
    (h.ws / "model.py").write_text(MODEL.replace("* 2", "* 3"), encoding="utf-8")
    assert s18.model_fingerprint(h.ws) != fp
    st = s18.update(h, "replace_function")
    assert any("plant_cost" in c for c in st["last_iteration_changes"]), st["last_iteration_changes"]
    assert "plant_cost(rec)" in s18.model_summary(h.ws) and "PARAMS = Dict with 2 keys" in s18.model_summary(h.ws)


def t2_updates(tmp):
    h = Stub(tmp / "s2")
    (h.ws / "model.py").write_text(MODEL, encoding="utf-8")
    s18.after_tool(h, "read_file")                     # first sight of model.py counts as a change
    t0 = (h.ws / "run_state.json").stat().st_mtime_ns
    time.sleep(0.02)
    s18.after_tool(h, "read_file")                     # nothing changed: no update
    assert (h.ws / "run_state.json").stat().st_mtime_ns == t0
    for tool in ("check_model", "replace_function"):
        time.sleep(0.02)
        s18.after_tool(h, tool)
        assert (h.ws / "run_state.json").stat().st_mtime_ns > t0, tool
        t0 = (h.ws / "run_state.json").stat().st_mtime_ns
    time.sleep(0.02)
    (h.ws / "model.py").write_text(MODEL.replace("* 2", "* 4"), encoding="utf-8")   # write_file / run_python
    s18.after_tool(h, "write_file")
    assert (h.ws / "run_state.json").stat().st_mtime_ns > t0
    assert "write_file" in runner.AGENT_WRITERS and "a18_state.after_tool(self, c.name)" in (A / "runner.py").read_text(encoding="utf-8")


def t3_reset(tmp):
    h = Stub(tmp / "s3")
    (h.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h)
    h.stage = "parameters"
    h.b_set_stage("model_code", "x")                   # V3.3 milestone rule unchanged before feedback
    assert h.reset_pending == "model_code" and not getattr(h, "feedback_entered", False)
    h.reset_pending = None
    h.b_set_stage("model_checks", "x")
    assert not h.reset_pending
    h.b_set_stage("feedback", "x")
    assert h.reset_pending == "feedback" and h.feedback_entered
    text = bm.stage_handoff(h, "feedback")
    assert "run_state.json:" in text and "Summary of model.py:" in text and "Current check result:" in text
    assert "Stage notes so far" not in text and len(text) < 7000, len(text)
    for later in ("model_checks", "atomic_model", "analysis", "report"):
        h.reset_pending = None
        h.b_set_stage(later, "x")
        assert h.reset_pending == later, later
    old = Stub(tmp / "s3old", amendment="A17")
    old.stage = "model_checks"
    old.b_set_stage("feedback", "x")
    assert not getattr(old, "reset_pending", None) and not bm.a18_on(old)
    assert "Stage notes so far" in bm.stage_handoff(old, "analysis")


def t4_stop(tmp):
    usd = bm.usd_of
    h = Stub(tmp / "s4")
    (h.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h)
    assert s18.stop_reason(h, usd) is None                       # feedback not entered
    h.feedback_entered = True
    for _ in range(3):
        s18.after_tool(h, "assess_assumptions")
    assert h._a18_unchanged == 2 and s18.stop_reason(h, usd) is None
    (h.ws / "model.py").write_text(MODEL.replace("* 2", "* 5"), encoding="utf-8")   # substantive change resets the count
    passed_check(h, cost=5.0)
    s18.after_tool(h, "check_model")
    assert h._a18_unchanged == 0
    for _ in range(3):
        s18.after_tool(h, "request_critique")
    r = s18.stop_reason(h, usd)
    assert r and r.startswith("feedback converged"), r
    # (b) wording only
    h2 = Stub(tmp / "s4b")
    (h2.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h2)
    h2.feedback_entered = True
    for f in ("evidence_debt.json", "critique.json"):
        (h2.ws / f).write_text("{}", encoding="utf-8")
    h2.errors = ["open debt: price.feed"]
    assert s18.stop_reason(h2, usd) is None
    h2.errors = ["report must list uncertainty: price.feed", "missing analysis.json"]
    assert s18.stop_reason(h2, usd).startswith("feedback reduced to wording")
    # (c) spend
    h3 = Stub(tmp / "s4c")
    (h3.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h3)
    h3.feedback_entered, h3.stage = True, "feedback"
    h3.stage_rows = [dict(stage="feedback", usd_gpt55=9.0), dict(stage="analysis", usd_gpt55=40.0)]
    h3.tok["agent_in"] = 1_000_000                                  # 5 USD in the open feedback visit
    assert s18.stop_reason(h3, usd) is None and abs(s18.feedback_usd(h3, usd) - 14.0) < 1e-6
    h3.tok["agent_in"] = 1_300_000
    assert s18.stop_reason(h3, usd).startswith("feedback stage spend 15.50")
    # never before the checks pass
    passed_check(h3, passed=False)
    assert s18.stop_reason(h3, usd) is None
    passed_check(h3)
    (h3.ws / "model.py").write_text(MODEL + "\n# edited\n", encoding="utf-8")   # check no longer on current inputs
    assert s18.stop_reason(h3, usd) is None
    passed_check(h3)
    h3.atomic = True                                                 # atomic run: atomic_check must pass too
    assert s18.stop_reason(h3, usd) is None
    (h3.ws / "atomic_check.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
    assert s18.stop_reason(h3, usd)


def t5_close(tmp):
    h = Stub(tmp / "s5", atomic=True)
    (h.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h)
    (h.ws / "evidence_debt.json").write_text(json.dumps({"items": [{"item": "price.feed", "status": "kept_as_uncertainty",
                                                                   "note": "range kept from the price table"}]}), encoding="utf-8")
    (h.ws / "report.md").write_text("# Report\nbody\n", encoding="utf-8")
    h.errors = ["report must list uncertainty: price.feed"]
    h.stop_reason = "feedback converged"
    log = s18.close(h)
    assert h.calls == ["run_analysis", "run_sensitivity", "run_three_optima"], h.calls
    rep = (h.ws / "report.md").read_text(encoding="utf-8")
    assert rep.startswith("# Report\nbody") and "- price.feed: range kept from the price table" in rep, rep
    assert any(x.startswith("report.md") for x in log)


def t6_ledger(tmp):
    class L:
        build, ws, model, reaction, max_usd, start_iso = True, tmp / "s6", "m", "r", 80.0, "now"
        t0, tool_time, amendment, build_version = time.time(), {}, "A18", "V3.6-hybrid-workflow"
        tok = {"agent_in": 10, "agent_out": 1}
        stage, stage_rows, stage_tok0, stop_reason = "analysis", [dict(stage="feedback", usd_gpt55=3.25)], {}, "feedback converged"
    L.ws.mkdir()
    runner.Run.write_ledger(L(), "finished")
    led = json.loads((L.ws / "ledger.json").read_text(encoding="utf-8"))
    assert led["stop_reason"] == "feedback converged" and led["feedback_usd"] == 3.25 and led["status"] == "finished"
    L.amendment = "A17"
    runner.Run.write_ledger(L(), "finished")
    assert "stop_reason" not in json.loads((L.ws / "ledger.json").read_text(encoding="utf-8"))
    assert runner.MAX_USD_PER_BUILD == 80.0 and s18.FEEDBACK_USD_LIMIT == 15.0 and s18.UNCHANGED_ITERATIONS == 3
    assert bm.FEEDBACK_AMENDMENT >= "A18" and bm.a18_on(Stub(tmp / "s6b")) and not bm.a18_on(Stub(tmp / "s6c", "A17"))


def t7_generic(tmp):
    words = ("ammonia", "nh3", "methanol", "meoh", "methan", "propane", "propylene", "pdh", "sabatier", "haber",
             "ruthenium", "copper", "zinc", "platinum", "nickel", "iron")
    h = Stub(tmp / "s7")
    (h.ws / "model.py").write_text(MODEL, encoding="utf-8")
    passed_check(h)
    h.feedback_entered = True
    text = (s18.PROMPT + json.dumps(s18.update(h, "x")) + bm.stage_handoff(h, "feedback")
            + Path(s18.__file__).read_text(encoding="utf-8")).lower()
    hits = [w for w in words if w in text]
    assert not hits, hits


if __name__ == "__main__":
    res = {}
    with tempfile.TemporaryDirectory(prefix="a18-") as d:
        tmp = Path(d)
        for name, fn in [("state", t1_state), ("updates", t2_updates), ("reset", t3_reset), ("stop", t4_stop),
                         ("close", t5_close), ("ledger", t6_ledger), ("generic", t7_generic)]:
            fn(tmp)
            res[name] = "PASS"
            print(name, "PASS", flush=True)
    (A / "tests_v3" / "a18_test_results.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res))
