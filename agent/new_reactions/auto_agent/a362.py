"""A36.2 multi-product selectivity and catalyst deactivation / regeneration (generic; developed on PDH and CO2
methanation, which have by-products and, for PDH, coking with regeneration).

Records carry S_by {species: selectivity}, selectivity_basis, and a printed deactivation constant kd_h (1/h) with its
order kd_order (chain.normalise, multiproduct=True); t_cycle_h then comes from the printed constant. Checks
(check_model), each inactive when no usable record carries the data:
1 byproduct_closure: S_by values in [0, 1]; on a carbon basis S + sum(S_by) <= 1 + CLOSURE_TOL.
2 byproduct_outlet: when records give by-product splits, the reactor outlet of the reference plant must change when
  the split changes (the model may not lump all by-products into one).
3 byproduct_fate: every carbon-bearing species other than the product and the reactants leaving the battery limit at
  >= FATE_MIN t/t has physics.boundary.byproduct_fate in FATES (CO2 defaults to vented: flue gas from the replays of
  pdh_a36_d1); 'sold' needs physics.boundary.byproduct_price
  {species: {"usd_per_t": .., "source": URL/DOI}}.
4 stability_used: unless the task card disables stability, plant_cost must change when the reference record's
  deactivation (kd_h, or t_cycle_h) changes.
5 regeneration: unless stability is disabled, records with deactivation data need physics.reactor.regeneration
  {"type": one of REGEN_TYPES, "t_cycle_h": > 0}; every type but periodic_replacement needs a unit of type regenerator.
"""
import copy
import math
import re

import development_gate
from physics_gate import THERMO, formula_elements

VERSION = "A36.2"
CLOSURE_TOL = 0.02
FATE_MIN = 0.005
FATES = ("sold", "burned", "treated", "vented", "recycled")
REGEN_TYPES = ("periodic_replacement", "swing_fixed_bed", "moving_bed", "circulating_fluidized_bed")
SOURCE = re.compile(r"https?://|10\.\d{4,9}/")
NONCARBON = {"coke", "other"}


def on(h):
    v = getattr(h, "amendment", "") or ""
    major, _, minor = v.partition(".")
    return development_gate.at_least(v, 37) or (major == "A36" and minor.isdecimal() and int(minor) >= 2)


PROMPT = """
A36.2 by-products and catalyst deactivation (records carry S_by, selectivity_basis, kd_h, kd_order when papers print them):
- plant_cost uses each record's S_by to split the reactor outlet among the by-products (no single lumped by-product);
  on a carbon basis S + sum(S_by) <= 1.02. Every carbon by-product leaving the battery limit gets
  physics.boundary.byproduct_fate {species: sold | burned | treated | vented | recycled}; sold ones add
  physics.boundary.byproduct_price {species: {"usd_per_t": .., "source": "<URL or DOI>"}} and their credit.
- with deactivation data (kd_h, kd_order, or t_cycle_h) the plant uses it: mean activity over the plant cycle
  (unitops_equipment.mean_activity, then catalyst_inventory(deactivation=...)), and physics.reactor.regeneration
  {"type": periodic_replacement | swing_fixed_bed | moving_bed | circulating_fluidized_bed, "t_cycle_h": ..};
  regenerated types add a unit of type regenerator (unitops_equipment.swing_beds, coke_burn for the burn heat and air).
lookup_api documents mean_activity, swing_beds and coke_burn.
"""


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _carbon(species):
    if species in NONCARBON:
        return species == "coke"
    try:
        return formula_elements(species).get("C", 0) > 0
    except ValueError:
        return False


def closure_failures(recs):
    out = []
    for r in recs:
        sby = r.get("S_by") or {}
        if not sby:
            continue
        tag = f"{r.get('paper')}#{r.get('idx')}"
        bad = [k for k, v in sby.items() if _num(v) is None or not 0 <= float(v) <= 1]
        if bad:
            out.append(f"{tag}: by-product selectivity outside [0, 1] for {bad}")
            continue
        total = (_num(r.get("S")) or 0) + sum(float(v) for v in sby.values())
        if (r.get("selectivity_basis") == "carbon") and total > 1 + CLOSURE_TOL:
            out.append(f"{tag}: carbon selectivities sum to {total:.3f} > {1 + CLOSURE_TOL}")
    return out


def _outlet(m, rec):
    out = m.plant_cost(rec)
    reactor = ((out.get("physics") or {}).get("reactor") or {})
    return {k: round(float(v), 9) for k, v in (reactor.get("outlet_kmol_per_t") or {}).items()}, out


def outlet_failures(m, ref, recs):
    """The reactor outlet must respond to the by-product split of a record that has two or more listed species."""
    pick = next((r for r in recs if len([k for k in (r.get("S_by") or {}) if k in THERMO]) >= 2), None)
    if pick is None:
        return []
    sby = {k: float(v) for k, v in pick["S_by"].items() if k in THERMO and _num(v) is not None}
    keys = sorted(sby, key=sby.get)
    swapped = dict(pick["S_by"])
    swapped[keys[0]], swapped[keys[-1]] = sby[keys[-1]], sby[keys[0]]
    if math.isclose(sby[keys[0]], sby[keys[-1]]):
        return []
    try:
        base, _ = _outlet(m, pick)
        alt, _ = _outlet(m, dict(copy.deepcopy(pick), S_by=swapped))
    except Exception as e:  # noqa: BLE001
        return [f"plant_cost fails for a record with a changed by-product split: {type(e).__name__}: {str(e)[:150]}"]
    if not base:
        return ["the reference output has no physics.reactor.outlet_kmol_per_t to carry the by-products"]
    if base == alt:
        return [f"the reactor outlet does not change when the by-product split of {pick.get('paper')}#{pick.get('idx')} "
                f"changes ({keys[0]} <-> {keys[-1]}): set the by-product flows from the record's S_by"]
    return []


def fate_failures(ref, reaction):
    phys = (ref or {}).get("physics") or {}
    b = phys.get("boundary") or {}
    nu = (reaction or {}).get("nu") or {}
    product = next((s for s, v in nu.items() if v > 0 and s != "H2O"), None)
    fate, prices = b.get("byproduct_fate") or {}, b.get("byproduct_price") or {}
    out = []
    for s, t in (b.get("out_t_per_t") or {}).items():
        if s == product or nu.get(s, 0) < 0 or (_num(t) or 0) < FATE_MIN or not _carbon(s):
            continue
        f = fate.get(s, "vented" if s == "CO2" else None)   # flue and process CO2 vented unless declared otherwise
        if f not in FATES:
            out.append(f"{s} leaves the battery limit at {float(t):.3g} t/t without physics.boundary.byproduct_fate "
                       f"(one of {list(FATES)})")
        elif f == "sold":
            p = prices.get(s) or {}
            if _num(p.get("usd_per_t")) is None or not SOURCE.search(str(p.get("source") or "")):
                out.append(f"{s} is sold: give physics.boundary.byproduct_price[{s!r}] with usd_per_t and a URL/DOI source")
    return out


def _has_deactivation(r):
    return _num(r.get("kd_h")) or _num(r.get("t_cycle_h"))


def stability_failures(m, ref, recs):
    rec = (ref or {}).get("record") or {}
    if not _has_deactivation(rec):
        return []
    faster = dict(rec)
    if _num(rec.get("kd_h")):
        faster["kd_h"] = float(rec["kd_h"]) * 2
    if _num(rec.get("t_cycle_h")):
        faster["t_cycle_h"] = float(rec["t_cycle_h"]) / 2
    try:
        c0, c1 = ref.get("cost_usd_per_t"), m.plant_cost(faster)["cost_usd_per_t"]
    except Exception as e:  # noqa: BLE001
        return [f"plant_cost fails when the reference deactivation doubles: {type(e).__name__}: {str(e)[:150]}"]
    if isinstance(c0, (int, float)) and isinstance(c1, (int, float)) and abs(c1 - c0) <= 1e-9 * max(1.0, abs(c0)):
        return ["the reference record has deactivation data but its cost does not change when the catalyst decays "
                "twice as fast: use kd_h (or t_cycle_h) through mean_activity and the regeneration design"]
    return []


def regeneration_failures(ref, recs):
    if not any(_has_deactivation(r) for r in recs):
        return []
    phys = (ref or {}).get("physics") or {}
    reg = (phys.get("reactor") or {}).get("regeneration") or {}
    if reg.get("type") not in REGEN_TYPES or not (_num(reg.get("t_cycle_h")) or 0) > 0:
        return [f"records carry deactivation data: declare physics.reactor.regeneration with type from {list(REGEN_TYPES)} "
                "and the plant t_cycle_h"]
    if reg["type"] != "periodic_replacement" and not any(u.get("type") == "regenerator" for u in phys.get("units") or []):
        return [f"regeneration type {reg['type']} needs a unit of type regenerator (burn heat and air: coke_burn)"]
    return []


def check(h, m, ref, recs, disabled=()):
    out = {"byproduct_closure": closure_failures(recs), "byproduct_fate": fate_failures(ref, getattr(m, "REACTION", {}))}
    if "selectivity" not in disabled:
        out["byproduct_outlet"] = outlet_failures(m, ref, recs)
    if "stability" not in disabled:
        out["stability_used"] = stability_failures(m, ref, recs)
        out["regeneration"] = regeneration_failures(ref, recs)
    return out
