"""A36.1 oxidation pack: checks for reactors fed with oxygen (ODHE, OCM, selective oxidation). Inactive when the
reactor feed holds no O2, so the hydrogenation and dehydrogenation reactions are unchanged.

1 flammability: the reactor feed (physics.reactor.feed_mol_frac at T_K, P_bar) must lie outside the flammable zone
  (unitops_equipment.flammability), or the reactor declares flammability_basis {"measures": ..., "source": URL/DOI}
  (for example distributed O2 feed, fluidised bed, membrane O2 supply) with a published precedent.
2 heat removal: an O2-fed reactor whose adiabatic temperature rise over the declared conversion exceeds
  ADIABATIC_LIMIT_K must declare physics.reactor.heat_removal {"type": one of HEAT_REMOVAL, ...}; a single adiabatic bed
  is refused. Wall-cooled types give U_W_m2K and coolant_T_K (use unitops_equipment.cooled_multitubular).
3 oxygen supply: O2 is either bought over the fence (boundary inlet O2, priced from prices.json) or made in an on-site
  air separation unit with its power (unitops_equipment.air_separation), not both; an ASU unit needs power_GJ_per_t > 0.
"""
import math
import re

import development_gate
from physics_gate import species_thermo

VERSION = "A36.1"
ADIABATIC_LIMIT_K = 150.0
HEAT_REMOVAL = ("multitubular_molten_salt", "multitubular_boiling_water", "staged_adiabatic_with_interstage_cooling",
                "fluidized_bed", "membrane_distributed_oxygen", "chemical_looping")
ASU_NAME = re.compile(r"air separation|\basu\b|cryogenic oxygen", re.I)
SOURCE = re.compile(r"https?://|10\.\d{4,9}/")
O2_MIN = 0.005


def on(h):
    v = getattr(h, "amendment", "") or ""
    major, _, minor = v.partition(".")
    return development_gate.at_least(v, 37) or (major == "A36" and minor.isdecimal() and int(minor) >= 1)


PROMPT = """
A36.1 oxidation reactors (only when the reactor feed holds O2; lookup_api documents the three functions named here):
- keep the reactor feed outside the flammable zone: check physics.reactor.feed_mol_frac at the reactor T_K and P_bar with
  unitops_equipment.flammability (dilute with steam or recycle gas below the LOC, or stay fuel-rich beyond the UFL). A
  design inside the zone needs physics.reactor.flammability_basis {"measures": "...", "source": "<URL or DOI>"} with a
  published precedent (distributed O2 feed, fluidised bed, membrane).
- a strongly exothermic oxidation (adiabatic rise > 150 K) needs physics.reactor.heat_removal {"type": one of
  multitubular_molten_salt, multitubular_boiling_water, staged_adiabatic_with_interstage_cooling, fluidized_bed,
  membrane_distributed_oxygen, chemical_looping}; wall-cooled types add U_W_m2K and coolant_T_K
  (unitops_equipment.cooled_multitubular sizes the tubes; credit the raised steam).
- oxygen is bought (boundary inlet O2 at the prices.json oxygen price) or made on site (unitops_equipment.air_separation
  for the power, a cited capital cost), never both.
"""


def adiabatic_rise(reactor):
    """K: reaction heat over the heat capacity of the reactor inlet at its temperature (None when not computable)."""
    q = reactor.get("heat_duty_GJ_per_t")
    inlet = reactor.get("inlet_kmol_per_t") or {}
    T = float(reactor.get("T_K") or 0)
    if not isinstance(q, (int, float)) or not inlet or T <= 0 or q >= 0:
        return None
    cp = 0.0
    for s, n in inlet.items():
        try:
            h1, _ = species_thermo(s, T + 0.5)
            h0, _ = species_thermo(s, T - 0.5)
        except (ValueError, KeyError):
            return None
        cp += float(n) * (h1 - h0)            # J/K per t product (kmol x J/mol/K x 1000 / 1000)
    return -q * 1e9 / (cp * 1000) if cp > 0 else None


def check(ref):
    """{name: [messages]} for the reference plant (empty lists when the reactor has no O2 feed)."""
    import unitops_equipment as ue
    phys = (ref or {}).get("physics") or {}
    reactor = phys.get("reactor") or {}
    feed = reactor.get("feed_mol_frac") or {}
    out = {"flammability": [], "oxidation_heat_removal": [], "oxygen_supply": []}
    if float(feed.get("O2") or 0) < O2_MIN:
        return out
    try:
        f = ue.flammability(feed, float(reactor["T_K"]), float(reactor["P_bar"]))
        basis = reactor.get("flammability_basis") or {}
        if f["inside"] and not (basis.get("measures") and SOURCE.search(str(basis.get("source") or ""))):
            out["flammability"].append(
                f"reactor feed is inside the flammable zone at {reactor['T_K']} K, {reactor['P_bar']} bar: fuel "
                f"{f['fuel_pct']} %, O2 {f['o2_pct']} % (LFL {f['LFL_pct']}, UFL {f['UFL_air_pct']}, LOC {f['LOC_pct']} %). "
                "Dilute below the LOC, go fuel-rich beyond the UFL, or declare physics.reactor.flammability_basis with "
                "measures and a published source")
    except (KeyError, ValueError, TypeError) as e:
        out["flammability"].append(f"flammability of the reactor feed could not be evaluated: {e}")
    rise = adiabatic_rise(reactor)
    hr = reactor.get("heat_removal") or {}
    if rise is not None and rise > ADIABATIC_LIMIT_K:
        typ = hr.get("type")
        if typ not in HEAT_REMOVAL:
            out["oxidation_heat_removal"].append(
                f"adiabatic temperature rise {rise:.0f} K > {ADIABATIC_LIMIT_K:.0f} K for an O2-fed reactor: declare "
                f"physics.reactor.heat_removal type from {list(HEAT_REMOVAL)} (a single adiabatic bed runs away)")
        elif typ.startswith("multitubular") and not all(isinstance(hr.get(k), (int, float)) for k in ("U_W_m2K", "coolant_T_K")):
            out["oxidation_heat_removal"].append("wall-cooled heat_removal needs numeric U_W_m2K and coolant_T_K "
                                                 "(size with unitops_equipment.cooled_multitubular)")
    bought = float(((phys.get("boundary") or {}).get("in_t_per_t") or {}).get("O2") or 0) > 0
    asu = [u for u in phys.get("units") or [] if ASU_NAME.search(f"{u.get('name', '')} {u.get('type', '')} "
                                                                  f"{u.get('function', '')}")]
    if bought and asu:
        out["oxygen_supply"].append(f"oxygen is bought at the battery limit and also made in {asu[0].get('name')}: "
                                    "choose one supply")
    for u in asu:
        if not float(u.get("power_GJ_per_t") or u.get("purchased_energy_GJ_per_t") or 0) > 0:
            out["oxygen_supply"].append(f"{u.get('name')}: an air separation unit needs its power "
                                        "(unitops_equipment.air_separation)")
    return out
