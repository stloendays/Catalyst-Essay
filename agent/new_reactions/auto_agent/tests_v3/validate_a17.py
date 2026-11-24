"""Offline checks for amendment A17 (no API or LLM call).

1 replace_function: top-level def, Class.method, assignment (PARAMS), new name appended, decorators kept in the span;
  code or result that does not parse is refused and the file is unchanged; non-.py files refused
2 b_replace_function: model.py needs the accepted flowsheet; runs the model.py import check; counted as a writer
3 lookup_price: exact, fuzzy and unknown items; the returned sources.csv row passes the price-table check
4 lookup_api: one function, module-qualified name, near-miss suggestion, card without the gate's own checks and inside
  the tool-output limit
5 gating: A17 tools and the library card only for builds stamped A17; the brief goes out as a separate message
6 generic: prompt and card name no reaction, catalyst or plant
"""
import csv
import json
import sys
import tempfile
import time
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A.parents[1] / "extraction"))
import a17_tools as t  # noqa: E402
import build_mode as bm  # noqa: E402
import lean_chem  # noqa: E402
import runner  # noqa: E402

SRC = '''import math

PARAMS = {"a": 1.0}


def deco(f):
    return f


@deco
def plant_cost(rec):
    return {"cost": PARAMS["a"] * 2}


class Model:
    def ref(self):
        return 1

    def other(self):
        return 2
'''


def t1_replace(tmp):
    f = tmp / "m.py"
    f.write_text(SRC, encoding="utf-8")
    out = t.replace_function(f, "plant_cost", "@deco\ndef plant_cost(rec):\n    return {'cost': PARAMS['a'] * 3}\n")
    assert out.startswith("replaced plant_cost") and "* 3" in f.read_text() and f.read_text().count("@deco") == 1, out
    t.replace_function(f, "PARAMS", 'PARAMS = {"a": 2.0, "b": 1.0}')
    assert '"b": 1.0' in f.read_text() and f.read_text().count("PARAMS = ") == 1
    t.replace_function(f, "Model.ref", "def ref(self):\n    return 5\n")
    txt = f.read_text()
    assert "        return 5" in txt and "def other(self)" in txt, txt
    assert t.replace_function(f, "new_helper", "def new_helper():\n    return 0\n").startswith("added")
    assert t.replace_function(f, "Model.extra", "def extra(self):\n    return 7\n").startswith("added")
    ns = {}
    exec(f.read_text(), ns)
    assert ns["Model"]().ref() == 5 and ns["Model"]().extra() == 7 and ns["plant_cost"]({})["cost"] == 6.0
    before = f.read_text()
    for bad in [("plant_cost", "def plant_cost(rec)\n    return 1\n"), ("Nope.x", "def x(self):\n    pass\n")]:
        try:
            t.replace_function(f, *bad)
        except ValueError as e:
            assert "parse" in str(e) or "not found" in str(e), e
        else:
            raise AssertionError(bad)
    assert f.read_text() == before
    try:
        t.replace_function(tmp / "basis.json", "x", "x = 1")
    except ValueError as e:
        assert "write_file" in str(e)
    else:
        raise AssertionError("json accepted")


class Stub(bm.BuildMixin):
    def __init__(self, ws, amendment="A17"):
        self.ws, self.tok = ws, {"agent_in": 0, "agent_out": 0, "extract_in": 0, "extract_out": 0}
        self.stage, self.stage_t0, self.stage_rows, self.stage_tok0 = "search", time.time(), [], dict(self.tok)
        self.build_version, self.amendment, self.stage_notes = "V3.6-hybrid-workflow", amendment, []
        self.checked = 0

    def log(self, rec):
        pass

    def path(self, p):
        return runner.Run.path(self, p)

    def _model_import_check(self):
        self.checked += 1
        return "\nmodel.py import check: ok"


def t2_tool(tmp):
    s = Stub(tmp)
    (tmp / "model.py").write_text(SRC, encoding="utf-8")
    assert s.b_replace_function("model.py", "PARAMS", "PARAMS = {}").startswith("draw the flowsheet first")
    s.flowsheet_ok_time = "now"
    out = s.b_replace_function("model.py", "PARAMS", "PARAMS = {'a': 4.0}")
    assert out.startswith("replaced PARAMS") and "import check" in out and s.checked == 1, out
    assert "replace_function" in runner.AGENT_WRITERS


def t3_price(tmp):
    prices = A / "prices.json"
    exact = t.lookup_price("electricity", prices)
    row = json.loads(exact)["sources_csv_row"]
    fuzzy = t.lookup_price("natural gas", prices)
    assert json.loads(fuzzy.splitlines()[0])["item"] == "natural_gas"
    assert t.lookup_price("unobtainium", prices).startswith("no price item")
    (tmp / "prices.json").write_text(prices.read_text(encoding="utf-8"), encoding="utf-8")
    with (tmp / "sources.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["parameter", "value", "unit", "type", "source", "location", "low", "high"])
        w.writerow(row.split(","))
    assert bm.price_failures(tmp) == [], bm.price_failures(tmp)


def t4_api():
    one = t.lookup_api("compressor")
    assert one.startswith("unitops.compressor(") and "power_GJ_per_t" in one
    assert t.lookup_api("unitops.compressor").startswith("unitops.compressor(")
    assert "did you mean" in t.lookup_api("compresor")
    card = t.api_card()
    assert "check_physics" not in card and "equilibrium_conversion" in card and len(card) < 7000, len(card)


def t5_gating(tmp):
    on, off = Stub(tmp / "on"), Stub(tmp / "off", amendment="A16")
    for d in (tmp / "on", tmp / "off"):
        d.mkdir()
    assert bm.a17_on(on) and not bm.a17_on(off) and bm.feedback_on(off)
    on.b_set_stage("reactor_flowsheet", "x")
    off.b_set_stage("reactor_flowsheet", "x")
    assert "Library card" in on.pending_brief and "Common problems" in on.pending_brief
    assert "Library card" not in off.pending_brief and "Common problems" in off.pending_brief
    assert {"lookup_api", "lookup_price", "replace_function"} <= lean_chem.stage_allowed("model_code", hybrid=True)
    assert [x["name"] for x in bm.A17_TOOLS] == ["lookup_api", "lookup_price", "replace_function"]
    assert bm.FEEDBACK_AMENDMENT >= "A17"          # A18 builds keep the A17 tools


def t6_generic():
    words = ("ammonia", "nh3", "methanol", "meoh", "methan", "propane", "propylene", "sabatier", "haber")
    text = (t.PROMPT + t.api_card() + json.dumps(bm.A17_TOOLS)).lower()
    assert not [w for w in words if w in text], [w for w in words if w in text]


if __name__ == "__main__":
    res = {}
    with tempfile.TemporaryDirectory(prefix="a17-") as d:
        tmp = Path(d)
        for name, fn in [("replace_function", lambda: t1_replace(tmp)), ("tool", lambda: t2_tool(tmp / "w")),
                         ("price", lambda: t3_price(tmp / "p")), ("api", t4_api), ("gating", lambda: t5_gating(tmp / "g")),
                         ("generic", t6_generic)]:
            for sub in ("w", "p", "g"):
                (tmp / sub).mkdir(exist_ok=True)
            fn()
            res[name] = "PASS"
            print(name, "PASS", flush=True)
    (A / "tests_v3" / "a17_test_results.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res))
