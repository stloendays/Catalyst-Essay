"""A22 impact map (user 2026-11-27): deterministic attention allocation, no model call. Generic: no reaction, catalyst
or plant names.

After check_model passes, the harness computes from the agent's own model:
- cost-part shares of the reference plant;
- the elasticity of the reference cost to every numeric parameter in sources.csv:
      E_k = (C(1.1 p_k) - C(0.9 p_k)) / (0.2 C(p_k))      (a 10 % change of p_k moves the cost by about 10 E_k %;
      absolute temperatures with +-1 %, the same definition per relative change)
- which of the most elastic parameters move the catalyst ranking (leading group on the catalyst-dependent cost, or
  Spearman < 0.9 over up to 30 records, at +-10 %);
- the catalyst-dependent share of the cost (plant cost minus the ideal-catalyst plant, a22.ideal_cost).
Tiers: HIGH when |E| >= 0.1, or the parameter moves the ranking; LOW otherwise. Cost parts above 5 % are HIGH parts.
Rules that follow (a22.check, finish, review, literature tools):
- a HIGH parameter needs a measured/published source, the price table, the task card, or type=design (optimised and in
  the sensitivity); an assumption is not enough;
- a LOW parameter may take a typical value with a one-line note (no low/high required);
- review issues are taken in map order; the critic sees the HIGH list and puts remarks on LOW items into notes;
- literature depth: when the catalyst-dependent share is below 1 % and the leading group is set (run_analysis), further
  search, download and extraction are refused: more papers cannot change the result.
The map is written to impact_map.json, into run_state.json, and a one-line summary follows every turn.
"""
import csv
import json
import math
from pathlib import Path

HIGH_E, HIGH_PART = 0.1, 0.05
UNSTABLE_E = 100.0              # |E| above this: the model fails within +-10 % of the value
STEP = 0.10
STEP_T = 0.01                   # absolute temperatures: +-1 % (+-3 K at ambient); the elasticity is per relative change
MAX_PARAMS, RANK_PARAMS, RANK_RECORDS = 80, 6, 30
LIT_SHARE = 0.01
LIT_TOOLS = ("search_papers", "screen_papers", "download_papers", "ocr_papers", "extract_papers")
FILE = "impact_map.json"


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _cost(m):
    try:
        c = float(m.reference()["cost_usd_per_t"])
        return c if math.isfinite(c) else None
    except Exception:  # noqa: BLE001
        return None


def _cost_err(m):
    """(cost or None, error text) for the A23 bounded steps."""
    try:
        ref = m.reference()
        failures = ref.get("accounting", {}).get("engineering", {}).get("failures", [])
        if failures:
            return None, failures[0]
        c = float(ref["cost_usd_per_t"])
        return (c, "") if math.isfinite(c) else (None, "non-finite cost")
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:120]}"


def compute(ws, m, ref, recs, bounded=False, input_fingerprint=None):
    """bounded (A23): steps stay inside the parameter's valid range (a23.bounded_elasticity); the refusals are reported as
    domain limits and UNSTABLE is kept for failures or explosions inside the range."""
    import a22
    ws = Path(ws)
    C = float(ref["cost_usd_per_t"])
    parts = {k: (float(v) / C if C else None) for k, v in (ref.get("parts") or {}).items()}
    rows = []
    try:
        with open(ws / "sources.csv", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        pass
    typ = {r.get("parameter"): (r.get("type") or "").strip().lower() for r in rows}
    keys = [k for k in typ if k in m.PARAMS and isinstance(m.PARAMS[k], (int, float)) and not isinstance(m.PARAMS[k], bool)]
    params = []
    zero_baselines = []
    for k in keys[:MAX_PARAMS]:
        v = float(m.PARAMS[k])
        if v == 0:
            if getattr(m, "_a27_research", False):
                zero_baselines.append(k)
                continue
            params.append(dict(parameter=k, type=typ[k], elasticity=None, note="value 0: elasticity undefined"))
            continue
        hi = lo = None
        step = STEP_T if (k.lower().endswith(("_k", ".t_k")) or "temperature" in k.lower()) else STEP
        if bounded:
            import a23
            E, unstable, note = a23.bounded_elasticity(m, k, v, C, step, _cost_err)
            params.append(dict(parameter=k, type=typ[k], elasticity=(round(E, 4) if not unstable else None),
                               unstable=unstable, note=note))
            continue
        try:
            m.PARAMS[k] = v * (1 + step)
            hi = _cost(m)
            m.PARAMS[k] = v * (1 - step)
            lo = _cost(m)
        finally:
            m.PARAMS[k] = v
        E = (hi - lo) / (2 * step * C) if (hi is not None and lo is not None and C) else None
        unstable = E is None or abs(E) > UNSTABLE_E
        params.append(dict(parameter=k, type=typ[k], elasticity=(round(E, 4) if not unstable else None),
                           unstable=unstable, note="model fails or explodes within +-10 % of this value" if unstable else ""))
    params.sort(key=lambda p: (not p["unstable"], -abs(p["elasticity"] or 0)))
    # ranking sensitivity of the most elastic parameters
    sub = [r for r in recs if not a22.saturated(m, r)][:RANK_RECORDS]

    def costs():
        out = []
        for r in sub:
            try:
                out.append((r.get("catalyst"), float(m.plant_cost(r)["cost_usd_per_t"])))
            except Exception:  # noqa: BLE001
                out.append((r.get("catalyst"), None))
        return out
    moved = []
    if len(sub) >= 3:
        base, ib = costs(), (a22.ideal_cost(m, ref) or 0.0)
        for p in [p for p in params if not p["unstable"]][:RANK_PARAMS]:
            k = p["parameter"]
            v = float(m.PARAMS[k])
            changed = False
            try:
                for f in (1 + STEP, 1 - STEP):
                    m.PARAMS[k] = v * f
                    if bounded and _cost(m) is None:     # A23: a step outside the valid range moves nothing
                        continue
                    after, ia = costs(), (a22.ideal_cost(m) or 0.0)
                    if a22.rank_changed(base, after, ib, ia):
                        changed = True
            finally:
                m.PARAMS[k] = v
            if changed:
                moved.append(k)
    ideal = a22.ideal_cost(m, ref)
    dep_share = ((C - ideal) / C) if (ideal is not None and C and ideal <= C) else None
    for p in params:
        p["moves_ranking"] = p["parameter"] in moved
        p["tier"] = "HIGH" if (p["unstable"] or abs(p["elasticity"] or 0) >= HIGH_E or p["moves_ranking"]) else "LOW"
    doc = dict(reference_cost=C, part_shares={k: round(v, 4) for k, v in parts.items() if v is not None},
               high_parts=[k for k, v in parts.items() if v is not None and abs(v) > HIGH_PART],
               catalyst_dependent_share=round(dep_share, 5) if dep_share is not None else None,
               high=[p for p in params if p["tier"] == "HIGH"], low=[p["parameter"] for p in params if p["tier"] == "LOW"],
               moves_ranking=moved, rule=f"E = (C(1.1p) - C(0.9p)) / (0.2 C); HIGH if |E| >= {HIGH_E} or it moves the ranking"
               + ("; A23: steps inside the valid range (shortened to 5/2/1 % or one-sided at a domain limit)" if bounded else ""))
    if zero_baselines:
        doc["undefined_relative_elasticity_at_zero"] = zero_baselines
    if input_fingerprint is not None:
        doc["input_fingerprint"] = input_fingerprint
    (ws / FILE).write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    return doc


def summary(ws):
    """One line for every turn (about 60-90 tokens)."""
    d = _json(Path(ws) / FILE)
    if not d:
        return ""
    parts = ", ".join(f"{k} {100 * v:.0f}%" for k, v in sorted(d["part_shares"].items(), key=lambda kv: -abs(kv[1]))[:4])
    high = ", ".join(f"{p['parameter']} " + ("UNSTABLE" if p.get("unstable") else f"E{p['elasticity']:+.2f}")
                     + ("*" if p.get("moves_ranking") else "") for p in d["high"][:6])
    dep = d.get("catalyst_dependent_share")
    return (f"[impact map] parts: {parts} | HIGH (source or optimise; * moves ranking): {high or 'none'} | "
            f"LOW {len(d['low'])} (typical value + note) | catalyst-dependent "
            f"{'%.2g' % (100 * dep) + '%' if dep is not None else 'n/a'} of cost")


def high_assumptions(ws, input_fingerprint=None):
    """HIGH parameters that rest on an assumption: they need a source or type=design."""
    d = _json(Path(ws) / FILE) or {}
    if input_fingerprint is not None and d.get("input_fingerprint") != input_fingerprint:
        return []
    out = []
    for p in d.get("high", []):
        if p.get("type") == "assumption":
            out.append(f"{p['parameter']}: HIGH impact (E {p['elasticity'] if not p.get('unstable') else 'unstable'}{', moves the ranking' if p.get('moves_ranking') else ''})"
                       " rests on an assumption: give a measured/published source (or the price table / task card), or "
                       "make it type=design so optimize_design sets it")
    return out


def is_low(ws, parameter):
    d = _json(Path(ws) / FILE) or {}
    return parameter in set(d.get("low", []))


def literature_saturated(ws):
    """'' or the reason further literature work is refused."""
    d = _json(Path(ws) / FILE) or {}
    dep = d.get("catalyst_dependent_share")
    an = _json(Path(ws) / "analysis.json", {}) or {}
    rk = an.get("a22_ranking") or {}
    if dep is None or dep >= LIT_SHARE or not rk.get("leading_group"):
        return ""
    return (f"REFUSED (A22 impact map): the catalyst-dependent cost is {100 * dep:.2g} % of the plant cost and the leading "
            f"group is set ({rk.get('leading_group_size')} of {rk.get('n_catalysts')} catalysts); more papers cannot change "
            "the result. Spend the turns on the HIGH items of the impact map.")


def critic_view(ws):
    d = _json(Path(ws) / FILE) or {}
    return dict(high=[dict(parameter=p["parameter"], elasticity=p["elasticity"], moves_ranking=p.get("moves_ranking"))
                      for p in d.get("high", [])][:15],
                high_parts=d.get("high_parts"), catalyst_dependent_share=d.get("catalyst_dependent_share"),
                rule="fail only on HIGH items, HIGH cost parts or the ranking; remarks on LOW items go to notes")
