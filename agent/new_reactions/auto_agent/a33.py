"""A33 (user 2026-12-05: "做 A33，改完重新跑完整流程，要确保结果很好，完整"), from the A32 campaign.

1. Internal fuel is burned before heat is bought (Douglas 1988 level 5; Smith 2016 ch. 15; unitops.fired_heater already
   burns internal fuel first, but only the fuel a model passes to it). pdh_a32_d1 exported its hydrogen-rich gas
   without credit (8.9 GJ/t of fuel value) while its charge heater bought 28.7 GJ/t of fuel, so purchased energy was
   34 GJ/t against the 18 GJ/t development target; nh3dec_a32_r1 let its PSA tail gas (4.6 GJ/t) leave and bought
   24 GJ/t of electric heat; meoh_a32_r2 vented 133 GJ/t of H2 and CO and bought fuel for its heaters.
   internal_fuel_first fails when the reference plant lets fuel value leave the battery limit unburned (boundary
   outlets minus what its own heaters burn) while it buys process heat (purchased fuel, or electricity into a heating
   duty), both above FUEL_MIN_GJ_PER_T.
2. Reactants are not thrown away. meoh_a32_r2 purged 77 % of its CO2 and 82 % of its H2 (reference 5,097 USD/t against
   1,117-1,611 for the other two builds); ch4_a31_d2 purged 23 % of both reactants (2,571 USD/t against 1,868 and
   1,876 for the other development builds). reactant_loss fails when more than LOSS_MAX of a fresh reactant leaves the
   battery limit unreacted and unburned: recycle and purge only what inerts or by-products require.
3. Report numbers printed by the harness count as result numbers. report.md prints derived values such as a
   counterfactual difference that no result file holds; meoh_a32_r2 quoted that difference (-3295.501 USD/t), was
   refused twice and lost its close-out. The note now tells the agent to delete or replace a number, not reformat it.
4. run_analysis converts the reference record's selectivity and activity to numbers before its elasticity probe
   (meoh_a32_r2 read its reference record from records.csv as strings: TypeError in b_run_analysis).
"""
import json
import re
from pathlib import Path

import development_gate
import unitops

VERSION = "A33"
FUEL_MIN_GJ_PER_T = 1.0
LOSS_MAX = 0.10
SHAFT_TYPES = {"pump", "compressor", "blower", "expander", "turbine"}


def on(h):
    return development_gate.at_least(getattr(h, "amendment", ""), 33)


def _num(u, k):
    v = u.get(k)
    return float(v) if isinstance(v, (int, float)) else 0.0


def heat_bought(u):
    """Process heat one unit buys, GJ/t: purchased fuel, or electricity into a heating duty (not shaft work, not a
    cooler)."""
    fuel = _num(u, "purchased_fuel_GJ_per_t")
    if not fuel and str(u.get("type", "")).lower() in {"furnace", "fired_heater"}:
        fuel = max(0.0, _num(u, "purchased_energy_GJ_per_t") - _num(u, "electricity_GJ_per_t"))
    electric = 0.0
    if (_num(u, "heat_duty_GJ_per_t") > 0 and _num(u, "power_GJ_per_t") <= 0 and _num(u, "cooling_duty_GJ_per_t") <= 0
            and str(u.get("type", "")).lower() not in SHAFT_TYPES):
        electric = _num(u, "electricity_GJ_per_t")
    return fuel + electric


def _boundary(ref):
    ph = (ref or {}).get("physics") or {}
    b = ph.get("boundary") or {}
    return ph.get("units") or [], b.get("in_t_per_t") or {}, b.get("out_t_per_t") or {}


def fuel_leaving(out_t, product):
    """Fuel value of what leaves the battery limit, GJ/t, by species (the product's own tonne excluded)."""
    rows = {}
    for s, t in out_t.items():
        mass = float(t or 0) - (1.0 if s == product else 0.0)
        if mass > 1e-9 and s in unitops.LHV_MJ_PER_KG:
            rows[s] = mass * unitops.LHV_MJ_PER_KG[s]
    return rows


def internal_fuel_failures(ref, reaction):
    units, _, out_t = _boundary(ref)
    if not units or not out_t:
        return []
    leaving = fuel_leaving(out_t, (reaction or {}).get("product"))
    burned = sum(_num(u, "internal_fuel_GJ_per_t") for u in units)
    unburned = sum(leaving.values()) - burned
    buyers = {u.get("name"): heat_bought(u) for u in units}
    buyers = {k: v for k, v in buyers.items() if v > 1e-6}
    bought = sum(buyers.values())
    if unburned < FUEL_MIN_GJ_PER_T or bought < FUEL_MIN_GJ_PER_T:
        return []
    species = ", ".join(f"{s} {v:.3g}" for s, v in sorted(leaving.items(), key=lambda x: -x[1]))
    who = ", ".join(f"{k} {v:.3g}" for k, v in sorted(buyers.items(), key=lambda x: -x[1]))
    return [f"reference: {unburned:.3g} GJ/t of fuel value leaves the battery limit unburned ({species} GJ/t) while the "
            f"plant buys {bought:.3g} GJ/t of process heat ({who}). Burn the internal fuel first: route the purge, "
            "tail gas or off-gas to the fired heater and pass its value, internal_fuel_available_GJ_per_t="
            "unitops.stream_lhv(stream), to unitops.fired_heater; buy only the remainder. Exporting fuel without a "
            "price while buying heat is not a design option"]


def reactant_loss_failures(ref, reaction):
    units, in_t, out_t = _boundary(ref)
    if not in_t:
        return []
    burned = sum(_num(u, "internal_fuel_GJ_per_t") for u in units)
    bad = []
    for s, v in ((reaction or {}).get("nu") or {}).items():
        fed, left = float(in_t.get(s, 0) or 0), float(out_t.get(s, 0) or 0)
        if v >= 0 or fed <= 0 or left <= 0:
            continue
        lhv = unitops.LHV_MJ_PER_KG.get(s)
        if lhv and burned >= left * lhv:          # what leaves is accounted as fuel the plant burns itself
            continue
        if left / fed > LOSS_MAX:
            bad.append(f"reference: {left / fed:.0%} of the fresh {s} ({left:.4g} of {fed:.4g} t/t product) leaves the "
                       f"battery limit unreacted. Recycle it and purge only what inerts or by-products require: make the "
                       "purge (or recovery) fraction a design variable in optimize_design and let cost choose it; a "
                       "purge that discards more than 10 % of a reactant is not cost-optimal")
    return bad


def reference_failures(ref, reaction):
    return {"internal_fuel_first": internal_fuel_failures(ref, reaction),
            "reactant_loss": reactant_loss_failures(ref, reaction)}


# ---------------------------------------------------------------- report numbers printed by the harness
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def harness_report_numbers(ws):
    """Numbers in the harness-rendered part of report.md (the agent's own field texts removed)."""
    ws = Path(ws)
    p = ws / "report.md"
    if not p.exists():
        return []
    text = p.read_text(encoding="utf-8", errors="replace")
    try:
        fields = json.loads((ws / "report_fields.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        fields = {}
    for v in (fields or {}).values():
        if isinstance(v, str) and v.strip():
            text = text.replace(v.strip(), " ")
    out = []
    for m in _NUM.finditer(text.replace(",", "")):
        try:
            out.append(float(m.group(0)))
        except ValueError:
            pass
    return out


NUMBER_NOTE = ("these numbers are in no result file and not in the harness-written part of report.md: delete them or "
               "replace them with a number those files print (rounding, percent, K/degC and 10^3k prefixes are matched). "
               "Rewriting the same value in another format does not help; until the field changes, finish is refused")

PROMPT = """
A33 design checks on the reference plant (check_model):
- internal_fuel_first: fuel value (purge, tail gas, off-gas, by-product gas) must not leave the battery limit unburned
  while the plant buys process heat; burn it in the fired heater (unitops.fired_heater, internal fuel first).
- reactant_loss: no more than 10 % of a fresh reactant may leave unreacted; recycle and size the purge for inerts.
Report fields may quote numbers from the result files and from the harness-written part of report.md.
"""
