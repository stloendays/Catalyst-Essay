"""A22 post-run tool: compare replicate builds of one reaction (deterministic, no LLM, read-only on the runs).

Usage: python replicate_compare.py OUT_DIR RUN_DIR RUN_DIR [RUN_DIR ...]

Writes OUT_DIR/replicates.json and OUT_DIR/replicates.md:
1 reference plant of each run: cost and its parts, key feed per t, purchased energy by boundary role, capital, the task
  card fields and the design variables (sources.csv type=design) the run chose;
2 cross-evaluation: every model on every run's usable records (plant_cost is one contract for all runs), so a
  difference splits into model (same records, other model) and records (same model, other records);
3 ranking agreement: leading groups (catalysts within a22.TIE_REL of the cheapest, records near equilibrium apart), their
  overlap (Jaccard), and the Spearman rank correlation of the catalysts both runs costed.
Each model is loaded in its own subprocess, the way check_model loads it (reference() first).
"""
import csv
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _csv(p):
    try:
        with open(p, encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except OSError:
        return []


# ------------------------------------------------------------------ worker (one model, several record sets)
def worker(model_ws, record_dirs):
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(HERE / "tests_v3"))
    import importlib.util
    import a22
    import a22_replay
    tmp = Path(tempfile.mkdtemp(prefix="repl_"))
    ws = tmp / Path(model_ws).name
    shutil.copytree(model_ws, ws, ignore=shutil.ignore_patterns("pdf", "ocr", "extracted", "tool_outputs", "trace.jsonl",
                                                                 "__pycache__"))
    if not (ws / "kinetics_fit.py").exists():
        shutil.copyfile(HERE / "kinetics_fit.py", ws / "kinetics_fit.py")
    sys.path.insert(0, str(ws))
    spec = importlib.util.spec_from_file_location("model", ws / "model.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["model"] = m
    spec.loader.exec_module(m)
    ref = m.reference()
    out = dict(reference=dict(cost=ref["cost_usd_per_t"], parts=ref["parts"], operating=ref.get("operating"),
                              key_feed_t_per_t=(ref.get("balances") or {}).get("key_feed_t_per_t"),
                              energy_GJ_per_t=(ref.get("balances") or {}).get("energy_GJ_per_t"),
                              capex_usd=(ref.get("balances") or {}).get("capex_usd")), costs={})
    for rd in record_dirs:
        rows = []
        for r in a22_replay.records(Path(rd)):
            try:
                c = m.plant_cost(r)["cost_usd_per_t"]
            except Exception:  # noqa: BLE001
                c = None
            rows.append(dict(paper=r["paper"], catalyst=r["catalyst"], T_K=r["T_K"], X=r["X"],
                             saturated=a22.saturated(m, r), cost=c))
        out["costs"][str(rd)] = rows
    shutil.rmtree(tmp, ignore_errors=True)
    print("@@JSON@@" + json.dumps(out, default=str))


def _run_worker(model_ws, record_dirs):
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(model_ws), *map(str, record_dirs)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3000)
    line = next((x for x in p.stdout.splitlines() if x.startswith("@@JSON@@")), None)
    if not line:
        return dict(error=(p.stderr or p.stdout)[-800:])
    return json.loads(line[8:])


# ------------------------------------------------------------------ summaries
def _catkey(paper, c):
    import re
    return f"{paper}|{re.sub(r'[^a-z0-9]+', '', str(c).lower())}"


def best_by_catalyst(rows):
    best = {}
    for r in rows:
        if r.get("saturated") or r.get("cost") is None:
            continue
        k = _catkey(r["paper"], r["catalyst"])
        best[k] = min(r["cost"], best.get(k, math.inf))
    return best


def leading(best, tol):
    if not best:
        return set()
    c0 = min(best.values())
    return {k for k, v in best.items() if v <= c0 * (1 + tol)}


def spearman(a, b):
    n = len(a)
    if n < 3:
        return None
    ra = {v: i for i, v in enumerate(sorted(range(n), key=lambda i: a[i]))}
    rb = {v: i for i, v in enumerate(sorted(range(n), key=lambda i: b[i]))}
    d2 = sum((ra[i] - rb[i]) ** 2 for i in range(n))
    return 1 - 6 * d2 / (n * (n * n - 1))


def energy_by_role(ws):
    out = {}
    for r in _csv(Path(ws) / "energy_ledger.csv"):
        try:
            out[r.get("boundary_role") or "?"] = out.get(r.get("boundary_role") or "?", 0) + float(r.get("purchased_energy_GJ_per_t") or 0)
        except ValueError:
            pass
    return {k: round(v, 4) for k, v in out.items()}


def design_choices(ws):
    return {r["parameter"]: r.get("value") for r in _csv(Path(ws) / "sources.csv")
            if (r.get("type") or "").strip().lower() in ("design", "design_int")}


def compare(out_dir, runs):
    sys.path.insert(0, str(HERE))
    import a22
    runs = [Path(r) for r in runs]
    names = [r.name for r in runs]
    W = {r.name: _run_worker(r, runs) for r in runs}
    doc = dict(runs=names, tie_rel=a22.TIE_REL, reference={}, cross={}, ranking={})
    for r in runs:
        w = W[r.name]
        if "error" in w:
            doc["reference"][r.name] = dict(error=w["error"])
            continue
        doc["reference"][r.name] = dict(**w["reference"], energy_by_role=energy_by_role(r), design=design_choices(r),
                                        task_card=_json(r / "task_card.json"),
                                        capacity=((_json(r / "basis.json", {}) or {}).get("capacity_t_per_y") or {}).get("value"))
    # cross-evaluation: median and min record cost of model i on records j
    for i in names:
        if "error" in W[i]:
            continue
        doc["cross"][i] = {}
        for j, rj in zip(names, runs):
            costs = [x["cost"] for x in W[i]["costs"][str(rj)] if x["cost"] is not None and not x["saturated"]]
            costs.sort()
            doc["cross"][i][j] = dict(n=len(costs), min=round(costs[0], 3) if costs else None,
                                      median=round(costs[len(costs) // 2], 3) if costs else None)
    # ranking agreement on each run's own records and on the pooled records under each model
    best = {i: best_by_catalyst(W[i]["costs"][str(r)]) for i, r in zip(names, runs) if "error" not in W[i]}
    lead = {i: leading(b, a22.TIE_REL) for i, b in best.items()}
    pair = {}
    ok = list(best)
    for a in range(len(ok)):
        for b in range(a + 1, len(ok)):
            x, y = ok[a], ok[b]
            common = sorted(set(best[x]) & set(best[y]))
            jac = (len(lead[x] & lead[y]) / len(lead[x] | lead[y])) if (lead[x] | lead[y]) else None
            pair[f"{x} vs {y}"] = dict(common_catalysts=len(common),
                                       spearman_common=round(spearman([best[x][k] for k in common], [best[y][k] for k in common]), 3)
                                       if len(common) >= 3 else None,
                                       leading_jaccard=round(jac, 3) if jac is not None else None,
                                       leading_sizes=[len(lead[x]), len(lead[y])],
                                       leading_overlap=sorted(lead[x] & lead[y])[:20])
    doc["ranking"] = dict(own_records={i: dict(n_catalysts=len(best[i]), leading_size=len(lead[i]),
                                               leading=sorted(lead[i])[:20]) for i in best}, pairs=pair)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "replicates.json").write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    (out_dir / "replicates.md").write_text(markdown(doc), encoding="utf-8")
    return doc


def _f(x, n=2):
    return "—" if x is None else (f"{x:.{n}f}" if isinstance(x, float) else str(x))


def markdown(doc):
    L = ["# Replicate comparison (A22 replicate_compare.py)", ""]
    names = doc["runs"]
    parts = sorted({k for v in doc["reference"].values() for k in (v.get("parts") or {})})
    L += ["## Reference plant", "", "| run | cost | " + " | ".join(parts) + " | key feed t/t | energy GJ/t | capacity |",
          "|---|" + "---|" * (len(parts) + 4)]
    for n in names:
        v = doc["reference"].get(n, {})
        L.append(f"| {n} | {_f(v.get('cost'))} | " + " | ".join(_f((v.get('parts') or {}).get(p)) for p in parts)
                 + f" | {_f(v.get('key_feed_t_per_t'), 4)} | {_f(v.get('energy_GJ_per_t'), 3)} | {_f(v.get('capacity'))} |")
    L += ["", "Purchased energy by boundary role (GJ/t): "]
    for n in names:
        L.append(f"- {n}: {json.dumps(doc['reference'].get(n, {}).get('energy_by_role'))}")
    L += ["", "Design variables chosen (sources.csv type=design):"]
    for n in names:
        L.append(f"- {n}: {json.dumps(doc['reference'].get(n, {}).get('design'))}")
    L += ["", "## Cross-evaluation: median record cost, model (row) on records (column)", "",
          "| model \\ records | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for i in names:
        row = doc["cross"].get(i)
        if row:
            L.append(f"| {i} | " + " | ".join(_f(row[j]["median"]) for j in names) + " |")
    L += ["", "A row that stays flat across columns: the records do not move that model; a column that changes down the "
          "rows: the models disagree on the same records.", "", "## Ranking agreement", ""]
    for n, v in doc["ranking"]["own_records"].items():
        L.append(f"- {n}: {v['n_catalysts']} catalysts, leading group {v['leading_size']}")
    L += ["", "| pair | common catalysts | Spearman (common) | leading Jaccard | leading sizes |", "|---|---|---|---|---|"]
    for k, v in doc["ranking"]["pairs"].items():
        L.append(f"| {k} | {v['common_catalysts']} | {_f(v['spearman_common'], 3)} | {_f(v['leading_jaccard'], 3)} | "
                 f"{v['leading_sizes']} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3:])
    else:
        compare(sys.argv[1], sys.argv[2:])
