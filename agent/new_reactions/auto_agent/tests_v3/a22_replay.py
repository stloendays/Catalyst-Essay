"""A22 replay on copies of finished workspaces (no LLM, no writes to the originals).

Usage: python tests_v3/a22_replay.py RUN_DIR [RUN_DIR ...] [--card nh3dec]
Copies each workspace to a temporary folder, loads its model the way check_model does (reference() first), rebuilds the
usable records from records.csv and runs the A22 checks and the near-tie ranking. Prints one JSON object per run.
"""
import argparse
import csv
import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import registry, interfaces, unitops_equipment  # noqa: E401,E402,F401  harness modules before any workspace
import a22  # noqa: E402


def records(ws):
    out = []
    with open(ws / "records.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r.get("usable") != "True":
                continue
            f = lambda k: float(r[k]) if r.get(k) not in (None, "") else None   # noqa: E731
            out.append(dict(paper=r["paper"], idx=int(r["idx"]), catalyst=r["catalyst"], T_K=f("T_K"), P_bar=f("P_bar"),
                            X=f("X"), S=f("S"), r=f("r"), y_key=f("y_key"), y_cofeed=f("y_h2"), t_cycle_h=f("t_cycle_h"),
                            components=json.loads(r["elements"] or "[]"), location=r.get("location"), page=r.get("page")))
    return out


class H:
    amendment = "A22"

    def __init__(self, ws):
        self.ws = ws


def replay(src, card=None):
    tmp = Path(tempfile.mkdtemp(prefix="a22_"))
    ws = tmp / src.name
    shutil.copytree(src, ws, ignore=shutil.ignore_patterns("pdf", "ocr", "extracted", "tool_outputs", "trace.jsonl", "__pycache__"))
    shutil.copyfile(HERE / "kinetics_fit.py", ws / "kinetics_fit.py")
    if card:
        shutil.copyfile(HERE / "task_cards" / f"{card}.json", ws / a22.CARD_FILE)
    for k in [k for k in sys.modules if k in ("model",) or (Path(getattr(sys.modules[k], "__file__", "") or "").parent == ws)]:
        del sys.modules[k]
    for k in list(sys.modules):
        f = getattr(sys.modules[k], "__file__", None) or ""
        if "agent_runs" in f or "a22_" in f:
            del sys.modules[k]
    sys.path.insert(0, str(ws))
    try:
        spec = importlib.util.spec_from_file_location("model", ws / "model.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules["model"] = m
        spec.loader.exec_module(m)
        a22.wrap_model(m, ws)   # A22: fixed capital program
        ref = m.reference()
        recs = records(ws)
        res = dict(run=src.name, reference_cost=round(ref["cost_usd_per_t"], 2), n_records=len(recs))
        res["failures"] = a22.check(H(ws), m, ref, recs)
        import pandas as pd
        rows = []
        for r in recs:
            try:
                o = m.plant_cost(r)
                rows.append(dict(r, cost=o["cost_usd_per_t"], **{"part_" + k: v for k, v in o["parts"].items()}))
            except Exception:  # noqa: BLE001
                pass
        rk = a22.ranking(m, pd.DataFrame(rows), ref)
        res["ranking"] = {k: rk.get(k) for k in ("n_costed", "n_saturated", "n_catalysts", "cheapest_cost",
                                                 "leading_group_size", "reference_catalyst_share",
                                                 "spread_best_to_median_pct")}
        res["leading"] = [g["catalyst"] for g in rk.get("leading_group", [])][:8]
        return res
    finally:
        sys.path.remove(str(ws))
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--card")
    a = ap.parse_args()
    for r in a.runs:
        try:
            print(json.dumps(replay(Path(r), a.card), default=str, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            print(json.dumps(dict(run=Path(r).name, error=f"{type(e).__name__}: {e}")))
