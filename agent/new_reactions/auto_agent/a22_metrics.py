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


def _swap(base, rec, groups):
    x = dict(base)
    for g in groups:
        for k in GROUPS[g]:
            if k in rec:
                x[k] = rec[k]
    return x


def _cost(m, rec):
    try:
        v = float(m.plant_cost(rec)["cost_usd_per_t"])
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


def variance_attribution(m, base, recs, max_records=150):
    use = recs[:max_records]
    c_ref = _cost(m, base)
    own = [_cost(m, r) for r in use]
    swaps = {g: [_cost(m, _swap(base, r, [g])) for r in use] for g in GROUPS}
    keep = [i for i, c in enumerate(own) if _in_range(c, c_ref) and all(_in_range(swaps[g][i], c_ref) for g in GROUPS)]
    v_tot = _var([own[i] for i in keep])
    out = {g: ((_var([swaps[g][i] for i in keep]) / v_tot) if v_tot > 0 else 0.0) for g in GROUPS}
    pairs = {}
    if v_tot > 0:                              # second order: what a pair explains beyond its two groups
        for g, h in itertools.combinations(GROUPS, 2):
            cgh = [_cost(m, _swap(base, use[i], [g, h])) for i in keep]
            if all(_in_range(c, c_ref) for c in cgh):
                pairs[f"{g} x {h}"] = round(_var(cgh) / v_tot - out[g] - out[h], 4)
    return dict(shares={g: round(v, 4) for g, v in out.items()}, pair_interactions=pairs,
                interaction=round(1.0 - sum(out.values()), 4) if v_tot > 0 else None,
                n_records=len(keep), n_out_of_range=len(use) - len(keep), cost_sd_usd_per_t=round(math.sqrt(v_tot), 3))


def one_factor(m, base):
    c0 = _cost(m, base)
    out = {}
    for name, step in STEPS.items():
        x = step(base)
        c = _cost(m, x) if x is not None else None
        out[name] = round(c - c0, 4) if (c is not None and c0 is not None) else None
    return dict(reference_cost=c0, changes_usd_per_t=out)


def counterfactual(m, base, rec):
    names = list(GROUPS)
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
    import re
    rows = []
    for (paper, cat), g in df.groupby(["paper", "catalyst"]):
        ok = g[~g[saturated_col]]
        if ok.empty:
            continue
        b = ok.loc[ok.cost.idxmin()]
        key = re.sub(r"\s+", "", str(cat).lower())
        rows.append(dict(paper=paper, catalyst=cat, lab_rate_max=float(g.r.max()), lab_conversion_max=float(g.X.max()),
                         plant_cost=float(b.cost), catalyst_dependent=float(b.cost) - ideal,
                         plant_T_K_of_best=float(b.T_K), leading=key in leading_keys))
    rows.sort(key=lambda r: r["catalyst_dependent"])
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


def analyse(m, df, ref, recs, rk):
    """All three metrics and the catalyst table; returns the analysis.json block a22_metrics."""
    import a22
    base = dict(ref["record"])
    ideal = rk.get("ideal_plant_cost") or 0.0
    leading = {a22._catkey(g["catalyst"]) for g in rk.get("leading_group", [])}
    d = df.copy()
    if "saturated" not in d:
        d["saturated"] = [a22.saturated(m, r) for r in d.to_dict("records")]
    table = catalyst_table(m, d, ideal, leading)
    out = dict(definitions=DEFINITIONS)
    ok = [r for i, r in enumerate(recs) if not a22.saturated(m, r)]
    out["variance_attribution"] = variance_attribution(m, base, ok)
    out["one_factor_perturbation"] = one_factor(m, base)
    cf = {}
    if table:
        recmap = {(r["paper"], r["catalyst"], float(r["T_K"])): r for r in ok}
        for label, row in (("cheapest", table[0]), ("median", table[len(table) // 2])):
            rec = recmap.get((row["paper"], row["catalyst"], row["plant_T_K_of_best"]))
            if rec is not None:
                cf[label] = counterfactual(m, base, rec)
    out["counterfactual_contribution"] = cf
    out["lab_vs_plant"] = dict(n_catalysts=len(table),
                               spearman_lab_rate_vs_plant=round(spearman([-r["lab_rate_max"] for r in table],
                                                                         [r["catalyst_dependent"] for r in table]) or 0, 3)
                               if len(table) >= 3 else None,
                               lab_top_is_plant_top=(min(table, key=lambda r: r["lab_rank"]) is table[0]) if table else None)
    return out, table


# ------------------------------------------------------------------ figures
def figures(ws, ref, rk, table, ideal_parts=None, median_parts=None, best_parts=None):
    """fig_cost_breakdown.png and fig_ranking.png in the workspace. Returns the file names written."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ws = Path(ws)
    ink, cols = "#1a1a1a", {"feed": "#4C72B0", "energy": "#DD8452", "capital": "#55A868", "catalyst": "#C44E52",
                             "other": "#8172B3"}
    plt.rcParams.update({"font.size": 12, "axes.labelcolor": ink, "xtick.color": ink, "ytick.color": ink,
                         "axes.edgecolor": ink, "text.color": ink, "font.family": "DejaVu Sans"})
    written = []
    # A: industrial cost breakdown
    bars = [("Reference plant", ref.get("parts") or {})]
    if best_parts:
        bars.append(("Cheapest catalyst", best_parts))
    if median_parts:
        bars.append(("Median catalyst", median_parts))
    if ideal_parts:
        bars.append(("Ideal catalyst", ideal_parts))
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)   # noqa: E731
    record_fields = ("T_K", "P_bar", "X", "S", "r", "y_key", "y_cofeed", "t_cycle_h", "idx", "cost", "page")
    bars = [(lab, {(k[5:] if k.startswith("part_") else k): float(v) for k, v in pv.items()
                   if num(v) and k not in record_fields})          # cost parts only, numeric
            for lab, pv in bars]
    keys = list(dict.fromkeys(["feed", "energy", "capital", "catalyst", "other"] + [k for _, pv in bars for k in pv]))
    parts = [p for p in keys if any(abs(float(b[1].get(p) or 0)) > 1e-9 for b in bars)]
    extra = ["#937860", "#DA8BC3", "#8C8C8C", "#CCB974", "#64B5CD"]
    for i, p in enumerate([p for p in parts if p not in cols]):
        cols[p] = extra[i % len(extra)]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), gridspec_kw=dict(width_ratios=[1.35, 1]))
    ax = axes[0]
    neg_any = False
    for i, (label, pv) in enumerate(bars):
        right, left = 0.0, 0.0
        for p in parts:
            v = float(pv.get(p) or 0)
            if v >= 0:
                ax.barh(i, v, left=right, color=cols[p], edgecolor="white", label=p if i == 0 else None)
                right += v
            else:                              # credits (negative parts, e.g. a by-product) left of zero, hatched
                ax.barh(i, v, left=left, color=cols[p], edgecolor="white", hatch="//",
                        label=(p + " (credit)") if i == 0 else None)
                left += v
                neg_any = True
        ax.text(right, i, f"  net {right + left:,.0f}", va="center", fontsize=11)
    if neg_any:
        ax.axvline(0, color=ink, lw=1)
    ax.set_yticks(range(len(bars)), [b[0] for b in bars])
    ax.invert_yaxis()
    ax.set_xlabel("Cost (USD per t product)")
    ax.set_title("A  Industrial cost breakdown", loc="left", fontweight="bold")
    ax.legend(ncol=len(parts), loc="lower center", bbox_to_anchor=(0.5, -0.38), frameon=False, fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax = axes[1]
    ideal = rk.get("ideal_plant_cost") or 0.0
    dep = [("Reference", float(ref.get("cost_usd_per_t") or 0) - ideal)]
    lg = rk.get("leading_group") or []
    if lg:
        dep.append(("Cheapest", float(lg[0].get("catalyst_dependent") or 0)))
    if rk.get("catalyst_dependent_median") is not None:
        dep.append(("Median", float(rk["catalyst_dependent_median"])))
    dep = [(lab, v) for lab, v in dep if v > 0]
    ax.bar(range(len(dep)), [v for _, v in dep], color=["#4C72B0", "#C44E52", "#8172B3"][:len(dep)])
    ax.set_yscale("log")
    for i, (_, v) in enumerate(dep):
        ax.text(i, v, f"{v:,.3g}", ha="center", va="bottom", fontsize=11)
    ax.set_xticks(range(len(dep)), [d[0] for d in dep])
    ax.set_ylabel("Catalyst-dependent cost (USD/t, log)")
    ax.set_title("Catalyst-dependent cost", loc="left", fontweight="bold")
    ax.text(0.02, -0.25, f"= plant cost - ideal-catalyst plant ({ideal:,.1f} USD/t)", transform=ax.transAxes, fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(ws / "fig_cost_breakdown.png", dpi=200, bbox_inches="tight")
    fig.savefig(ws / "fig_cost_breakdown.svg", bbox_inches="tight")
    plt.close(fig)
    written.append("fig_cost_breakdown.png")
    # B: laboratory vs industrial ranking
    if len(table) >= 3:
        fig, axes = plt.subplots(1, 2, figsize=(13, 5.4), gridspec_kw=dict(width_ratios=[1, 1.15]))
        ax = axes[0]
        x = [r["lab_rank"] for r in table]
        y = [r["plant_rank"] for r in table]
        lead = [r["leading"] for r in table]
        n = len(table)
        ax.plot([1, n], [1, n], color=ink, lw=1, ls="--", label="same rank")
        ax.scatter([a for a, l in zip(x, lead) if not l], [b for b, l in zip(y, lead) if not l], s=28, color="#4C72B0",
                   alpha=0.8, label="other catalysts")
        ax.scatter([a for a, l in zip(x, lead) if l], [b for b, l in zip(y, lead) if l], s=60, color="#C44E52",
                   edgecolor=ink, label="industrial leading group")
        rho = spearman(x, y)
        ax.set_xlabel("Laboratory rank (highest rate = 1)")
        ax.set_ylabel("Industrial rank (lowest catalyst-dependent cost = 1)")
        ax.set_title(f"B  Ranking comparison\nSpearman {rho:.2f}, {n} catalysts", loc="left", fontweight="bold")
        ax.invert_xaxis()
        ax.invert_yaxis()
        ax.legend(frameon=False, fontsize=10, loc="lower right")
        ax.spines[["top", "right"]].set_visible(False)
        ax = axes[1]
        k = min(10, n)
        top_lab = sorted(table, key=lambda r: r["lab_rank"])[:k]
        names = []
        for i, r in enumerate(top_lab):
            c = "#C44E52" if r["leading"] else "#4C72B0"
            ax.plot([1, r["plant_rank"]], [i, i], color=c, lw=1.2)
            ax.scatter([r["plant_rank"]], [i], s=60, color=c, edgecolor=ink, zorder=3)
            ax.text(r["plant_rank"] * 1.15, i, f"#{r['plant_rank']}", va="center", fontsize=10)
            nm = str(r["catalyst"])
            names.append(f"{r['lab_rank']}. " + (nm if len(nm) <= 26 else nm[:25] + "…"))
        ax.set_yticks(range(k), names, fontsize=10)
        ax.invert_yaxis()
        ax.set_xscale("log")
        ax.set_xlim(0.8, n * 2.2)
        ax.set_xlabel("Industrial rank (log; 1 = lowest catalyst-dependent cost)")
        ax.set_title(f"Laboratory top {k}: industrial rank", loc="left", fontweight="bold")
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        fig.savefig(ws / "fig_ranking.png", dpi=200, bbox_inches="tight")
        fig.savefig(ws / "fig_ranking.svg", bbox_inches="tight")
        plt.close(fig)
        written.append("fig_ranking.png")
    return written


def report_lines(ws):
    an = json.loads((Path(ws) / "analysis.json").read_text(encoding="utf-8")) if (Path(ws) / "analysis.json").exists() else {}
    mt = an.get("a22_metrics") or {}
    if not mt:
        return []
    L = ["## Figures (A22, drawn by the harness)", ""]
    for f, cap in (("fig_cost_breakdown.png", "Industrial cost breakdown of the reference plant, the cheapest and the "
                    "median catalyst and the ideal-catalyst plant; right: catalyst-dependent cost (log) of the reference, cheapest and median catalyst."),
                   ("fig_ranking.png", "Laboratory vs industrial ranking: laboratory rank by the highest measured rate, "
                    "industrial rank by the catalyst-dependent cost; right: where the laboratory's top 10 land industrially; red = industrial leading group.")):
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
                      f"(difference {cf['difference']:+.3f} USD/t): " + ", ".join(
                          f"{g} {v:+.3f}" for g, v in cf["contributions_usd_per_t"].items()) + "."]
    lp = mt.get("lab_vs_plant") or {}
    if lp.get("spearman_lab_rate_vs_plant") is not None:
        L += ["", f"Laboratory rate vs industrial catalyst-dependent cost over {lp['n_catalysts']} catalysts: Spearman "
                  f"{lp['spearman_lab_rate_vs_plant']}; the laboratory's top catalyst is the industrial top: "
                  f"{lp['lab_top_is_plant_top']}."]
    return L + [""]
