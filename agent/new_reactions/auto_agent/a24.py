"""A24 physical closure and catalyst pricing for new plant builds."""

import math
from collections import defaultdict
from functools import lru_cache

from physics_gate import _number, formula_elements, formula_mw
from unitops import reaction_heat, stream_lhv

A24 = "A24"
FLOW_TOL = 0.01
MIN_DUTY = 1e-6
THERMAL_FIELDS = ("heat_duty_GJ_per_t", "recovered_heat_GJ_per_t", "cooling_duty_GJ_per_t")


def _close(a, b, *, rel=FLOW_TOL, absolute=1e-6):
    return abs(a - b) <= max(absolute, rel * max(abs(a), abs(b)))


@lru_cache(maxsize=256)
def _heat_per_kmol(nu, temperature):
    return reaction_heat(dict(nu), 1, temperature)


def _selectivity(reactor, actual, n_paths):
    basis = reactor["selectivity_basis"]
    kind = basis["kind"]
    if not isinstance(basis.get("source"), str) or not basis["source"].strip():
        raise ValueError("selectivity_basis.source needs evidence or a model assumption explanation")
    if kind == "stoichiometric":
        if n_paths != 1 or not _close(actual, 1):
            raise ValueError("stoichiometric selectivity requires a single reaction path")
    elif kind == "measured":
        for field, abs_tol in (("T_K", 0.5), ("P_bar", 0.05)):
            measured = _number(basis[field], positive=True)
            applied = reactor[field]
            if not _close(applied, measured, rel=0, absolute=abs_tol):
                raise ValueError(f"measured selectivity {field} {measured:g} differs from reactor {applied:g}; "
                                 "use a supported transfer model or an explicit sensitivity assumption")
        if not _close(_number(basis["value"], 0), actual):
            raise ValueError("measured selectivity disagrees with the reaction extents")
    elif kind == "assumed":
        lo, hi = (_number(basis[field], 0) for field in ("low", "high"))
        if not 0 <= lo <= actual <= hi <= 1 or lo == hi:
            raise ValueError("assumed selectivity needs a nonzero interval in [0, 1] containing the modeled value")
    elif kind == "model":
        for field in ("T_K", "P_bar"):
            lo, hi = (_number(v, positive=True) for v in basis[f"valid_{field}"])
            if not lo <= reactor[field] <= hi:
                raise ValueError(f"selectivity model outside its {field} domain [{lo:g}, {hi:g}]")
    else:
        raise ValueError("selectivity_basis.kind must be measured, model, assumed or stoichiometric")
    return dict(basis, actual_key_selectivity=actual)


def reactor_balance(reactor, reaction):
    """Recompute all species and net reaction heat from explicit, element-balanced paths."""
    t = _number(reactor["T_K"], positive=True)
    _number(reactor["P_bar"], positive=True)
    key = reaction["key"]
    inlet = {s: _number(v, 0) for s, v in reactor["inlet_kmol_per_t"].items()}
    outlet = {s: _number(v, 0) for s, v in reactor["outlet_kmol_per_t"].items()}
    total_in = sum(inlet.values())
    if total_in <= 0 or inlet.get(key, 0) <= 0:
        raise ValueError("reactor inlet must have positive flow and contain the key reactant")
    fractions = reactor["feed_mol_frac"]
    if any(not _close(_number(fractions.get(s, 0), 0), inlet.get(s, 0) / total_in)
           for s in fractions.keys() | inlet.keys()):
        raise ValueError("reactor inlet_kmol_per_t disagrees with feed_mol_frac")
    paths = reactor["reaction_paths"]
    if not isinstance(paths, list) or not paths or paths[0]["nu"] != reaction["nu"]:
        raise ValueError("reaction_paths must start with the REACTION.nu primary path")
    change = defaultdict(float)
    duties = []
    extents = []
    for i, path in enumerate(paths, 1):
        nu = path["nu"]
        if not isinstance(nu, dict) or not nu:
            raise ValueError(f"reaction path {i} needs a nonempty nu")
        extent = _number(path["extent_kmol_per_t"], 0)
        atoms = defaultdict(float)
        for species, coeff in nu.items():
            _number(coeff)
            change[species] += coeff * extent
            for element, count in formula_elements(species).items():
                atoms[element] += coeff * count
        if not (any(v < 0 for v in nu.values()) and any(v > 0 for v in nu.values())) or any(
                abs(v) > 1e-8 for v in atoms.values()):
            raise ValueError(f"reaction path {i} stoichiometry is not element-balanced")
        duties.append(_heat_per_kmol(tuple(sorted(nu.items())), t) * extent)
        extents.append(extent)
    for s in inlet.keys() | outlet.keys() | change.keys():
        predicted = inlet.get(s, 0) + change.get(s, 0)
        if not _close(predicted, outlet.get(s, 0)):
            raise ValueError(f"reactor {s} flow {outlet.get(s, 0):.5g} vs {predicted:.5g} kmol/t from all extents")
    used = -change[key]
    primary_used = -reaction["nu"][key] * extents[0]
    if used <= 0 or not _close(_number(reactor["per_pass_conversion"], 0), used / inlet[key]):
        raise ValueError("reactor per_pass_conversion must equal total key consumption over all paths")
    selectivity = primary_used / used
    if not 0 < selectivity <= 1 + 1e-9:
        raise ValueError("primary-path selectivity must be within (0, 1]")
    q = sum(duties)
    stated = _number(reactor["heat_duty_GJ_per_t"])
    # This field is net chemical duty at reactor temperature. Sensible/latent utilities belong in the unit ledger.
    if not _close(q, stated, rel=.03, absolute=.02):
        raise ValueError(f"net reactor heat {q:.5g} GJ/t from path duties {duties} vs declared {stated:.5g} GJ/t")
    product = reaction["product"]
    gross = change[product] * formula_mw(product) / 1000
    if gross < .99:
        raise ValueError(f"reactor forms only {gross:.5g} t {product}/t delivered product")
    return dict(path_count=len(paths), heat_GJ_per_t=q, path_heat_GJ_per_t=duties, gross_product_t_per_t=gross,
                primary_conversion=primary_used / inlet[key], total_key_conversion=used / inlet[key],
                selectivity=_selectivity(reactor, min(selectivity, 1.0), len(paths)))


def fuel_balance(units, flowsheet):
    """Tie each internal fuel debit to a named flowsheet stream and its actual combustible species."""
    flow = {s["name"]: s for s in flowsheet.get("streams", [])}
    by_name = {u["name"]: u for u in units}
    used = defaultdict(float)
    for u in units:
        claimed = _number(u.get("internal_fuel_GJ_per_t", 0), 0)
        purchase = _number(u.get("purchased_fuel_GJ_per_t", 0), 0)
        _number(u.get("electricity_GJ_per_t", 0), 0)
        fired = u.get("fuel_fired_GJ_per_t")
        if fired is not None and not _close(_number(fired, 0), claimed + purchase):
            raise ValueError(f"{u['name']} total fired fuel must equal internal plus purchased fuel")
        if claimed + purchase > MIN_DUTY:
            absorbed = _number(u.get("heat_duty_GJ_per_t", 0), 0)
            if absorbed <= MIN_DUTY or absorbed > (claimed + purchase) * (1 + FLOW_TOL):
                raise ValueError(f"{u['name']} needs absorbed heat bounded by its available fired fuel")
        if claimed <= MIN_DUTY and not u.get("fuel_from_streams_GJ_per_t"):
            continue
        uses = u["fuel_from_streams_GJ_per_t"]
        if not _close(claimed, sum(_number(v, 0) for v in uses.values())):
            raise ValueError(f"{u['name']} internal fuel must equal the sum of its named stream debits")
        for name, debit in uses.items():
            stream = flow.get(name, {})
            if stream.get("to") != u["name"] or stream.get("from") not in by_name:
                raise ValueError(f"fuel stream {name!r} must connect a process source to {u['name']} in flowsheet.json")
            used[name] += debit
    available = {}
    for name, debit in used.items():
        stream = flow[name]
        source = by_name[stream["from"]]
        material = source["material_outlets_kmol_per_t"][name]
        if not isinstance(material, dict) or set(material) - set(stream["species"]):
            raise ValueError(f"fuel stream {name!r} needs species flows consistent with flowsheet.json")
        material = {s: _number(v, 0) for s, v in material.items()}
        if source.get("outlets"):
            # Separators already return reconciled molar outlets. Bind the fuel stream to that output.
            outlet = next((o for o in source["outlets"] if o.get("stream_name") == name), None)
            if outlet is None:
                raise ValueError(f"separator {source['name']} must tag its fuel outlet with stream_name={name!r}")
            mols = _number(outlet["kmol_per_t"], 0)
            fractions = outlet["mol_frac"]
            if any(not _close(material.get(s, 0), mols * _number(fractions.get(s, 0), 0))
                   for s in material.keys() | fractions.keys()):
                raise ValueError(f"fuel stream {name!r} does not match its separator outlet")
        available[name] = stream_lhv(material)
        if debit > available[name] + max(MIN_DUTY, FLOW_TOL * available[name]):
            raise ValueError(f"{name!r} burns {debit:.5g} GJ/t but its stream LHV is {available[name]:.5g} GJ/t")
    return dict(available_GJ_per_t=available, used_GJ_per_t=dict(used))


def thermal_owners(physics, reaction_result):
    """Map thermal fields to physical equipment owners, using explicit identity rather than equal duty alone."""
    refs = defaultdict(list)
    missing = []
    owners = physics.get("thermal_service_owners", {})
    units = physics["units"]
    for u in units:
        aliases = u.get("thermal_service_ids", {})
        for field in THERMAL_FIELDS:
            if field == "heat_duty_GJ_per_t" and u.get("type") == "reactor":
                continue
            duty = _number(u.get(field, 0), 0)
            if duty > MIN_DUTY:
                service_id = aliases.get(field)
                if not isinstance(service_id, str) or not service_id.strip():
                    missing.append(f"{u['name']}.{field}")
                    continue
                refs[service_id].append((u["name"], field, duty))
    problems = [f"{', '.join(missing)}: each needs a thermal_service_ids entry"] if missing else []
    problems.extend(f"thermal service {service_id!r} needs a declared owner"
                    for service_id in refs if service_id not in owners)
    if problems:
        raise ValueError("; ".join(problems))
    suppressed, recovered = set(), 0.0
    for service_id, fields in refs.items():
        owner = owners[service_id]
        loc = owner["unit"], owner["field"]
        match = [q for unit, field, q in fields if (unit, field) == loc]
        if len(match) != 1:
            raise ValueError(f"thermal service {service_id!r} must have exactly one declared owner")
        for unit, field, duty in fields:
            if not _close(duty, match[0]):
                raise ValueError(f"thermal service {service_id!r} has inconsistent duty at {unit}.{field}")
            if (unit, field) != loc:
                suppressed.add((unit, field))
        if owner.get("source") == "reaction_heat":
            recovered += match[0]
    if reaction_result:
        released = max(0, -reaction_result["heat_GJ_per_t"])
        if recovered > released + max(.02, .03 * released):
            raise ValueError(f"reaction heat allocated to recovery {recovered:.5g} exceeds available {released:.5g} GJ/t")
    return suppressed


def catalyst_cost(physics, rec, params, prices, *, fixed_prices=False):
    """Price each element once at its wt percent. Preserve older builds' price assumptions on replay."""
    replacement = _number(physics["catalyst_replacement_kg_per_t"], 0)
    if "components" not in rec:
        raise ValueError("catalyst record must include components as [element, wt_pct or null] pairs")
    base = prices["catalyst_support_and_manufacturing"]
    price_per_kg = _table_price(base, "catalyst_support_and_manufacturing")
    details = []
    for element, loading in rec["components"]:
        loading_parameter = f"catalyst.assumed_loading_wt_pct.{element}"
        loading_missing = loading is None
        if loading_missing:
            if loading_parameter not in params:
                loading_parameter = "catalyst.default_loading_wt_pct"
            loading = params.get(loading_parameter)
        if loading is None:
            raise ValueError(f"missing {element} loading; declare an element-specific or default wt% assumption")
        wt = _number(loading, 0)
        key = f"metal_{element}"
        assumption_key = f"catalyst.assumed_price_usd_per_kg.{element}"
        entry = prices.get(key)
        if wt == 0:
            cost = 0.0
        elif entry is not None:
            cost = _table_price(entry, key)
        elif fixed_prices:
            raise ValueError(f"{key} absent from prices.json; flag the missing element for table review. "
                             "Do not substitute another item or change the composition.")
        elif assumption_key in params:
            cost = _number(params[assumption_key], positive=True)
        else:
            raise ValueError(f"{element} absent from prices.json; declare {assumption_key} with a sourced range")
        price_per_kg += wt / 100 * cost
        details.append(dict(element=element, wt_pct=wt, loading_assumed=loading_missing,
                            loading_parameter=loading_parameter if loading_missing else None,
                            usd_per_kg_element=cost, price_assumed=wt > 0 and entry is None,
                            price_parameter=assumption_key if wt > 0 and entry is None else None,
                            source=(entry or {}).get("source")))
    if sum(item["wt_pct"] for item in details) > 100 + 1e-8:
        raise ValueError("contained metal loadings add up to more than 100 wt%")
    return dict(replacement_kg_per_t=replacement, usd_per_kg_catalyst=price_per_kg, metals=details,
                usd_per_t_product=price_per_kg * replacement, support_source=base.get("source"))


def _table_price(entry, key):
    if entry.get("unit", "").lower() != "usd/kg":
        raise ValueError(f"{key} price must use USD/kg")
    return _number(entry["value"], 0)


def diagnose(out, reaction, rec, params, prices, flowsheet, *, fixed_prices=False):
    """Keep independently diagnosed failures visible in check_model, without losing other checks."""
    physics = out["physics"]
    result = {"failures": []}
    try:
        result["reaction"] = reactor_balance(physics["reactor"], reaction)
        recovery = _number(out["operating"]["product_recovery"], 0)
        calculated = min(1.0, 1 / result["reaction"]["gross_product_t_per_t"])
        if not 0 < recovery <= 1 or not _close(recovery, calculated):
            raise ValueError(f"operating.product_recovery {recovery:.5g} vs {calculated:.5g} from gross product")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        result["failures"].append(f"reaction closure: {exc}")
    try:
        result["fuel"] = fuel_balance(physics["units"], flowsheet)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        result["failures"].append(f"fuel closure: {exc}")
    suppressed = set()
    try:
        suppressed = thermal_owners(physics, result.get("reaction"))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        result["failures"].append(f"thermal services: {exc}")
    try:
        result["catalyst"] = catalyst_cost(physics, rec, params, prices, fixed_prices=fixed_prices)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        result["failures"].append(f"catalyst price: {exc}")
    return result, suppressed


LEGACY_PRICING = """  For missing loading or an unpriced element use a bounded, sourced assumption in PARAMS/sources.csv under
  catalyst.assumed_loading_wt_pct.<element>, catalyst.default_loading_wt_pct or
  catalyst.assumed_price_usd_per_kg.<element>. Include reference()['record'] when reference() builds its own output.
"""
FIXED_PRICING = """  For missing loading use a bounded, sourced assumption in PARAMS/sources.csv under
  catalyst.assumed_loading_wt_pct.<element> or catalyst.default_loading_wt_pct.
  Use prices.json metal_<element> for contained elements. Flag missing keys. Never substitute a support charge,
  change the composition or set a price.
  Include reference()['record'] when reference() builds its own output.
"""
PROMPT = """
A24 engineering checks on reference() and plant_cost(rec):
- physics.reactor: give inlet_kmol_per_t and outlet_kmol_per_t as species maps. reaction_paths is a list of
  {nu, extent_kmol_per_t}, starting with REACTION.nu. Include each active secondary pathway. per_pass_conversion is
  total key reactant consumed / inlet key flow. heat_duty_GJ_per_t is the net chemical duty at reactor T_K, including
  every path (positive endothermic). Report sensible and latent duties on the physical units. selectivity_basis
  has kind and source. 'measured' also needs value, T_K and P_bar and applies only near its measurement conditions.
  'model' cites the transfer model and declares valid_T_K and valid_P_bar as [low, high].
  'assumed' needs low and high for an explicit scenario.
  'stoichiometric' explains why one path is sufficient. Do not treat selectivity from different pressure as measured
  at plant conditions. Assess the physically plausible side products during the mechanism stage.
- Each internal fuel consumer must set fuel_from_streams_GJ_per_t {flowsheet stream: debit}. Its process source unit
  must set material_outlets_kmol_per_t {stream: {species: kmol/t}} and separators tag that outlet with stream_name.
  Route the material stream to the consumer in flowsheet.json. Purchased and internal fuel are separate. Recovered
  reaction heat is a thermal service, never internal combustible fuel.
- For each positive heat_duty_GJ_per_t, recovered_heat_GJ_per_t or cooling_duty_GJ_per_t on a utility/processing
  unit, assign thermal_service_ids {field: service_id}. For each ID declare physics.thermal_service_owners
  {service_id: {unit, field, source}}. Use source='reaction_heat' for net reactor heat reclaimed. Share an ID across
  reports of the same duty; the owner is the unit providing the physical exchanger/heater. Independent duties,
  including equal-sized ones, get different IDs. Report refrigeration where it consumes power.
- Return physics.catalyst_replacement_kg_per_t and keep record.components as [element, wt_pct or null]; 1 means
  1 wt%, and 0.2 means 0.2 wt%. The harness uses the complete fixed USD/kg table and recalculates parts.catalyst.
""" + LEGACY_PRICING + """- Return effective product_recovery in operating, based on recovered product divided by gross product formed.
- With the atomic layer enabled, declare ATOMIC.rate_source with method 'mkm_steady_state' or
  'analytical_approximation' and a basis explaining the rate actually used for the descriptor sweep.
"""
