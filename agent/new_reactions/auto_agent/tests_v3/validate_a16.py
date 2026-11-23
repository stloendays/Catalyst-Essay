"""Offline checks for amendment A16 (no API or LLM call).

1 error location: file, line and call chain of an exception raised in workspace code
2 missing files and keys: who writes the file / who needs the key; wrong names get the nearest real name
3 one fixed hint per check type (field path, legal values, example); TOF unit hint lists the legal spellings
4 stoichiometry messages name the species with the largest deviations and the amounts
5 check history: new -> still failing (2nd, 3rd) -> source lines attached at the 3rd -> fixed
6 dev-set common problems: built from development runs only, shown once at the first modeling stage, kept in the
  context reset of that stage
7 spend cap 80 USD; quota waits excluded from wall time (parallel waits counted once)
8 hints and the common-problems list contain no reaction, catalyst or plant names (generic rules)
9 old workspaces (no amendment field) keep the A15 behaviour
"""
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A.parents[1] / "extraction"))
import build_mode as bm  # noqa: E402
import dev_common_problems as dcp  # noqa: E402
import feedback  # noqa: E402
import interfaces as ic  # noqa: E402
import llm_route  # noqa: E402
import physics_gate as pg  # noqa: E402
import runner  # noqa: E402

REACTION_WORDS = ("ammonia", "nh3", "methanol", "meoh", "methan", "propane", "propylene", "pdh", "co2 hydrogenation",
                  "sabatier", "haber", "ruthenium", "iron catalyst", "copper", "zinc", "platinum")


def t1_location(tmp):
    (tmp / "model.py").write_text("def helper(x):\n    return x + undefined_name\n\n\ndef reference():\n    return helper(1)\n",
                                  encoding="utf-8")
    sys.path.insert(0, str(tmp))
    try:
        import importlib
        model = importlib.import_module("model")
        try:
            model.reference()
        except NameError as exc:
            text = feedback.explain_exception(exc, tmp)
        else:
            raise AssertionError("no error")
    finally:
        sys.path.remove(str(tmp))
        sys.modules.pop("model", None)
    assert "model.py:2 in helper()" in text, text
    assert "call chain" in text and "model.py:6 reference()" in text, text


def t2_missing():
    h = feedback.missing_hint
    assert "assess_assumptions" in h("FileNotFoundError: [Errno 2] No such file or directory: 'D:\\agent_runs\\x\\evidence_debt.json'")
    assert "no tool writes records.csv" in h("No such file or directory: 'D:\\agent_runs\\x\\records.csv'")
    assert "workspace top level" in h("No such file or directory: 'D:\\agent_runs\\x\\scripts\\sources.csv'")
    assert "did you mean" in h("No such file or directory: 'D:\\agent_runs\\x\\record.csv'")
    assert "extract_papers" in h("No such file or directory: 'D:\\agent_runs\\x\\extracted\\p1.json'")
    rv = feedback.review(Path(tempfile.mkdtemp()), "t", {"interfaces": ["reactor_to_process: reactor interface data: 'inlet_kmol_per_t'"]})
    assert "produced by your model.py" in rv["items"]["interfaces"][0]["missing_key"], rv
    k = h("KeyError: 'inlet_kmol_per_t'")
    assert "reactor_to_process" in k and "model.py" in k, k
    try:
        {}["primary_efficiency"]
    except KeyError as exc:
        assert "basis.utilities.primary_efficiency" in feedback.explain_exception(exc)


def t3_hints():
    for key, v in feedback.CHECK_HINTS.items():
        assert v["fields"] and v["legal"] and v["example"], key
    tof = feedback.hint_for("interfaces", "mkm_to_reactor: TOF units must be declared as per-site per-second")["legal"]
    assert all(s in tof for s in ("'s^-1'", "'1/s'", "'site^-1 s^-1'")), tof
    cases = {("physics", "element_balance reaction: element C imbalanced in nu (1)"): "element_balance reaction",
             ("physics", "unit C1 compression/separation: compressor P_out <= P_in"): "compression/separation",
             ("physics", "ledger unit K1 cooling: cooling_utility: purchased energy"): "cooling",
             ("physics", "capital_plausibility: capital_plausibility: C1 9e+05 USD/kW outside [200, 8000]"): "capital_plausibility",
             ("sources", "x: assumption without low/high"): "sources",
             ("stoichiometry", "key_feed_t_per_t 0.5 < stoichiometric minimum 0.8"): "stoichiometry"}
    for (check, msg), key in cases.items():
        assert feedback.hint_key(check, msg) == key, (check, msg, feedback.hint_key(check, msg))


class M:
    REACTION = dict(nu={"CO": -1, "H2": -3, "CH4": 1}, key="CO", product="CH4")   # H and O deliberately unbalanced


def t4_stoichiometry():
    out = dict(physics=dict(reactor=dict(T_K=600, P_bar=10, feed_mol_frac={"CO": .25, "H2": .75}, per_pass_conversion=.2,
                                         heat_duty_GJ_per_t=-1),
                            boundary=dict(in_t_per_t={"CO": 1.75, "H2": .38}, out_t_per_t={"CH4": 1.0}),
                            units=[dict(name="R", type="reactor", purchased_energy_GJ_per_t=0, internal_fuel_GJ_per_t=0, capex_usd=0)]),
               balances=dict(energy_GJ_per_t=0, capex_usd=0), parts=dict(energy=0))
    fails = pg.check_physics(M, out, dict(units=[dict(name="R", type="reactor")], streams=[]))
    nu = next(f for f in fails if f.startswith("element_balance reaction"))
    assert "atoms per species x coefficient" in nu and ("CO -1" in nu or "H2 -6" in nu), nu
    bal = next(f for f in fails if f.startswith("element_balance boundary_mass"))
    assert "largest species differences" in bal and "in " in bal and "out " in bal, bal
    r = dict(inlet_kmol_per_t={"CO": 10, "H2": 30}, outlet_kmol_per_t={"CO": 8, "H2": 24, "CH4": 1}, per_pass_conversion=.2,
             feed_mol_frac={"CO": .25, "H2": .75}, T_K=600, P_bar=10, heat_duty_GJ_per_t=-1)
    v = ic.reactor_process(M, dict(physics=dict(reactor=r)), dict(units=[dict(name="R", type="reactor")],
                                                                  streams=[dict(name="s", from_="x", to="R", species=["CO", "H2"])]))
    text = " ".join(v.reasons)
    assert "reactor outlet element imbalance" in text and "largest species differences" in text, text


def t5_history(tmp):
    f = {"physics": [{"message": "unit C1 compression/separation: compressor P_out <= P_in", "count": 3}]}
    r1 = feedback.review(tmp, "check_model", f)
    assert r1["items"]["physics"][0]["status"] == "new" and r1["items"]["physics"][0]["help"] == "compression/separation"
    assert isinstance(r1["help"]["compression/separation"], dict) and "source" not in r1
    r2 = feedback.review(tmp, "check_model", f)
    assert r2["items"]["physics"][0]["status"] == "still failing (2 checks in a row)", r2
    assert "source" not in r2
    r3 = feedback.review(tmp, "check_model", f)
    assert r3["items"]["physics"][0]["status"] == "still failing (3 checks in a row)" and list(r3.get("source", {})) == ["compression/separation"], r3
    assert "def unit_check(u):" in r3["source"]["compression/separation"]
    r4 = feedback.review(tmp, "check_model", {"sources": ["p: assumption without low/high"]})
    assert any("compressor P_out" in x for x in r4["fixed"]) and r4["items"]["sources"][0]["status"] == "new"
    # numbers and record tags do not create a new identity
    a = feedback.signature("physics", "10_1/x#3: capital_plausibility: C1 9e+05 USD/kW")
    b = feedback.signature("physics", "10_1/x#7: capital_plausibility: C1 7e+04 USD/kW")
    assert a == b, (a, b)


class Stub(bm.BuildMixin):
    def __init__(self, ws):
        self.ws, self.tok = ws, {"agent_in": 0, "agent_out": 0, "extract_in": 0, "extract_out": 0}
        self.stage, self.stage_t0, self.stage_rows, self.stage_tok0 = "search", time.time(), [], dict(self.tok)
        self.build_version, self.amendment, self.stage_notes, self.trace = "V3.6-hybrid-workflow", "A16", [], []

    def log(self, rec):
        self.trace.append(rec)


def t6_common(tmp):
    runs = tmp / "runs"
    for name in ("ch4_x1", "pdh_x2", "nh3_v36_r1", "meoh_b1", "nh3dec_b2"):
        (runs / name).mkdir(parents=True)
        (runs / name / "trace.jsonl").write_text(json.dumps({"tool": "check_model", "output": '{"passed": false, "failures": '
                                                            '{"physics": ["compressor P_out <= P_in"]}}'}) + "\n", encoding="utf-8")
    dev, counts, _ = dcp.collect(runs)
    assert [d.name for d in dev] == ["ch4_x1", "pdh_x2"] and counts["compressor_direction"] == 2, (dev, counts)
    shipped = json.loads((A / "dev_common_problems.json").read_text(encoding="utf-8"))
    assert shipped["problems"] and "ch4_" in shipped["source"]
    s = Stub(tmp)
    s.b_set_stage("screening", "x")
    assert not getattr(s, "pending_brief", None)
    first = json.loads(s.b_set_stage("reactor_flowsheet", "x"))
    assert "next message" in first.get("note", "") and s.pending_brief.startswith("Common problems"), first
    s.pending_brief = None
    s.b_set_stage("model_code", "x")
    assert not s.pending_brief
    s2 = Stub(tmp / "s2")
    (tmp / "s2").mkdir()
    s2.b_set_stage("model_code", "x")                     # shown at a milestone stage: survives the context reset
    assert "Common problems" in bm.stage_handoff(s2, "model_code")
    assert "Common problems" not in bm.stage_handoff(s2, "analysis")
    old = Stub(tmp / "s3")
    (tmp / "s3").mkdir()
    old.amendment = ""                                    # A15 workspace: unchanged behaviour
    assert json.loads(old.b_set_stage("reactor_flowsheet", "x")) == {"stage": "reactor_flowsheet"} and not getattr(old, "pending_brief", None)
    assert not bm.feedback_on(old) and bm.feedback_on(s)


def t7_cap_and_waits():
    assert runner.MAX_USD_PER_BUILD == 80.0
    before = llm_route.waited_s()
    ts = [threading.Thread(target=llm_route.wait_s, args=(0.3,)) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    waited = llm_route.waited_s() - before
    assert 0.25 <= waited <= 0.6, waited        # four parallel waits of 0.3 s count about once


def t8_generic():
    texts = [json.dumps(feedback.CHECK_HINTS, ensure_ascii=False), json.dumps(feedback.FIELD_OWNERS),
             feedback.common_problems(), json.dumps([c[3:] for c in dcp.CLASSES])]
    low = " ".join(texts).lower()
    hits = [w for w in REACTION_WORDS if w in low]
    assert not hits, hits


if __name__ == "__main__":
    results = {}
    with tempfile.TemporaryDirectory(prefix="a16-") as t:
        tmp = Path(t)
        for name, fn in [("location", lambda: t1_location(tmp)), ("missing", t2_missing), ("hints", t3_hints),
                         ("stoichiometry", t4_stoichiometry), ("history", lambda: t5_history(tmp / "h")),
                         ("common_problems", lambda: t6_common(tmp / "c")), ("cap_waits", t7_cap_and_waits),
                         ("generic", t8_generic)]:
            for d in (tmp / "h", tmp / "c"):
                d.mkdir(exist_ok=True)
            fn()
            results[name] = "PASS"
            print(name, "PASS", flush=True)
    (A / "tests_v3" / "a16_test_results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(results))
