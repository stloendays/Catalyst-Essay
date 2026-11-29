"""Offline regressions for A25 runtime and result freshness."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))

import a19
import a23
import a25
import build_mode
import lean_chem
import runner
from validate_a24 import REACTION, reactor


def put(ws, name, obj):
    (ws / name).write_text(json.dumps(obj), encoding="utf-8")


class Build(build_mode.BuildMixin):
    amendment = a25.VERSION
    build_version = build_mode.BUILD_MODE_VERSION
    stage = "feedback"
    atomic = False

    def __init__(self, ws):
        self.ws = ws
        self.calls = []
        self.sensitivity_blocked = False
        self.model_error = False

    def log(self, row):
        pass

    def _check_model(self):
        self.calls.append("check_model")
        if self.model_error:
            return '{"passed":false, "error":"model import failed"}'
        out = {"passed": True, "input_fingerprint": self._fingerprint()}
        put(self.ws, "model_check.json", out)
        return json.dumps(out)

    def b_run_analysis(self):
        self.calls.append("run_analysis")
        put(self.ws, "analysis.json", {"input_fingerprint": self._fingerprint(), "n_usable": 2})
        (self.ws / "costs.csv").write_text("cost\n100\n101\n", encoding="utf-8")
        return "{}"

    def b_run_sensitivity(self):
        self.calls.append("run_sensitivity")
        if self.sensitivity_blocked:
            raise TimeoutError("synthetic timeout")
        put(self.ws, "sensitivity.json", {"input_fingerprint": self._fingerprint()})
        return "{}"

    def b_assess_assumptions(self):
        self.calls.append("assess_assumptions")
        put(self.ws, "evidence_debt.json", {"input_fingerprint": self._fingerprint(), "items": []})
        return "{}"


def resumed_chain_and_freshness(ws):
    h = Build(ws)
    (ws / "modules" / "sub").mkdir(parents=True)
    child = ws / "modules" / "sub" / "calibration.json"
    child.write_text('{"pressure":30}', encoding="utf-8")
    h.sensitivity_blocked = True
    first = json.loads(h.b_check_model())
    assert first["passed"] and "run_sensitivity: FAILED" in " ".join(first["chained"]["steps"])
    assert h.calls == ["check_model", "run_analysis", "run_sensitivity"]
    # A different instance can read the persisted checkpoint and resume at the missing step.
    new = Build(ws)
    resumed = json.loads(new.b_check_model())
    assert resumed["unchanged"] and resumed["chained"]["steps"][0] == "run_analysis: reused"
    assert new.calls == ["run_sensitivity", "assess_assumptions"]
    assert a19._deterministic_tools(new) == ["check_model: reused", "run_analysis: reused",
                                           "run_sensitivity: reused", "assess_assumptions: reused"]
    assert new.calls == ["run_sensitivity", "assess_assumptions"]
    fp = new._fingerprint()
    put(ws, "accounting.json", {"new": 1})
    child.write_text('{\n "pressure": 30\n}', encoding="utf-8")
    assert new._fingerprint() == fp
    child.write_text('{"pressure":45}', encoding="utf-8")
    assert new._fingerprint() != fp and not a25.checkpoint(new, "run_analysis")
    assert build_mode.BuildMixin.b_run_analysis(new).startswith("refused")
    new.model_error = True
    result = json.loads(new.b_check_model())
    assert not result["passed"] and not a25.model_checkpoint(new)
    assert "model import failed" in (ws / "model_check.json").read_text(encoding="utf-8")
    assert a19._deterministic_tools(new)[0].startswith("check_model: FAILED")


def observation_window(ws):
    p = ws / "model.py"
    p.write_text("\n".join(f"line {i}" for i in range(350)), encoding="utf-8")
    h = SimpleNamespace(amendment="A25", path=lambda q: ws / q, _call_id="r")
    line = lean_chem.read_file(h, "model.py", 0, 300)
    assert "next_start=120" in line and "line 119" in line and "line 120" not in line
    line = lean_chem.read_file(h, "model.py", 120, 300)
    assert "next_start=240" in line and "line 120" in line
    assert "line 299" in lean_chem.read_file(h, "model.py", 0, 300, force=True)
    output = json.dumps({"passed": False, "failures": {"physics": ["causal message"] + ["detail " * 300] * 20}})
    show = json.loads(a25.bounded_output(ws, "check_model", 5, output, 2000))
    assert not show["passed"] and show["failures"]["physics"] == ["causal message"]
    assert (ws / show["full_output"]).read_text(encoding="utf-8") == output

    items = [{"type": "function_call_output", "call_id": str(i), "output": "message " * 90} for i in range(26)]
    runner.compact_history(items, batch=10, compacted=set())
    assert all("masked" in i["output"] for i in items[:10])
    assert all("masked" not in i["output"] for i in items[10:])


def trusted_accounting(ws):
    prices = json.loads((A / "prices.json").read_text(encoding="utf-8"))
    put(ws, "build_version.json", {"amendment": "A25"})
    put(ws, "flowsheet.json", {})
    put(ws, "prices.json", prices)
    rec = {"components": [["Re", 1.0]]}
    r = reactor()
    recover = 1000 / (32 * 32.042)

    def cost(rec):
        return dict(physics=dict(reactor=r, units=[dict(name="R", type="reactor")],
                                 catalyst_replacement_kg_per_t=.2),
                    accounting={"origin": "placeholder"}, balances={"capacity_t_per_y": 100_000},
                    parts={"feed": 100, "catalyst": 0}, operating={"product_recovery": recover})

    model = SimpleNamespace(REACTION=REACTION, PARAMS={}, plant_cost=cost)
    model.reference = lambda: dict(model.plant_cost(rec), record=rec)
    a23.wrap_model(model, ws)
    result = model.reference()
    account = result["accounting"]["engineering"]
    assert not account["failures"] and result["parts"]["catalyst"] > 4
    assert account["catalyst"]["metals"][0]["element"] == "Re"
    assert result["accounting"]["agent"]["parts"]["catalyst"] == 0


if __name__ == "__main__":
    for fn in (resumed_chain_and_freshness, observation_window, trusted_accounting):
        with TemporaryDirectory() as tmp:
            fn(Path(tmp))
        print(f"{fn.__name__}: PASS")
