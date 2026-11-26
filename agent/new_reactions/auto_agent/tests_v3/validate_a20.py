"""Offline checks for amendment A20 (no API or LLM call).

1 grading thresholds: >= 5 % major, 1-5 % minor, < 1 % record; ranking change, pending or failed impact -> major
2 program checks: P1 unpriced cooling duty, P2 plant total vs per-tonne basis, P3 class ranges (catalyst share), P4/P5
  status from model_check.json, P6 extrapolation; review_checks.json written
3 request_critique (A20): program issues + checklist; a parameter fix is applied and graded (minor by energy, major by a
  ranking change); a function fix is pending major; a missing item or a fail without evidence is asked again once and
  then recorded as unchecked; notes do not become issues; PARAMS restored
4 estimate_impact: numbers not found in the result files refused; a valid expression grades the pending issue
5 answers: minor issues block until answered, record issues never; only major rejections get the reviewer check
6 downloads: Elsevier/MDPI DOIs are not fetched; a local copy (earlier run or the user's inbox) is used and joins the
  library; otherwise wanted.csv gets the DOI and the agent is told to choose another paper; an older build is unchanged
7 nus-fetch deadline: the whole process tree is ended and download_papers returns
8 wiring: runner offers estimate_impact and the A20 prompt for A20 builds only; new builds are stamped A20; generic text
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A.parent))
sys.path.insert(0, str(A.parents[1] / "extraction"))
import a19  # noqa: E402
import a20  # noqa: E402
import build_mode as bm  # noqa: E402
import paper_library as pl  # noqa: E402
import runner  # noqa: E402

MODEL = '''
PARAMS = {"e": 1.0, "cat": 2.0, "inv_kg": 1000.0}
REACTION = {"key": "A", "product": "B", "MW": {"A": 30.0, "B": 28.0}}

def _units():
    return [dict(name="feed compressor", type="compressor", cooling_duty_GJ_per_t=0.5, cooling_medium="",
                 recovered_heat_GJ_per_t=0.0, power_GJ_per_t=0.3),
            dict(name="cooler", type="heat_exchanger", cooling_duty_GJ_per_t=1.0, cooling_medium="cooling_water"),
            dict(name="reactor", type="reactor", catalyst_inventory_kg=PARAMS["inv_kg"],
                 catalyst_inventory_kg_per_t=PARAMS["inv_kg"] / 1e5 * 3)]

def plant_cost(rec):
    e, cat = PARAMS["e"], PARAMS["cat"]
    energy = 2.0 * e
    parts = {"feed": 80.0 + rec.get("w", 0.0), "energy": 10.0 * energy, "capital": 10.0, "catalyst": cat * rec.get("c", 1.0),
             "other": 0.0}
    cost = sum(parts.values())
    return {"cost_usd_per_t": cost, "parts": parts, "operating": {"T_K": rec.get("T_K", 700.0), "P_bar": 10.0,
            "per_pass_conversion": 0.5},
            "balances": {"energy_GJ_per_t": energy, "capex_usd": 1.0e7, "capacity_t_per_y": 1.0e5, "key_feed_t_per_t": 1.1},
            "physics": {"units": _units()}}

def reference():
    out = plant_cost({"w": 0.0, "c": 1.0, "T_K": 720.0})
    out["name"] = "ref"
    return out
'''
RECS = [dict(paper="p1", idx=0, catalyst="cat-a", T_K=650.0, P_bar=1.0, X=0.5, S=1.0, r=1.0, y_key=1.0, w=0.0, c=1.0,
             location="Table 1", page=3),
        dict(paper="p2", idx=0, catalyst="cat-b", T_K=700.0, P_bar=1.0, X=0.5, S=1.0, r=1.0, y_key=1.0, w=-3.0, c=3.0,
             location="Table 2", page=4),
        dict(paper="p3", idx=0, catalyst="cat-c", T_K=690.0, P_bar=2.0, X=0.5, S=1.0, r=1.0, y_key=1.0, w=-1.0, c=1.5,
             location="Figure 3", page=5)]


class Stub(bm.BuildMixin):
    def __init__(self, ws, amendment="A20"):
        ws.mkdir(parents=True, exist_ok=True)
        self.ws, self.tok = ws, {"agent_in": 0, "agent_out": 0, "extract_in": 0, "extract_out": 0}
        self.stage, self.build_version, self.amendment, self.trace = "feedback", "V3.6-hybrid-workflow", amendment, []
        self.reaction = "C2H6 dehydrogenation to C2H4 (C2H6 -> C2H4 + H2)"
        self.critic_answers, self.critic_payloads = [], []
        (ws / "model.py").write_text(MODEL, encoding="utf-8")
        (ws / "sources.csv").write_text("parameter,value,unit,type,source,location,low,high\n"
                                        "e,1.0,-,assumption,,,0.5,1.5\ncat,2.0,USD/t,assumption,,,1,3\n"
                                        "inv_kg,1000,kg,assumption,,,500,2000\n", encoding="utf-8")
        (ws / "basis.json").write_text("{}", encoding="utf-8")
        (ws / "flowsheet.json").write_text("{}", encoding="utf-8")
        (ws / "model_check.json").write_text(json.dumps(dict(passed=True, failures={})), encoding="utf-8")
        (ws / "ocr").mkdir(exist_ok=True)
        for r in RECS:
            (ws / "ocr" / f"{r['paper']}.md").write_text(f"intro text\n{r['location']} conversion 50 % at "
                                                         f"{r['T_K'] - 273.15:.0f} C\n", encoding="utf-8")

    def log(self, rec):
        self.trace.append(rec)

    def _load_model(self):
        mod = types.ModuleType("toy_model")
        exec(compile(MODEL, "model.py", "exec"), mod.__dict__)
        return mod

    def _records(self):
        return [dict(r) for r in RECS]

    def _critic_call(self, payload, instructions=None):
        self.critic_payloads.append((payload, instructions))
        return self.critic_answers.pop(0), 100, 10


def t1_levels():
    L = a20.level
    assert L(dict(d_cost_pct=6.0, d_energy_pct=0.1)) == "major"
    assert L(dict(d_cost_pct=0.2, d_energy_pct=-5.0)) == "major"
    assert L(dict(d_cost_pct=1.0, d_energy_pct=None)) == "minor"
    assert L(dict(d_cost_pct=0.99, d_energy_pct=0.5)) == "record"
    assert L(dict(d_cost_pct=0.1, d_energy_pct=0.1, rank_changed=True)) == "major"
    assert L(dict(pending=True)) == L(dict(error="x")) == L(dict(d_cost_pct=None, d_energy_pct=None)) == L(None) == "major"


def t2_program_checks(tmp):
    h = Stub(tmp / "t2")
    doc = a20.program_checks(h)
    assert (h.ws / a20.PROGRAM_FILE).exists()
    c = doc["checks"]
    assert doc["reaction_class"] == "dehydrogenation"
    assert not c["P1"]["passed"] and [x["unit"] for x in c["P1"]["items"]] == ["feed compressor"], c["P1"]
    assert not c["P2"]["passed"] and "catalyst_inventory_kg" in c["P2"]["items"][0]["field"], c["P2"]
    assert c["P3"]["passed"] and c["P4"]["passed"] and c["P5"]["passed"]
    assert c["P6"]["items"]["T_K"]["outside_K"] == 20.0 and c["P6"]["items"]["P_bar"]["outside_factor"] == 5.0
    lv = {i["check"]: a20.level(i["impact"]) for i in doc["issues"]}
    assert lv == {"P1": "record", "P2": "major"}, lv
    # catalyst share over the class bound -> P3 major
    h2 = Stub(tmp / "t2b")
    (h2.ws / "model.py").write_text(MODEL.replace('"cat": 2.0', '"cat": 60.0'), encoding="utf-8")
    h2._load_model = lambda: _mod(MODEL.replace('"cat": 2.0', '"cat": 60.0'))
    d2 = a20.program_checks(h2)
    p3 = [i for i in d2["issues"] if i["check"] == "P3"]
    assert p3 and p3[0]["unit_or_item"] == "catalyst_share" and a20.level(p3[0]["impact"]) == "major", p3
    assert "P1" in a20.summary(d2) and "note" in a20.summary(d2)


def _mod(src):
    mod = types.ModuleType("toy_model2")
    exec(compile(src, "model.py", "exec"), mod.__dict__)
    return mod


def _item(cid, verdict, fix=None, evidence="sources.csv row e"):
    return dict(id=cid, verdict=verdict, evidence=evidence, reason=f"{cid} reason", fix=fix)


def t3_request_critique(tmp):
    h = Stub(tmp / "t3")
    first = dict(checklist=[_item("C1", "pass"), _item("C2", "fail", dict(kind="parameter", changes={"e": 1.02})),
                            _item("C3", "fail", dict(kind="function", description="use a power-law rate")),
                            _item("C4", "fail", dict(kind="parameter", changes={"e": 1.5}), evidence="")],
                 notes=["a free remark"])
    second = dict(first, checklist=first["checklist"] + [_item("C9", "pass")])
    h.critic_answers = [first, second]
    out = json.loads(h.b_request_critique())
    assert len(h.critic_payloads) == 2, "asked again once"
    payload, instr = h.critic_payloads[0]
    assert instr == a20.CRITIC_INSTRUCTIONS and [c["id"] for c in payload["checklist"]] == ["C1", "C2", "C3", "C4", "C5"]
    assert len(payload["sampled_records"]) == 3 and all("ocr_excerpt" in s for s in payload["sampled_records"])
    assert "Table" in payload["sampled_records"][0]["ocr_excerpt"] or "Figure" in payload["sampled_records"][0]["ocr_excerpt"]
    assert "problems" in h.critic_payloads[1][0]
    doc = json.loads((h.ws / "critique.json").read_text(encoding="utf-8"))
    assert doc["amendment"] == "A20"
    rnd = doc["rounds"][0]
    assert rnd["unchecked"] == ["C4", "C5"], rnd["unchecked"]
    assert rnd["notes"] == ["a free remark"] and rnd["asked_again"]
    sev = {i["id"]: i["severity"] for i in rnd["issues"]}
    assert sev == {"r1:P1:feed-compressor": "record", "r1:P2:physics-units-reactor-catalyst-inventory": "major",
                   "r1:C2": "minor", "r1:C3": "major"}, sev
    c2 = next(i for i in rnd["issues"] if i["id"] == "r1:C2")
    assert abs(c2["impact"]["d_energy_pct"] - 2.0) < 1e-6 and not c2["impact"]["rank_changed"], c2["impact"]
    assert next(i for i in rnd["issues"] if i["id"] == "r1:C3")["impact"]["pending"]
    assert rnd["reference_at_review"]["cost"] == 112.0 and out["round"] == 1
    # a parameter fix that changes the cheapest catalyst is major whatever its effect at the reference
    imp = a20.impact_of_params(h, {"cat": 2.5})
    assert imp["rank_changed"] is False, imp
    imp = a20.impact_of_params(h, {"cat": 0.0})
    assert imp["cheapest_before"] == "cat-a" and imp["cheapest_after"] == "cat-b" and a20.level(imp) == "major", imp
    assert a20.impact_of_params(h, {"nope": 1})["error"].startswith("KeyError")
    m = h._load_model()
    assert m.PARAMS["cat"] == 2.0
    # record corrections: the record's own cost and the ranking; documentation fixes change no number
    recs = h._records()
    imp = a20.impact_of_record(h, recs, dict(record="p1#0", field="X", value=0.4))
    assert imp["d_cost_pct"] == 0.0 and not imp["rank_changed"] and a20.level(imp) == "record", imp
    assert a20.level(a20.impact_of_record(h, recs, dict(record="p1#0", field="catalyst", value=1))) == "major"
    assert a20.level(a20.impact_of_record(h, recs, dict(record="p9#0", field="X", value=1))) == "major"
    h2 = Stub(h.ws.parent / "t3b")
    h2.critic_answers = [dict(checklist=[
        _item("C1", "fail", dict(kind="record", record="p2#0", field="S", value=0.9)), _item("C2", "pass"),
        _item("C3", "pass"), _item("C4", "fail", dict(kind="documentation", description="decision cites 600 K")),
        _item("C5", "not_applicable")])]
    h2.b_request_critique()
    rnd = json.loads((h2.ws / "critique.json").read_text(encoding="utf-8"))["rounds"][0]
    sev = {i["id"]: i["severity"] for i in rnd["issues"] if i["source"] == "checklist"}
    assert sev == {"r1:C1": "record", "r1:C4": "record"}, sev
    assert len(h2.critic_payloads) == 1 and rnd["unchecked"] == []
    return h


def t4_estimate_impact(h):
    bad = h.b_estimate_impact("r1:C3", "123.456*2", "0", "x" * 50)
    assert bad.startswith("refused: numbers not found"), bad
    assert h.b_estimate_impact("r1:C2", "1", "0", "x" * 50).startswith("refused: r1:C2 is not a pending")
    assert h.b_estimate_impact("r1:C3", "1", "0", "short").startswith("refused: explain")
    (h.ws / "energy_ledger.csv").write_text("unit,cooling_duty_GJ_per_t\nreactor,0.37\n", encoding="utf-8")
    ok = json.loads(h.b_estimate_impact("r1:C3", "0.37 * 0.02 * 10", "0.37*0.02",
                                        "cooling duty 0.37 GJ/t times circuit electricity 0.02 times 10 USD/GJ"))
    assert ok["severity"] == "record", ok
    doc = json.loads((h.ws / "critique.json").read_text(encoding="utf-8"))
    c3 = next(i for r in doc["rounds"] for i in r["issues"] if i["id"] == "r1:C3")
    assert c3["severity"] == "record" and "estimate_impact" in c3["impact"]["method"]


def t5_answers(h):
    open_ids = a19.open_review(h.ws)
    assert set(open_ids) == {"r1:C2", "r1:P2:physics-units-reactor-catalyst-inventory"}, open_ids
    assert a20.open_issues(h.ws) == open_ids
    calls = []
    h._check_rejections = lambda ids: calls.append(ids) or []
    out = h.b_respond_critique("r1:C2", "rejected", "the energy change is within the stated range")
    assert calls == [] and json.loads(out)["response"]["action"] == "rejected"
    h.b_respond_critique("r1:P2:physics-units-reactor-catalyst-inventory", "rejected", "basis is per batch")
    assert calls == [["r1:P2:physics-units-reactor-catalyst-inventory"]]
    assert a19.open_review(h.ws) == []
    # an A19 critique keeps the old rule (major only)
    ws = h.ws.parent / "t5_a19"
    ws.mkdir()
    (ws / "critique.json").write_text(json.dumps(dict(rounds=[dict(issues=[dict(id="r1:a", severity="minor")])])),
                                      encoding="utf-8")
    assert a19.open_review(ws) == []


class DL(runner.Run):
    def __init__(self, ws, amendment):
        self.ws, self.amendment, self.build_version = ws, amendment, "V3.6-hybrid-workflow"
        self.oa_calls = []

    def _title(self, doi):
        return "Ammonia decomposition over ruthenium catalysts supported on oxides"

    def _oa_download(self, doi):
        self.oa_calls.append(doi)
        return None


def t6_downloads(tmp):
    import csv
    lib, runs = tmp / "lib", tmp / "runs"
    old = pl.ROOT, pl.RUNS, runner.NUS_FETCH, runner.NUS_LOCK, pl._pdf_text, pl.USER_FETCH_DIR
    (tmp / "noop.cmd").write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    pl.ROOT, pl.RUNS, pl.USER_FETCH_DIR = lib, runs, tmp / "user_fetch"
    runner.NUS_FETCH, runner.NUS_LOCK = str(tmp / "noop.cmd"), tmp / "nus6.lock"
    try:
        ws = runs / "new_run"
        (ws / "pdf").mkdir(parents=True)
        h = DL(ws, "A20")
        res = json.loads(h.t_download_papers(["10.1016/j.x.2020.1", "10.3390/y1", "10.1021/z1"]))
        st = {r["doi"]: r["status"] for r in res}
        assert st["10.1016/j.x.2020.1"] == st["10.3390/y1"] == "user_download", res
        assert h.oa_calls == ["10.1021/z1"], h.oa_calls          # only the other publisher went to open access
        rows = list(csv.DictReader(open(lib / "wanted.csv", encoding="utf-8-sig")))
        assert {r["doi"] for r in rows} == {"10.1016/j.x.2020.1", "10.3390/y1"} and rows[0]["runs"] == "new_run"
        fq = list(csv.DictReader(open(tmp / "user_fetch" / "manifest.csv", encoding="utf-8-sig")))
        assert [(r["doi"], r["status"]) for r in fq] == [("10.1016/j.x.2020.1", "manual"), ("10.3390/y1", "manual")], fq
        json.loads(h.t_download_papers(["10.3390/y1"]))        # listed once only
        assert len(list(csv.DictReader(open(tmp / "user_fetch" / "manifest.csv", encoding="utf-8-sig")))) == 2
        # a PDF filed by nus-fetch option 7 (status ok in the user's manifest) is used
        (tmp / "user_fetch" / "paper_y3.pdf").write_bytes(b"%PDF-1.4\n" + b"3" * 2000)
        with open(tmp / "user_fetch" / "manifest.csv", "a", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerow(["t", "10.3390/y3", "ok", "manual:x", "paper_y3.pdf"] + [""] * 7)
        res = json.loads(h.t_download_papers(["10.3390/y3"]))
        assert res[0]["route"] == "local copy", res
        assert (ws / "pdf" / (pl.slug("10.3390/y3") + ".pdf")).read_bytes().startswith(b"%PDF-1.4\n3")
        # a copy from an earlier run is used and joins the library
        old_run = runs / "old_run" / "pdf"
        old_run.mkdir(parents=True)
        (old_run / (pl.slug("10.1016/j.x.2020.1") + ".pdf")).write_bytes(b"%PDF-1.4\n" + b"0" * 2000)
        res = json.loads(h.t_download_papers(["10.1016/j.x.2020.1"]))
        assert res[0]["status"] == "ok" and res[0]["route"] == "local copy", res
        assert (lib / "pdf" / (pl.slug("10.1016/j.x.2020.1") + ".pdf")).exists()
        # a PDF the user saved into the inbox is matched by the DOI on its first pages
        (lib / "inbox").mkdir()
        (lib / "inbox" / "download (3).pdf").write_bytes(b"%PDF-1.4\n" + b"1" * 2000)
        (lib / "inbox" / "other.pdf").write_bytes(b"%PDF-1.4\n" + b"2" * 2000)
        texts = {"download (3).pdf": "journal x doi 10.3390/y1 first page", "other.pdf": "unrelated paper"}
        pl._pdf_text = lambda p, pages=2: texts[Path(p).name]
        res = json.loads(h.t_download_papers(["10.3390/y1"]))
        assert res[0]["status"] == "ok" and res[0]["route"] == "local copy", res
        assert (ws / "pdf" / (pl.slug("10.3390/y1") + ".pdf")).read_bytes().startswith(b"%PDF-1.4\n1")
        # an A19 build keeps the old route (open access first)
        h19 = DL(runs / "a19_run", "A19")
        (h19.ws / "pdf").mkdir(parents=True)
        json.loads(h19.t_download_papers(["10.3390/y2"]))
        assert h19.oa_calls == ["10.3390/y2"]
    finally:
        pl.ROOT, pl.RUNS, runner.NUS_FETCH, runner.NUS_LOCK, pl._pdf_text, pl.USER_FETCH_DIR = old


def t7_nus_deadline(tmp):
    ws = tmp / "t7"
    (ws / "pdf").mkdir(parents=True)
    h = DL(ws, "A20")
    child = tmp / "sleeper.py"
    child.write_text("import time\ntime.sleep(120)\n", encoding="utf-8")
    cmd = tmp / "fake_fetch.cmd"
    cmd.write_text(f'@echo off\r\n"{sys.executable}" "{child}"\r\n', encoding="ascii")
    old = runner.NUS_FETCH, runner.NUS_FETCH_TIMEOUT_S, runner.NUS_LOCK
    runner.NUS_FETCH, runner.NUS_FETCH_TIMEOUT_S, runner.NUS_LOCK = str(cmd), 3, tmp / "nus.lock"
    t = time.time()
    try:
        res = json.loads(h.t_download_papers(["10.1021/slow1"]))
    finally:
        runner.NUS_FETCH, runner.NUS_FETCH_TIMEOUT_S, runner.NUS_LOCK = old
    assert time.time() - t < 60, "download_papers returned after the deadline"
    assert res[0]["status"] == "failed", res
    time.sleep(1)
    q = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"@(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object {{ $_.CommandLine -like '*{child.name}*' }}).Count"],
                       capture_output=True, text=True)
    assert q.stdout.strip() in ("0", ""), "sleeper survived: " + q.stdout


def t8_wiring():
    assert bm.FEEDBACK_AMENDMENT >= "A20"
    src = (A / "runner.py").read_text(encoding="utf-8")
    assert "a20.ESTIMATE_TOOL" in src and "a20.PROMPT" in src
    tool = a20.ESTIMATE_TOOL
    assert tool["strict"] and set(tool["parameters"]["required"]) == set(tool["parameters"]["properties"])
    assert "estimate_impact" in a19.CLOSEOUT_TOOLS
    text = (A / "a20.py").read_text(encoding="utf-8").lower()
    for word in ("ammonia", "methanol", "methanation", " ru/", "nh3", "ch3oh"):
        assert word not in text, word
    assert not a20.a20_on(types.SimpleNamespace(amendment="A19")) and a20.a20_on(types.SimpleNamespace(amendment="A20"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="a20-") as t:
        tmp = Path(t)
        t1_levels()
        print("1 grading thresholds: PASS")
        t2_program_checks(tmp)
        print("2 program checks: PASS")
        h = t3_request_critique(tmp)
        print("3 checklist review and grading: PASS")
        t4_estimate_impact(h)
        print("4 estimate_impact: PASS")
        t5_answers(h)
        print("5 answers and rejection checks: PASS")
        t6_downloads(tmp)
        print("6 downloads (user-download publishers, local copies): PASS")
        t7_nus_deadline(tmp)
        print("7 nus-fetch deadline ends the process tree: PASS")
        t8_wiring()
        print("8 wiring and generic text: PASS")
    print("A20 validation: 8/8 PASS")
