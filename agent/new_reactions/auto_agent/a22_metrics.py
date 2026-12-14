"""A22 fixed analysis programs (user 2026-11-27): three named cost metrics instead of one word "attribution", the
per-catalyst table behind the ranking figures, and the two report figures. Generic: no reaction, catalyst or plant
names. Called by run_analysis for builds stamped A22; deterministic, no LLM.

Property groups of a record (the plant_cost contract): selectivity (S); activity = the measured rate with its
measurement conditions (X, r, y_key, y_cofeed, P_bar, T_K: a rate means nothing without the temperature it was measured
at, so they are never swapped apart); stability (t_cycle_h); metal (components). A swapped catalyst whose plant cost is
not finite or above OUT_OF_RANGE x the reference lies outside the model's range: such records are left out of the
variance attribution and a counterfactual that needs one is reported as not decomposable.

1 Variance attribution (share of the spread of the record costs). For every usable record and every group k, the
  reference catalyst with only group k taken from the record is costed: c_k(record). Share_k = Var(c_k) / Var(c), c the
  record's own cost, over the records not near equilibrium; interaction = 1 - sum_k share_k (negative when groups offset
  each other). It answers: which property makes the literature catalysts cost different from each other.
2 One-factor perturbation (USD/t). The reference catalyst with one property moved by a fixed step: selectivity +0.01,
  activity (rate) x2, lab temperature +10 K, catalyst life x2 (when a life is given). It answers: what one step of a
  property is worth at the reference plant.
3 Counterfactual contribution (USD/t). The cost difference between a catalyst (the cheapest one, and the median one)
  and the reference catalyst, split over the four groups by the Shapley value (all 16 subsets: each group's average
  marginal effect over the orders in which the groups are swapped). The parts add up exactly to the difference.
  It answers: why this catalyst is cheaper or dearer than the reference.
"""
import itertools
import json
import math
from pathlib import Path

GROUPS = {"selectivity": ("S",), "activity": ("X", "r", "y_key", "y_cofeed", "P_bar", "T_K"),
          "stability": ("t_cycle_h",), "metal": ("components",)}
OUT_OF_RANGE = 100.0
STEP_GROUP = {"selectivity +0.01": "selectivity", "activity (rate) x2": "activity",
              "same rate measured 10 K hotter": "activity", "catalyst life x2": "stability"}


def active(disabled=()):
    """Property groups in use (A36: the task card can switch some off)."""
    return [g for g in GROUPS if g not in set(disabled)]
STEPS = {"selectivity +0.01": lambda b: dict(b, S=min(1.0, float(b["S"]) + 0.01)),
         "activity (rate) x2": lambda b: dict(b, r=float(b["r"]) * 2),
         "same rate measured 10 K hotter": lambda b: dict(b, T_K=float(b["T_K"]) + 10.0),
         "catalyst life x2": lambda b: dict(b, t_cycle_h=float(b["t_cycle_h"]) * 2) if b.get("t_cycle_h") else None}
DEFINITIONS = {
    "variance_attribution": "share of the spread (variance) of the costs of the usable records explained by each property "
                            "group alone (reference catalyst with only that group from the record); the remainder is the "
                            "interaction between groups",
    "one_factor_perturbation": "change of the reference cost (USD/t) when one property of the reference catalyst moves by a "
                               "fixed step (selectivity +0.01, rate x2, the same rate measured 10 K hotter, life x2)",
    "counterfactual_contribution": "Shapley split (USD/t) of the cost difference between a catalyst and the reference "
                                   "catalyst over the four property groups (selectivity, activity with its measurement "
                                   "conditions, stability, metal); the parts add up to the difference"}


# A36.2: fields that travel with a group when a property is swapped (absent from older records)
GROUP_EXTRA = {"selectivity": ("S_by",), "stability": ("kd_h", "kd_order")}


def _swap(base, rec, groups):
    x = dict(base)
    for g in groups:
        for k in GROUPS[g] + GROUP_EXTRA.get(g, ()):
            if k in rec:
                x[k] = rec[k]
    return x


def _cost(m, rec):
    try:
        out = m.plant_cost(rec)
        if getattr(m, "_a25_accounting", False):
            from a25 import engineering_costed
            engineering_costed(out)
        v = float(out["cost_usd_per_t"])
        return v if math.isfinite(v) else None
    except Exception:  # noqa: BLE001
        return None


def _var(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)


def _in_range(c, c_ref):
    return c is not None and c_ref and 0 < c <= OUT_OF_RANGE * c_ref


def variance_attribution(m, base, recs, max_records=150, disabled=()):
    use = recs[:max_records]
    c_ref = _cost(m, base)
    own = [_cost(m, r) for r in use]
    groups = active(disabled)
    swaps = {g: [_cost(m, _swap(base, r, [g])) for r in use] for g in groups}
    keep = [i for i, c in enumerate(own) if _in_range(c, c_ref) and all(_in_range(swaps[g][i], c_ref) for g in groups)]
    v_tot = _var([own[i] for i in keep])
    out = {g: ((_var([swaps[g][i] for i in keep]) / v_tot) if v_tot > 0 else 0.0) for g in groups}
    pairs = {}
    if v_tot > 0:                              # second order: what a pair explains beyond its two groups
        for g, h in itertools.combinations(groups, 2):
            cgh = [_cost(m, _swap(base, use[i], [g, h])) for i in keep]
            if all(_in_range(c, c_ref) for c in cgh):
                pairs[f"{g} x {h}"] = round(_var(cgh) / v_tot - out[g] - out[h], 4)
    return dict(shares={g: round(v, 4) for g, v in out.items()}, pair_interactions=pairs,
                interaction=round(1.0 - sum(out.values()), 4) if v_tot > 0 else None,
                n_records=len(keep), n_out_of_range=len(use) - len(keep), cost_sd_usd_per_t=round(math.sqrt(v_tot), 3))


def one_factor(m, base, disabled=()):
    c0 = _cost(m, base)
    out = {}
    for name, step in STEPS.items():
        if STEP_GROUP[name] in disabled:
            continue
        x = step(base)
        c = _cost(m, x) if x is not None else None
        out[name] = round(c - c0, 4) if (c is not None and c0 is not None) else None
    return dict(reference_cost=c0, changes_usd_per_t=out)


def counterfactual(m, base, rec, disabled=()):
    names = active(disabled)
    cache = {}

    def c(sub):
        key = tuple(sorted(sub))
        if key not in cache:
            cache[key] = _cost(m, _swap(base, rec, key))
        return cache[key]
    n = len(names)
    phi = {}
    for g in names:
        tot = 0.0
        others = [x for x in names if x != g]
        for k in range(n):
            w = math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n)
            for sub in itertools.combinations(others, k):
                a, b = c(sub + (g,)), c(sub)
                if not (_in_range(a, c(())) and _in_range(b, c(()))):
                    return dict(catalyst=rec.get("catalyst"), paper=rec.get("paper"),
                                error="not decomposable: a partly swapped catalyst lies outside the model's range "
                                      f"(cost not finite or > {OUT_OF_RANGE:.0f} x the reference)")
                tot += w * (a - b)
        phi[g] = tot
    c_ref, c_all, c_rec = c(()), c(tuple(names)), _cost(m, rec)
    return dict(catalyst=rec.get("catalyst"), paper=rec.get("paper"), T_K=rec.get("T_K"),
                reference_cost=round(c_ref, 3), catalyst_cost=round(c_rec, 3) if c_rec is not None else None,
                difference=round(c_all - c_ref, 3), contributions_usd_per_t={g: round(v, 3) for g, v in phi.items()},
                unexplained=round((c_rec - c_all), 6) if c_rec is not None else None)


def catalyst_table(m, df, ideal, leading_keys, saturated_col="saturated"):
    """One row per catalyst (paper, catalyst): best lab productivity and conversion, plant cost and catalyst-dependent
    cost of its best record not near equilibrium."""
    import a22
    import pandas as pd
    modern = getattr(m, "_a27_research", False)
    if modern:
        df = df.assign(catkey=df.catalyst.map(a22._catkey))
    rows = []
    for (paper, cat), g in df.groupby(["paper", "catkey" if modern else "catalyst"]):
        ok = g[~g[saturated_col]]
        if ok.empty:
            continue
        b = ok.sort_values(["cost", "idx"]).iloc[0] if modern else ok.loc[ok.cost.idxmin()]
        evidence = ok if modern else g
        key = (paper, cat) if modern else a22._catkey(cat)
        temp = b.get("plant_T_K") if modern else b.T_K
        rows.append(dict(paper=paper, catalyst=b.catalyst if modern else cat,
                         lab_rate_max=float(evidence.r.max()), lab_conversion_max=float(evidence.X.max()),
                         plant_cost=float(b.cost), catalyst_dependent=max(0.0, float(b.cost) - ideal), idx=int(b.idx),
                         plant_T_K_of_best=float(temp) if pd.notna(temp) else None, leading=key in leading_keys))
        if modern:
            rows[-1]["lab_T_K_of_best"] = float(b.T_K)
    rows.sort(key=lambda r: r["catalyst_dependent"])
    if modern:
        for rank, field, ascending in (("plant_rank", "plant_cost", True), ("lab_rank", "lab_rate_max", False)):
            ranks = pd.Series([r[field] for r in rows], dtype=float).rank(method="min", ascending=ascending)
            for row, value in zip(rows, ranks):
                row[rank] = int(value)
        return rows
    for i, r in enumerate(rows):
        r["plant_rank"] = i + 1
    for i, r in enumerate(sorted(rows, key=lambda r: -r["lab_rate_max"])):
        r["lab_rank"] = i + 1
    return rows


def spearman(a, b):
    n = len(a)
    if n < 3:
        return None
    ra = {v: i for i, v in enumerate(sorted(range(n), key=lambda i: a[i]))}
    rb = {v: i for i, v in enumerate(sorted(range(n), key=lambda i: b[i]))}
    return 1 - 6 * sum((ra[i] - rb[i]) ** 2 for i in range(n)) / (n * (n * n - 1))


def analyse(m, df, ref, recs, rk, disabled=()):
    """All three metrics and the catalyst table; returns the analysis.json block a22_metrics."""
    import a22
    base = dict(ref["record"])
    ideal = rk.get("ideal_plant_cost_exact", rk.get("ideal_plant_cost")) or 0.0
    modern = getattr(m, "_a27_research", False)
    leading = {((g["paper"], a22._catkey(g["catalyst"])) if modern else a22._catkey(g["catalyst"]))
               for g in rk.get("leading_group", [])}
    d = df.copy()
    if "saturated" not in d:
        d["saturated"] = (d.lab_equilibrium_status == "lower_bound" if modern and "lab_equilibrium_status" in d
                          else [a22.saturated(m, r) for r in d.to_dict("records")])
    table = catalyst_table(m, d, ideal, leading)
    out = dict(definitions=DEFINITIONS, disabled_properties=list(disabled))
    ok = [r for i, r in enumerate(recs) if not a22.saturated(m, r)]
    out["variance_attribution"] = variance_attribution(m, base, ok, disabled=disabled)
    out["one_factor_perturbation"] = one_factor(m, base, disabled)
    cf = {}
    if table:
        recmap = {(r["paper"], int(r["idx"])): r for r in ok}
        for label, row in (("cheapest", table[0]), ("median", table[len(table) // 2])):
            rec = recmap.get((row["paper"], row["idx"]))
            if rec is not None:
                cf[label] = counterfactual(m, base, rec, disabled)
    out["counterfactual_contribution"] = cf
    if modern:
        import pandas as pd
        lab = pd.Series([r["lab_rank"] for r in table], dtype=float)
        plant = pd.Series([r["plant_rank"] for r in table], dtype=float)
        rho = lab.corr(plant, method="spearman") if len(lab) >= 3 and min(lab.nunique(), plant.nunique()) > 1 else None
        out["lab_vs_plant"] = dict(n_catalysts=len(table), spearman_lab_rate_vs_plant=round(rho, 3) if rho is not None else None,
                                   lab_top_is_plant_top=any(r["lab_rank"] == r["plant_rank"] == 1 for r in table) if table else None,
                                   tied_ranks=True)
        return out, table
    out["lab_vs_plant"] = dict(n_catalysts=len(table),
                               spearman_lab_rate_vs_plant=round(spearman([-r["lab_rate_max"] for r in table],
                                                                         [r["catalyst_dependent"] for r in table]) or 0, 3)
                               if len(table) >= 3 else None,
                               lab_top_is_plant_top=(min(table, key=lambda r: r["lab_rank"]) is table[0]) if table else None)
    return out, table


# ------------------------------------------------------------------ figures
def figures(ws, ref, rk, table, ideal_parts=None, median_parts=None, best_parts=None, metrics=None):
    """fig_cost_breakdown and fig_ranking (svg, pdf, png) in the paper's visual system, editable in FigureTweak
    (a22_figures.py). Returns the PNG names written."""
    import a22_figures
    return a22_figures.draw(ws, ref, rk, table, metrics, ideal_parts, median_parts, best_parts)


def report_lines(ws):
    an = json.loads((Path(ws) / "analysis.json").read_text(encoding="utf-8")) if (Path(ws) / "analysis.json").exists() else {}
    mt = an.get("a22_metrics") or {}
    if not mt:
        return []
    L = ["## Figures (A22, drawn by the harness)", ""]
    for f, cap in (("fig_cost_breakdown.png", "a, industrial cost by part for the reference plant, the cheapest and the "
                    "median catalyst and the ideal-catalyst plant (credits hatched left of zero). b, counterfactual "
                    "contribution: the cost difference between the cheapest and the reference catalyst split over the "
                    "property groups (Shapley; the parts add up). c, variance attribution: share of the spread of the "
                    "record costs explained by each property group alone; red = the largest."),
                   ("fig_ranking.png", "a, laboratory rate vs catalyst-dependent plant cost, one point per catalyst; "
                    "green = industrial leading group; red ring = industrial best, blue ring = laboratory best. b, "
                    "industrial rank of the laboratory top 10.")):
        if (Path(ws) / f).exists():
            L += [f"![{f}]({f})", "", cap, ""]
    L += ["## Cost metrics (A22: three defined quantities, not one 'attribution')", ""]
    for k, v in DEFINITIONS.items():
        L.append(f"- **{k.replace('_', ' ')}**: {v}.")
    va = mt.get("variance_attribution") or {}
    if va.get("shares"):
        L += ["", f"Variance attribution over {va.get('n_records')} records (record cost SD {va.get('cost_sd_usd_per_t')} "
                  "USD/t; " + f"{va.get('n_out_of_range')} records left out as outside the model's range): "
              + ", ".join(f"{g} {s:.3f}" for g, s in va["shares"].items()) + f"; interaction {va.get('interaction')}."]
        top = sorted((va.get("pair_interactions") or {}).items(), key=lambda kv: -abs(kv[1]))[:2]
        if top and va.get("interaction") and abs(va["interaction"]) > 0.1:
            L.append("Largest pair interactions (share beyond the two groups alone): "
                     + ", ".join(f"{k} {v:+.3f}" for k, v in top) + ".")
    of = (mt.get("one_factor_perturbation") or {}).get("changes_usd_per_t") or {}
    if of:
        L += ["", "One-factor perturbation at the reference (USD/t): " + ", ".join(
            f"{k} {('%+.3f' % v) if v is not None else 'n/a'}" for k, v in of.items()) + "."]
    for label, cf in (mt.get("counterfactual_contribution") or {}).items():
        if cf.get("error"):
            L += ["", f"Counterfactual contribution, {label} catalyst {cf.get('catalyst')}: {cf['error']}."]
        if cf.get("contributions_usd_per_t"):
            L += ["", f"Counterfactual contribution, {label} catalyst {cf['catalyst']} vs the reference catalyst "
                      f"(difference {cf['catalyst_cost'] - cf['reference_cost']:+.3f} USD/t): " + ", ".join(
                          f"{g} {v:+.3f}" for g, v in cf["contributions_usd_per_t"].items())
                  + (f", other record fields {cf['unexplained']:+.3f}" if abs(cf.get("unexplained") or 0) > 1e-6 else "")
                  + "."]
    lp = mt.get("lab_vs_plant") or {}
    if lp.get("tied_ranks") and lp["n_catalysts"]:
        rho = lp.get("spearman_lab_rate_vs_plant")
        L += ["", f"Productivity rank vs plant-cost rank across {lp['n_catalysts']} paper-catalyst entries "
              f"(highest productivity and lowest cost rank first). Spearman correlation "
              f"{rho if rho is not None else 'undefined'}. The sets of top-ranked entries overlap: {lp['lab_top_is_plant_top']}."]
    elif lp.get("spearman_lab_rate_vs_plant") is not None:
        L += ["", f"Laboratory rate vs industrial catalyst-dependent cost over {lp['n_catalysts']} catalysts: Spearman "
                  f"{lp['spearman_lab_rate_vs_plant']}; the laboratory's top catalyst is the industrial top: "
                  f"{lp['lab_top_is_plant_top']}."]
    return L + [""]
