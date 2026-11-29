"""A22 post-run tool: run-to-run consistency of replicate builds of one reaction (deterministic, no LLM, read-only on
the runs).

Usage: python replicate_compare.py OUT_DIR RUN_DIR RUN_DIR [RUN_DIR ...]

The core metric is the METHOD SPREAD: every model is put on one common setting and recomputed; what is left of the
difference comes from how each run modelled the plant, not from the settings it chose.

1 Align settings by name and probe the requested median condition. If needed, reduce total key-reactant
  conversion at that condition. Publish an all-run metric only when every model realizes the same settings.
2 Reference plant of each model at its own setting and at the common setting; the change is split into one setting at a
  time (each setting moved alone from the run's value to the common value) and the interaction remainder; cost parts at
  the common setting show where the methods differ.
3 Catalyst ranking on the catalyst-dependent cost (plant cost minus the plant cost with an ideal catalyst at the same
  design, a22.ideal_cost): leading groups (within a22.TIE_DEP_REL of the best), Jaccard and Spearman between the models
  on the SAME records (pooled records of all runs) at the common setting, and on each run's own records at its own
  setting.
4 Cross-evaluation at the own settings: every model on every run's records (model vs records).
Each model is loaded in its own subprocess, harness modules before the workspace (as check_model loads it).
"""
import csv
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
EXTRA = ("basis.capacity_t_per_y", "basis.product_P_bar")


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


def setting_map(m):
    """Canonical settings -> PARAMS keys of this model (a22.canonical_map plus capacity and product pressure)."""
    import a22
    prod = (m.REACTION.get("product") or "")
    out = a22.canonical_map(m.PARAMS, prod)
    cap = [k for k in m.PARAMS if re.search(r"(^|\.)capacity_t_per_y(\.value)?$", k) and not k.startswith("capital")]
    pp = [k for k in m.PARAMS if re.fullmatch(r"basis\.product\." + re.escape(prod) + r"\.p_bar(\.value)?", k.lower())]
    if cap:
        out["basis.capacity_t_per_y"] = cap
    if pp:
        out["basis.product_P_bar"] = pp
    return out


def actual_settings(ref, reaction):
    operating = ref.get("operating") or {}
    physical = ref.get("physics") or {}
    reactor = physical.get("reactor") or {}
    product = reaction["product"]
    recovery = operating.get("product_recovery")
    balances = ref.get("balances") or {}
    raw = ((ref.get("accounting") or {}).get("agent") or {}).get("balances") or {}
    if recovery is None:
        # The product basis is one metric tonne delivered. Compute recovery from gross reactor production.
        from physics_gate import formula_mw
        inlet, outlet = reactor.get("inlet_kmol_per_t") or {}, reactor.get("outlet_kmol_per_t") or {}
        gross = (outlet.get(product, 0) - inlet.get(product, 0)) * formula_mw(product) / 1000
        if gross >= 1 - 1e-6:
            recovery = 1 / gross
    conversion = reactor.get("per_pass_conversion", operating.get("per_pass_conversion"))
    inlet, outlet = reactor.get("inlet_kmol_per_t") or {}, reactor.get("outlet_kmol_per_t") or {}
    key = reaction["key"]
    if inlet.get(key) and outlet:
        conversion = 1 - outlet.get(key, 0) / inlet[key]
    return {
        "design.reactor_T_K": reactor.get("T_K", operating.get("T_K")),
        "design.reactor_P_bar": reactor.get("P_bar", operating.get("P_bar")),
        "design.per_pass_conversion": conversion,
        "design.product_recovery": recovery,
        "basis.capacity_t_per_y": raw.get("capacity_t_per_y", balances.get("capacity_t_per_y")),
        "basis.product_P_bar": ((physical.get("boundary") or {}).get("product") or {}).get(product, {}).get("P_bar"),
    }


def mismatch(requested, actual):
    errors = []
    for key, value in requested.items():
        observed = actual.get(key)
        fraction = key in ("design.per_pass_conversion", "design.product_recovery")
        if observed is None:
            errors.append(f"{key}: requested {value:g}, actual unavailable")
        elif not math.isclose(observed, value, abs_tol=5e-5 if fraction else 1e-6, rel_tol=1e-5):
            errors.append(f"{key}: requested {value:g}, actual {observed:g}")
    return errors


def worker(model_ws, settings_json, record_dirs):
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(HERE / "tests_v3"))
    with tempfile.TemporaryDirectory(prefix="repl_") as tmp:
        result = _worker(Path(tmp) / Path(model_ws).name, model_ws, json.loads(settings_json), record_dirs)
    print("@@JSON@@" + json.dumps(result, default=str))


def _worker(ws, model_ws, request, record_dirs):
    import a23
    import a22
    import a22_replay
    shutil.copytree(model_ws, ws, ignore=shutil.ignore_patterns("pdf", "ocr", "extracted", "tool_outputs", "trace.jsonl",
                                                                 "__pycache__"))
    if not (ws / "kinetics_fit.py").exists():
        shutil.copyfile(HERE / "kinetics_fit.py", ws / "kinetics_fit.py")
    m = a23.load_build(ws)
    smap = setting_map(m)
    own = {c: m.PARAMS[ks[0]] for c, ks in smap.items()}
    base = dict(m.PARAMS)

    def apply(vals):
        m.PARAMS.clear()
        m.PARAMS.update(base)
        for c, v in vals.items():
            for k in smap.get(c, []):
                m.PARAMS[k] = v
        m._comparison_capacity_t_per_y = vals.get("basis.capacity_t_per_y")

    def plant(*, ideal=True):
        ref = m.reference()
        engineering = (ref.get("accounting") or {}).get("engineering") or {}
        if engineering.get("failures"):
            raise ValueError("; ".join(engineering["failures"][:3]))
        return dict(cost=ref["cost_usd_per_t"], parts=ref["parts"], operating=ref.get("operating"),
                    actual=actual_settings(ref, m.REACTION),
                    key_feed_t_per_t=(ref.get("balances") or {}).get("key_feed_t_per_t"),
                    energy_GJ_per_t=(ref.get("balances") or {}).get("energy_GJ_per_t"),
                    capex_usd=(ref.get("balances") or {}).get("capex_usd"), ideal=a22.ideal_cost(m, ref) if ideal else None)

    def records(dirs):
        out = {}
        for rd in dirs:
            rows = []
            for r in a22_replay.records(Path(rd)):
                try:
                    costed = m.plant_cost(r)
                    engineering = (costed.get("accounting") or {}).get("engineering") or {}
                    c = None if engineering.get("failures") else costed["cost_usd_per_t"]
                except Exception:  # noqa: BLE001
                    c = None
                rows.append(dict(paper=r["paper"], catalyst=r["catalyst"], saturated=a22.saturated(m, r), cost=c))
            out[str(rd)] = rows
        return out

    res = dict(settings_map=smap, own_settings=own, product=m.REACTION.get("product"))
    if "probes" in request:
        probes = []
        for setting in request["probes"]:
            try:
                apply(setting)
                actual = plant(ideal=False)["actual"]
                probes.append(dict(actual=actual, failures=mismatch(setting, actual)))
            except Exception as e:  # noqa: BLE001
                probes.append(dict(failures=[f"{type(e).__name__}: {str(e)[:300]}"]))
        return dict(probes=probes)
    settings = request.get("common", {})
    try:
        res["own"] = plant()
        if not settings:
            res["own_costs"] = records(record_dirs)
    except Exception as e:  # noqa: BLE001
        res["error"] = f"own setting: {type(e).__name__}: {e}"
    if settings and "error" not in res:
        common = {c: v for c, v in settings.items() if c in smap}
        res["applied"] = common
        res["single"] = {}
        for c, v in common.items():
            try:
                apply({c: v})
                res["single"][c] = plant()["cost"]
            except Exception as e:  # noqa: BLE001
                res["single"][c] = f"{type(e).__name__}: {str(e)[:150]}"
        try:
            apply(common)
            result = plant()
            errors = mismatch(settings, result["actual"])
            if errors:
                res["common_error"] = "; ".join(errors)
            else:
                res["common"] = result
                res["common_costs"] = records(record_dirs)
        except Exception as e:  # noqa: BLE001
            res["common_error"] = f"{type(e).__name__}: {str(e)[:300]}"
    return res


def _run_worker(model_ws, settings, record_dirs):
    try:
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(model_ws), json.dumps(settings),
                            *map(str, record_dirs)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=180 if "probes" in settings else 5400)
    except subprocess.TimeoutExpired as exc:
        return dict(error=f"comparison subprocess timed out after {exc.timeout:g} s")
    line = next((x for x in p.stdout.splitlines() if x.startswith("@@JSON@@")), None)
    if not line:
        return dict(error=(p.stderr or p.stdout)[-800:])
    return json.loads(line[8:])


# ------------------------------------------------------------------ ranking helpers
def _catkey(paper, c):
    return f"{paper}|{re.sub(r'[^a-z0-9]+', '', str(c).lower())}"


def best_by_catalyst(rows, ideal):
    best = {}
    for r in rows:
        if r.get("saturated") or r.get("cost") is None:
            continue
        k = _catkey(r["paper"], r["catalyst"])
        best[k] = min(r["cost"], best.get(k, math.inf))
    ideal = ideal if (ideal is not None and best and ideal < min(best.values())) else 0.0
    return {k: v - ideal for k, v in best.items()}


def leading(dep, tol):
    if not dep:
        return set()
    d0 = min(dep.values())
    return {k for k, v in dep.items() if v <= d0 * (1 + tol)}


def spearman(a, b):
    if len(a) < 3 or len(set(a)) < 2 or len(set(b)) < 2:
        return None
    from scipy.stats import spearmanr
    return round(float(spearmanr(a, b).statistic), 3)


def agreement(deps, tol):
    names = list(deps)
    lead = {n: leading(d, tol) for n, d in deps.items()}
    pairs = {}
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            x, y = names[a], names[b]
            common = sorted(set(deps[x]) & set(deps[y]))
            u = lead[x] | lead[y]
            topk = {}
            for k in (5, 10):
                tx = set(sorted(common, key=lambda c: deps[x][c])[:k])
                ty = set(sorted(common, key=lambda c: deps[y][c])[:k])
                topk[f"top{k}_overlap"] = round(len(tx & ty) / k, 2) if len(common) >= k else None
            pairs[f"{x} vs {y}"] = dict(common_catalysts=len(common), **topk,
                                        spearman=spearman([deps[x][k] for k in common], [deps[y][k] for k in common]),
                                        leading_jaccard=round(len(lead[x] & lead[y]) / len(u), 3) if u else None,
                                        leading_sizes=[len(lead[x]), len(lead[y])])
    return dict(leading={n: dict(size=len(v), of=len(deps[n]), members=sorted(v)[:15]) for n, v in lead.items()}, pairs=pairs)


def energy_by_role(ws):
    out = {}
    for r in _csv(Path(ws) / "energy_ledger.csv"):
        try:
            role = r.get("boundary_role") or "?"
            out[role] = out.get(role, 0) + float(r.get("purchased_energy_GJ_per_t") or 0)
        except ValueError:
            pass
    return {k: round(v, 4) for k, v in out.items()}


def _spread(vals):
    if len(vals) < 2 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in vals):
        return None
    mean = sum(vals) / len(vals)
    return dict(min=round(min(vals), 2), max=round(max(vals), 2), range=round(max(vals) - min(vals), 2),
                range_pct_of_mean=round(100 * (max(vals) - min(vals)) / mean, 2) if abs(mean) > 1e-12 else None)


# ------------------------------------------------------------------ compare
def probe_settings(runs, first, nominal):
    """Filter a bounded set using each model's actual outputs, including silent conversion caps."""
    key = "design.per_pass_conversion"
    x = nominal[key]
    own = [d["own"]["actual"][key] for d in first.values() if d["own"]["actual"].get(key) is not None]
    candidates = [dict(nominal, **{key: v}) for v in sorted(
        {x, *(x * f for f in (.95, .9, .8, .7, .6, .5, .4, .25, .1)), *[v for v in own if 0 < v < x]},
        reverse=True)]
    probes = {r.name: _run_worker(r, {"probes": candidates}, ()) for r in runs}
    trials = []
    for i, settings in enumerate(candidates):
        results = {}
        for name, doc in probes.items():
            if "error" in doc:
                results[name] = {"failures": [doc["error"]]}
            else:
                results[name] = doc["probes"][i]
        trials.append(dict(requested=settings, runs=results))
        if all(not result["failures"] for result in results.values()):
            return settings, trials
    return {}, trials


def compare(out_dir, runs):
    sys.path.insert(0, str(HERE))
    import a22
    runs = [Path(r) for r in runs]
    names = [r.name for r in runs]
    first = {r.name: _run_worker(r, {}, runs) for r in runs}
    ok = [n for n in names if "error" not in first[n]]
    if len(set(names)) != len(names):
        raise ValueError("run directories must have distinct names")
    keys = {*a22.CANON, "basis.capacity_t_per_y"}
    if any("basis.product_P_bar" in first[n]["own_settings"] for n in ok):
        keys.add("basis.product_P_bar")
    nominal, coverage = {}, {}
    exclusions = {n: [first[n]["error"]] for n in names if n not in ok}
    for c in sorted(keys):
        coverage[c] = [n for n in ok if c in first[n]["own_settings"]]
        for n in ok:
            if n not in coverage[c]:
                exclusions.setdefault(n, []).append(c + ": model parameter unmapped")
        if len(coverage[c]) == len(names):
            nominal[c] = median(float(first[n]["own_settings"][c]) for n in names)
    common, trials = probe_settings(runs, first, nominal) if not exclusions and len(names) > 1 else ({}, [])
    second = {r.name: _run_worker(r, {"common": common}, runs) for r in runs} if common else {}
    doc = dict(runs=names, requested_median=nominal, common_setting=common, mapped_in=coverage,
               common_probes=trials, comparison_exclusions=exclusions, tie_dep_rel=a22.TIE_DEP_REL, per_run={},
               errors={n: first[n]["error"] for n in names if "error" in first[n]})
    for n in ok:
        w = second.get(n, {})
        own, com = first[n]["own"], w.get("common") or {}
        single = {c: (v - own["cost"]) if isinstance(v, (int, float)) else v for c, v in (w.get("single") or {}).items()}
        num = [v for v in single.values() if isinstance(v, (int, float))]
        if w.get("error") or w.get("common_error"):
            exclusions.setdefault(n, []).append(w.get("common_error") or w["error"])
        elif not common and trials:
            failures = [msg for trial_result in trials for msg in trial_result["runs"][n]["failures"]]
            if failures:
                exclusions[n] = list(dict.fromkeys(failures))
        doc["per_run"][n] = dict(
            settings_map=first[n]["settings_map"], own_settings=first[n]["own_settings"], own=own, common=com,
            common_error=w.get("common_error"), delta_by_setting=single,
            interaction=(com["cost"] - own["cost"] - sum(num)) if com and len(num) == len(common) else None,
            energy_by_role=energy_by_role(Path([r for r in runs if r.name == n][0])))
    n_common = sum(bool(d["common"]) for d in doc["per_run"].values())
    complete = n_common == len(names) and n_common > 1
    doc["comparison_coverage"] = dict(requested=len(names), own=len(ok), common=n_common, complete=complete)
    doc["reference_spread"] = dict(own=_spread([doc["per_run"][n]["own"].get("cost") for n in ok]),
                                   common_setting=_spread([d["common"].get("cost") for d in doc["per_run"].values()])
                                   if complete else None)
    parts = sorted({p for n in ok for p in ((doc["per_run"][n]["common"] or {}).get("parts") or {})})
    doc["parts_spread_at_common"] = {p: _spread([((doc["per_run"][n]["common"] or {}).get("parts") or {}).get(p) for n in ok])
                                     for p in parts} if complete else {}
    doc["ideal_spread_at_common"] = _spread([d["common"].get("ideal") for d in doc["per_run"].values()]) if complete else None
    # ranking on the catalyst-dependent cost
    pooled = lambda w, key: [x for rd in runs for x in (w.get(key) or {}).get(str(rd), [])]   # noqa: E731
    same = {n: best_by_catalyst(pooled(second[n], "common_costs"), second[n]["common"]["ideal"]) for n in names} if complete else {}
    if same:
        shared = set.intersection(*(set(v) for v in same.values()))
        same = {n: {k: v for k, v in costs.items() if k in shared} for n, costs in same.items()}
    own_rec = {r.name: best_by_catalyst(first[r.name]["own_costs"].get(str(r), []), first[r.name]["own"]["ideal"])
               for r in runs if r.name in ok}
    doc["ranking_common_setting_same_records"] = agreement(same, a22.TIE_DEP_REL)
    doc["ranking_own_setting_own_records"] = agreement(own_rec, a22.TIE_DEP_REL)
    doc["cross_own_setting"] = {}
    for i in ok:
        doc["cross_own_setting"][i] = {}
        for rd in runs:
            cs = sorted(x["cost"] for x in (first[i].get("own_costs") or {}).get(str(rd), [])
                        if x["cost"] is not None and not x["saturated"])
            doc["cross_own_setting"][i][rd.name] = round(cs[len(cs) // 2], 2) if cs else None
    import a22_select
    doc["selection_overlap"] = a22_select.overlap(runs)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "replicates.json").write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    (out_dir / "replicates.md").write_text(markdown(doc), encoding="utf-8")
    return doc


def _f(x, n=2):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.{n}f}"
    return str(x)


def markdown(doc):
    names = list(doc["per_run"])
    R = doc["per_run"]
    L = ["# Run-to-run consistency (A22 replicate_compare.py)", ""]
    so, sc = doc["reference_spread"]["own"] or {}, doc["reference_spread"]["common_setting"] or {}
    coverage = doc["comparison_coverage"]
    total = coverage["requested"]
    if coverage["complete"]:
        L += [f"**Conditional method spread across {total}/{total} models: {_f(sc.get('range'))} USD/t "
              f"({_f(sc.get('range_pct_of_mean'))}% of the mean).**"]
    else:
        L += [f"**Common-setting spread unavailable ({coverage['common']}/{total} models verified at one setting).**"]
    L += [f"Own settings ({coverage['own']}/{total} models): {_f(so.get('range'))} USD/t, "
          f"{_f(so.get('range_pct_of_mean'))}%.",
          "The harmonized settings are operating and scale inputs. Models retain their own process, catalyst and costing assumptions.", ""]
    if doc["comparison_exclusions"]:
        L += ["## Comparison coverage", ""]
        for name, reasons in doc["comparison_exclusions"].items():
            L += [f"- {name}: {reason}" for reason in dict.fromkeys(reasons)]
        L.append("")
    trials = doc["common_probes"]
    if len(trials) > 1:
        L += ["## Common conversion search", "",
              "Trials varied total conversion of the key reactant at the requested median of the other settings.", ""]
        for trial in trials:
            x = trial["requested"]["design.per_pass_conversion"]
            count = sum(not r["failures"] for r in trial["runs"].values())
            L.append(f"- Requested {x:.5g}: {count}/{total} models matched")
            if trial is trials[0]:
                for name, result in trial["runs"].items():
                    if result["failures"]:
                        L.append(f"  - {name}: {'; '.join(result['failures'])}")
        L.append("")
    L += ["## Automatic split of the difference", ""]
    moves = []
    for n in names:
        for c, v in R[n]["delta_by_setting"].items():
            if isinstance(v, (int, float)) and abs(v) >= 1.0:
                moves.append((abs(v), f"{n}: {c} {R[n]['own_settings'].get(c)} -> {doc['common_setting'].get(c)} moves its "
                                       f"reference by {v:+.1f} USD/t"))
    L += ["Settings (own -> common; the largest moves):"] + [f"- {t}" for _, t in sorted(moves, reverse=True)[:6]] + [""]
    ps = sorted(((v or {}).get("range") or 0, p) for p, v in doc["parts_spread_at_common"].items())[::-1]
    L += ["Method (spread of each cost part with all models on the common setting):"]
    for rng, p in ps:
        if rng >= 1.0:
            vals = {n: ((R[n]["common"] or {}).get("parts") or {}).get(p) for n in names}
            hi = max(vals, key=lambda k: vals[k] if isinstance(vals[k], (int, float)) else -1e300)
            lo = min(vals, key=lambda k: vals[k] if isinstance(vals[k], (int, float)) else 1e300)
            L.append(f"- {p}: {rng:.1f} USD/t ({hi} {_f(vals[hi])}, {lo} {_f(vals[lo])})")
    L.append("")
    L += ["## Requested and actual common setting", "", "| setting | median request | tested request | "
          + " | ".join(names) + " |", "|---|---|---|" + "---|" * len(names)]
    for c in doc["mapped_in"]:
        L.append(f"| {c} | {_f(doc['requested_median'].get(c), 5)} | {_f(doc['common_setting'].get(c), 5)} | "
                 + " | ".join(_f(((R[n]["common"] or {}).get("actual") or {}).get(c), 5) for n in names) + " |")
    if coverage["complete"]:
        L += ["", "## Reference cost from own to common settings", "",
              "| run | own | " + " | ".join(doc["common_setting"]) + " | interaction | common |",
              "|---|---|" + "---|" * (len(doc["common_setting"]) + 2)]
        for n in names:
            d = R[n]
            L.append(f"| {n} | {_f(d['own'].get('cost'))} | " + " | ".join(
                _f(d["delta_by_setting"].get(c)) for c in doc["common_setting"])
                + f" | {_f(d['interaction'])} | {_f(d['common'].get('cost'))} |")
        parts = list(doc["parts_spread_at_common"])
        L += ["", "## Cost parts at the common setting", "",
              "| run | " + " | ".join(parts) + " | ideal-catalyst plant | key feed t/t | energy GJ/t |",
              "|---|" + "---|" * (len(parts) + 3)]
        for n in names:
            c = R[n]["common"]
            L.append(f"| {n} | " + " | ".join(_f((c.get("parts") or {}).get(p)) for p in parts)
                     + f" | {_f(c.get('ideal'))} | {_f(c.get('key_feed_t_per_t'), 4)} | {_f(c.get('energy_GJ_per_t'), 3)} |")
        L.append("| range | " + " | ".join(_f((doc["parts_spread_at_common"][p] or {}).get("range")) for p in parts)
                 + f" | {_f((doc['ideal_spread_at_common'] or {}).get('range'))} | | |")
    L += ["", "Purchased energy by boundary role at the own setting (GJ/t):"]
    for n in names:
        L.append(f"- {n}: {json.dumps(R[n]['energy_by_role'])}")
    for title, key in (("Catalyst ranking at the common setting, same (pooled) records", "ranking_common_setting_same_records"),
                       ("Catalyst ranking at the own setting, own records", "ranking_own_setting_own_records")):
        a = doc[key]
        if not a["leading"]:
            continue
        L += ["", f"## {title} (catalyst-dependent cost, leading group within {100 * doc['tie_dep_rel']:.0f} %)", ""]
        L += [f"- {n}: leading group {v['size']} of {v['of']}" for n, v in a["leading"].items()]
        L += ["", "| pair | common catalysts | Spearman | top-5 overlap | top-10 overlap | leading Jaccard | leading sizes |",
              "|---|---|---|---|---|---|---|"]
        L += [f"| {k} | {v['common_catalysts']} | {_f(v['spearman'], 3)} | {_f(v.get('top5_overlap'))} | "
              f"{_f(v.get('top10_overlap'))} | {_f(v['leading_jaccard'], 3)} | {v['leading_sizes']} |"
              for k, v in a["pairs"].items()]
    so2 = doc.get("selection_overlap") or {}
    if so2:
        L += ["", "## Literature selection: overlap between builds", "",
              "Which papers a build finds decides which catalysts it can compare; the plant model decides what each one "
              "costs. The two are separated here: the cross-evaluation below costs every model on every build's records "
              "(a flat row = the records do not move that model's plant), and the ranking above on the same pooled "
              "records shows how far the models agree when they see the same catalysts. A22 builds of one reaction "
              "share one literature pool and one screening decision per paper (a22_select.py), so later builds start from "
              "what earlier builds found.", "",
              "| pair | papers | common papers | paper Jaccard | common catalysts | catalyst Jaccard |", "|---|---|---|---|---|---|"]
        L += [f"| {k} | {v['papers']} | {v['common_papers']} | {v['paper_jaccard']} | {v['common_catalysts']} | "
              f"{v['catalyst_jaccard']} |" for k, v in so2.items()]
    L += ["", "## Cross-evaluation at the own settings: median record cost, model (row) on records (column)", "",
          "| model \\ records | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for i, row in doc["cross_own_setting"].items():
        L.append(f"| {i} | " + " | ".join(_f(row.get(j)) for j in names) + " |")
    if doc.get("errors"):
        L += ["", "Errors: " + json.dumps(doc["errors"])]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        compare(sys.argv[1], sys.argv[2:])
