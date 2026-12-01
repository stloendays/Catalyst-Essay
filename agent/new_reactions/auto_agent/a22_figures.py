"""A22 report figures in the paper's visual system (figstyle/style.py and figstyle/tweak.py, copied unchanged from the
manuscript worktree wt-sup20 figures/composite, 2026-11-27): 183 mm pages, Arial, full 0.6 pt frames, ticks in, the
green/blue palette with one red element per panel, no text backgrounds, bold legends, 0.6 pt marker outlines, rings
around the highlighted point. Saved through Page.save, so each figure stays editable in FigureTweak (<stem>.tweaks.json
in the workspace). Generic: no reaction, catalyst or plant names.

fig_cost_breakdown  a industrial cost by part (reference plant, cheapest and median catalyst, ideal-catalyst plant;
                      credits hatched left of zero); b counterfactual contribution of the cheapest catalyst against the
                      reference catalyst (waterfall, the parts add up); c variance attribution (share of the spread of
                      the record costs, interaction in grey).
fig_ranking         a laboratory rate vs catalyst-dependent plant cost per catalyst (rings: industrial best in red,
                      laboratory best in blue); b where the laboratory top 10 land in the industrial ranking.
"""
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE / "figstyle") not in sys.path:
    sys.path.insert(0, str(HERE / "figstyle"))

PART_ORDER = ("feed", "energy", "capital", "catalyst", "other")


def _short(s, n=30):
    s = str(s)
    return s if len(s) <= n else s[:n - 1] + "…"


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def cost_figure(ws, ref, rk, metrics, bars):
    import style as S
    pg = S.Page(183, 70)
    fig = pg.fig
    cols = {"feed": S.RU, "energy": S.AMB, "capital": S.FE, "catalyst": S.RED, "other": S.OTHER}
    extra = [S.OS, S.GOLD, S.MID_G, S.AMB_L]
    keys = list(dict.fromkeys(list(PART_ORDER) + [k for _, pv in bars for k in pv]))
    parts = [p for p in keys if any(abs(pv.get(p) or 0) > 1e-9 for _, pv in bars)]
    for i, p in enumerate([p for p in parts if p not in cols]):
        cols[p] = extra[i % len(extra)]
    # a  cost by part
    ax = pg.ax(30, 20, 50, 40)
    S.boxed(ax)
    neg = False
    for i, (label, pv) in enumerate(bars):
        right = left = 0.0
        for p in parts:
            v = float(pv.get(p) or 0)
            if v >= 0:
                ax.barh(i, v, left=right, height=0.62, color=cols[p], edgecolor=S.INK, lw=0.4,
                        label=p if i == 0 else None)
                right += v
            else:
                ax.barh(i, v, left=left, height=0.62, color="white", edgecolor=cols[p], hatch="////", lw=0.4,
                        label=(p + " (credit)") if i == 0 else None)
                left += v
                neg = True
        ax.text(right, i, "  " + f"{right + left:,.0f}", va="center", ha="left", fontsize=6.3, fontweight="bold")
    if neg:
        ax.axvline(0, color=S.INK, lw=0.6)
    ax.set_yticks(range(len(bars)), [b[0] for b in bars])
    ax.invert_yaxis()
    ax.tick_params(axis="y", length=0)
    lo = min(0.0, min(sum(min(v, 0) for v in pv.values()) for _, pv in bars))
    hi = max(sum(max(v, 0) for v in pv.values()) for _, pv in bars)
    ax.set_xlim(lo * 1.05, hi * 1.22)
    ax.set_xlabel("Cost (USD t$^{-1}$ product)")
    ax.legend(ncol=len(parts), loc="upper center", bbox_to_anchor=(0.32, -0.2), fontsize=6, handlelength=1.1,
              columnspacing=0.7, handletextpad=0.3)
    pg.letter("a", 2, 69)
    pg.title("Industrial cost breakdown", 8, 68.2)
    # b  counterfactual contribution (waterfall, horizontal as Fig. 2e)
    cf = (metrics.get("counterfactual_contribution") or {}).get("cheapest") or {}
    ax = pg.ax(112, 20, 32, 40)
    S.boxed(ax)
    if cf.get("contributions_usd_per_t"):
        c0 = float(cf["reference_cost"])
        items = list(cf["contributions_usd_per_t"].items())
        if abs(cf.get("unexplained") or 0) > 1e-6:      # fields outside the four groups, so the parts add up
            items.append(("other record fields", float(cf["unexplained"])))
        rows = [("Reference catalyst", None)] + items + [("Cheapest catalyst", None)]
        level = c0
        xs = [c0]
        for i, (name, d) in enumerate(rows):
            if d is None and i == 0:
                ax.barh(i, c0, color=S.RU, edgecolor=S.INK, lw=0.4, height=0.62)
                ax.text(c0, i, f" {c0:,.2f}", va="center", fontsize=6, fontweight="bold")
            elif d is None:
                ax.barh(i, level, color=S.FE, edgecolor=S.INK, lw=0.4, height=0.62)
                ax.text(level, i, f" {level:,.2f}", va="center", fontsize=6, fontweight="bold")
            else:
                c = S.PALE_B if d > 0 else S.PALE_G
                ax.barh(i, d, left=level, color=c, edgecolor=S.DARK_B if d > 0 else S.DARK_G, lw=0.5, height=0.62)
                ax.text(max(level, level + d), i, " " + S.fmt_minus(f"{d:+.2f}"), va="center", fontsize=5.8)
                level += d
            xs.append(level)
        span = max(xs) - min(xs)
        pad = span * 0.7 if span > 0 else max(abs(c0) * 1e-4, 1e-6)
        ax.set_xlim(min(xs) - pad, max(xs) + pad * 1.6)
        ax.axvline(c0, color=S.RU, lw=0.6, ls=(0, (2, 2)))
        ax.set_yticks(range(len(rows)), [r[0] for r in rows])
        ax.invert_yaxis()
        ax.tick_params(axis="y", length=0)
        ax.set_xlabel("Cost (USD t$^{-1}$)")
    elif cf.get("error"):
        ax.text(0.5, 0.5, "not decomposable:\npartly swapped catalyst\noutside the model's range", ha="center",
                va="center", transform=ax.transAxes, fontsize=6)
        ax.set_xticks([])
        ax.set_yticks([])
    pg.letter("b", 84, 69)
    pg.title("Counterfactual contribution", 90, 68.2)
    # c  variance attribution
    va = metrics.get("variance_attribution") or {}
    ax = pg.ax(159, 20, 21, 40)
    S.boxed(ax)
    sh = dict(va.get("shares") or {})
    if va.get("interaction") is not None:
        sh["interaction"] = va["interaction"]
    names = list(sh)
    vals = [100 * float(sh[n]) for n in names]
    top = max(range(len(names) - (1 if "interaction" in sh else 0)), key=lambda i: vals[i]) if names else None
    for i, (n, v) in enumerate(zip(names, vals)):
        c = S.OTHER if n == "interaction" else (S.RED if i == top else S.RU)
        ax.plot([0, v], [i, i], color=S.OTHER if n == "interaction" else S.LINE, lw=1.6, solid_capstyle="butt", zorder=1)
        ax.scatter([v], [i], s=22, color=c, edgecolor=S.INK, lw=0.6, zorder=3)
        ax.text(max(v, 0) + 9, i, f"{v:.0f}%" if abs(v) >= 1 else f"{v:.1f}%", ha="left", va="center",
                fontsize=5.8, fontweight="bold")
    ax.set_yticks(range(len(names)), names)
    ax.tick_params(axis="y", length=0)
    lo = min([0.0] + vals)
    ax.set_xlim(lo - 8, max([100.0] + vals) + 40)
    ax.set_ylim(len(names) - 0.4, -0.6)
    ax.axvline(0, color=S.INK, lw=0.5)
    ax.set_xticks([0, 50, 100])
    ax.set_xlabel("Variance share (%)")
    pg.letter("c", 146, 69)
    pg.title("Variance attribution", 150, 68.2)
    pg.save(str(ws), "fig_cost_breakdown")
    import matplotlib.pyplot as plt
    plt.close(fig)


def ranking_figure(ws, table, rk, lab_vs_plant=None):
    import style as S
    pg = S.Page(183, 80)
    fig = pg.fig
    pos = [r["catalyst_dependent"] for r in table if r["catalyst_dependent"] > 0]
    floor = (min(pos) / 3) if pos else 1e-3          # catalysts already at the ideal plant (0) are drawn at this floor
    pts = [dict(r, dep=r["catalyst_dependent"], catalyst_dependent=max(r["catalyst_dependent"], floor))
           for r in table if r["lab_rate_max"] > 0]
    n_floor = sum(1 for r in pts if r["dep"] <= 0)
    rho = None
    # a  laboratory rate vs catalyst-dependent cost
    ax = pg.ax(18, 24, 82, 46)
    S.boxed(ax)
    lead = [r for r in pts if r["leading"]]
    other = [r for r in pts if not r["leading"]]
    ax.scatter([r["lab_rate_max"] for r in other], [r["catalyst_dependent"] for r in other], s=14, color=S.PALE_B,
               edgecolor=S.INK, lw=0.6, zorder=2, label=f"other catalysts ({len(other)})")
    ax.scatter([r["lab_rate_max"] for r in lead], [r["catalyst_dependent"] for r in lead], s=16, color=S.FE,
               edgecolor=S.INK, lw=0.6, zorder=3, label=f"industrial leading group ({len(lead)})")
    ax.set_xscale("log")
    ax.set_yscale("log")
    if pts:
        best = min(pts, key=lambda r: r["catalyst_dependent"])
        labtop = max(pts, key=lambda r: r["lab_rate_max"])
        ax.margins(x=0.06, y=0.12)
        for r, col, who, rank in ((best, S.RED, "industrial best", "plant_rank"), (labtop, S.DARK_B, "laboratory best", "lab_rank")):
            # ringed points are named in the key, never over the data
            tied = [p for p in pts if p[rank] == 1] if lab_vs_plant else [r]
            label = f"{who}: {_short(r['catalyst'], 24)}, {r['dep']:.3g}" if len(tied) == 1 else f"{who} ({len(tied)} tied)"
            ax.scatter([p["lab_rate_max"] for p in tied], [p["catalyst_dependent"] for p in tied], s=70, facecolor="none",
                       edgecolor=col, lw=1.0, zorder=4, label=label)
        from a22_metrics import spearman
        rho = (lab_vs_plant["spearman_lab_rate_vs_plant"] if lab_vs_plant else
               spearman([-r["lab_rate_max"] for r in pts], [r["dep"] for r in pts]))
        if n_floor:
            ax.axhline(floor, color=S.MID, lw=0.5, ls=(0, (2, 2)), zorder=1)
            ax.text(0.99, floor, f"at the ideal plant: {n_floor}", transform=ax.get_yaxis_transform(), ha="right",
                    va="bottom", fontsize=5.8, color=S.MID)
    ax.set_xlabel("Laboratory rate (kg kg$_{\\rm cat}^{-1}$ h$^{-1}$)")
    ax.set_ylabel("Catalyst-dependent cost (USD t$^{-1}$)")
    ax.legend(loc="upper left", bbox_to_anchor=(-0.02, -0.2), ncol=2, fontsize=6, handletextpad=0.3,
              columnspacing=1.0, borderaxespad=0)
    pg.letter("a", 2, 79)
    pg.title(("Productivity vs plant-cost rank" if lab_vs_plant else "Laboratory rate vs industrial cost")
             + (f" (Spearman {rho:.2f}, {len(pts)} catalysts)" if rho is not None else ""),
             8, 78.2)
    # b  laboratory top 10: industrial rank
    k = min(10, len(table))
    top = sorted(table, key=lambda r: r["lab_rank"])[:k]
    ax = pg.ax(142, 24, 36, 46)
    S.boxed(ax)
    n = len(table)
    for i, r in enumerate(top):
        c = S.FE if r["leading"] else S.RU
        ax.plot([1, r["plant_rank"]], [i, i], color=S.LINE if not r["leading"] else S.MID_G, lw=1.6,
                solid_capstyle="butt", zorder=1)
        ax.scatter([r["plant_rank"]], [i], s=22, color=c, edgecolor=S.INK, lw=0.6, zorder=3)
        ax.text(r["plant_rank"] * 1.25, i, f"#{r['plant_rank']}", va="center", fontsize=6, fontweight="bold")
    ax.set_yticks(range(k), [f"{r['lab_rank']}  {_short(r['catalyst'], 22)}" for r in top], fontsize=6)
    ax.invert_yaxis()
    ax.tick_params(axis="y", length=0)
    ax.set_xscale("log")
    ax.set_xlim(0.7, n * 3)
    ax.set_xlabel("Industrial rank")
    pg.letter("b", 104, 79)
    pg.title(f"Laboratory top {k}, industrial rank", 110, 78.2)
    pg.save(str(ws), "fig_ranking")
    import matplotlib.pyplot as plt
    plt.close(fig)


def draw(ws, ref, rk, table, metrics, ideal_parts=None, median_parts=None, best_parts=None):
    """Both figures; returns the PNG names written."""
    def clean(pv):
        return {(k[5:] if k.startswith("part_") else k): float(v) for k, v in (pv or {}).items()
                if _num(v) and k not in ("T_K", "P_bar", "X", "S", "r", "y_key", "y_cofeed", "t_cycle_h", "idx",
                                         "cost", "page")}
    bars = [("Reference plant", clean(ref.get("parts")))]
    for label, pv in (("Cheapest catalyst", best_parts), ("Median catalyst", median_parts), ("Ideal catalyst", ideal_parts)):
        if pv:
            bars.append((label, clean(pv)))
    out = []
    cost_figure(ws, ref, rk, metrics or {}, bars)
    out.append("fig_cost_breakdown.png")
    if len(table) >= 3:
        lab = (metrics or {}).get("lab_vs_plant") or {}
        ranking_figure(ws, table, rk, lab if lab.get("tied_ranks") else None)
        out.append("fig_ranking.png")
    return out
