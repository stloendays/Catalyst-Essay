"""Offline run of the A22 cost metrics and report figures on a copy of a finished workspace (no LLM, originals
untouched). Usage: python tests_v3/a22_metrics_replay.py RUN_DIR OUT_DIR
Writes OUT_DIR/<run>/fig_*.png, a22_catalysts.csv, metrics.json and report_section.md."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A / "tests_v3"))
import registry, interfaces, unitops_equipment  # noqa: E401,E402,F401  harness modules before the workspace
import a22  # noqa: E402
import a22_metrics  # noqa: E402
import a22_replay  # noqa: E402


def main(src, out):
    src, out = Path(src), Path(out) / Path(src).name
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out, ignore=shutil.ignore_patterns("pdf", "ocr", "extracted", "tool_outputs", "trace.jsonl",
                                                             "__pycache__"))
    sys.path.insert(0, str(out))
    spec = importlib.util.spec_from_file_location("model", out / "model.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["model"] = m
    spec.loader.exec_module(m)
    a22.wrap_model(m, out)   # A22: fixed capital program
    import pandas as pd
    ref = m.reference()
    recs = a22_replay.records(out)
    rows = []
    for r in recs:
        try:
            o = m.plant_cost(r)
            rows.append(dict(r, cost=o["cost_usd_per_t"], **{"part_" + k: v for k, v in o["parts"].items()}))
        except Exception:  # noqa: BLE001
            pass
    df = pd.DataFrame(rows)
    rk = a22.ranking(m, df, ref)
    mt, table = a22_metrics.analyse(m, df, ref, recs, rk)
    pd.DataFrame(table).to_csv(out / "a22_catalysts.csv", index=False)
    parts = lambda row: {k[5:]: float(v) for k, v in row.items() if k.startswith("part_")}   # noqa: E731
    pick = lambda t: df[(df.paper == t["paper"]) & (df.idx == t["idx"])].iloc[0]   # noqa: E731
    mt["figures"] = a22_metrics.figures(out, ref, rk, table, (a22.ideal_plant(m, ref, a22.ideal_candidates(m, df)) or {}).get("parts"),
                                        parts(pick(table[len(table) // 2]).to_dict()), parts(pick(table[0]).to_dict()), metrics=mt)
    an = json.loads((out / "analysis.json").read_text(encoding="utf-8")) if (out / "analysis.json").exists() else {}
    an.update(a22_ranking=rk, a22_metrics=mt)
    (out / "analysis.json").write_text(json.dumps(an, indent=1, default=str), encoding="utf-8")
    (out / "metrics.json").write_text(json.dumps(mt, indent=1, default=str), encoding="utf-8")
    sec = a22.report_lines(out) + a22_metrics.report_lines(out)
    (out / "report_section.md").write_text("\n".join(sec), encoding="utf-8")
    print("\n".join(sec))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
