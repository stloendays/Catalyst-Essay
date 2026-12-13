"""A23 equipment list and independent engineering accounting (user 2026-11-28: "加入自动生成设备清单，从 Agent 构建的流程、
Unit Operations、物料流和能量需求中自动识别设备，不能再依赖 Agent 手动填写设备清单。独立工程核算。").

Why (A22 blind round, nh3dec_a22_r1b/r2/r3): the A22 capital program priced a unit only when the agent's type label named
priceable equipment. Two builds put a 30 GJ/t electric heater (about 34 MW) under type "other" and it was priced at zero;
each build also wrote its own balances fields (capex_usd hard-coded to 0, electricity on a final basis in one build and on
a primary basis in another), and the evaluation read those fields.

What the harness now does for every plant_cost / reference output of an A23 build (the agent's labels and totals are not
used for pricing; they are kept in out["accounting"]["agent"] for comparison):
1 Equipment from the unit's physical fields, whatever its type or name:
    shaft power (power_GJ_per_t, shaft_power_GJ_per_t)          -> compressor (pump when the unit is a pump)
      except the fan/pump electricity of a cooling-water or air cooler (a utility, no process machine)
    refrigeration (cooling_medium "refrigeration")              -> refrigeration compressor of its electricity
    burned fuel (internal_fuel, fuel_fired, purchased_fuel, or purchased heat that is not electricity)
                                                                -> fired heater on the absorbed duty
    electricity that drives no shaft and cools nothing          -> electric process heater on its duty (Turton has no
      (not offsites/utilities, not a separator's recompression)    electric-heater correlation: priced with the fired-heater
                                                                   correlation on the absorbed duty, the same
                                                                   high-temperature heat-transfer equipment)
    recovered heat; cooling duty (also compressor intercoolers); heat duty bought as steam -> one heat exchanger each
    separation feed {kmol_per_t, P_bar} with outlets            -> separator vessels (columns: shell and trays)
    reactor: the physics reactor(s), sized by catalyst inventory or the gas-hourly-space-velocity fallback
  A unit whose fields give no item keeps the A22 type-based sizing (capex_fixed.size_unit) for that role.
2 Closures from the material and energy balance (equipment the balance needs but no unit carries):
    heat: the endothermic reactor duty must be matched by heaters (fired or electric) of at least 0.9 x the duty;
    pressure: a reactor above the fresh-feed pressure needs a pump (liquid feed) or compressor (gas feed).
  A closure item is priced and fails check_model ('equipment') so the model is completed.
3 Unit-operation audit: every top-level unitops call made while the model computed the output (model_isolation trace;
  compressor, pump, fired_heater, heat_recovery, cooling_utility, steam_generation) must appear as a physics unit with the
  same size (2 %). An unmatched call is priced as equipment; above 5 % of the plant's bare-module cost it fails the gate.
4 Pricing as A22 (capex_fixed: Turton bare module, CEPCI 2023, grass roots 1.18 sum C_BM + 0.50 sum C_BM(base), CRF 8 %/20 y
  + fixed O&M 4 %).
5 Accounting written by the harness: balances.capex_usd, capacity_t_per_y and operating_hours_per_y (task card),
  electricity_GJ_per_t (final), purchased_fuel_GJ_per_t, internal_fuel_GJ_per_t, energy_GJ_per_t (primary: purchased fuel +
  electricity / PRIMARY_EFF), each unit's purchased_energy_GJ_per_t on the same primary basis and its capex_usd;
  parts.capital; parts.energy = final electricity x electricity price + purchased fuel x fuel price (prices.json);
  cost_usd_per_t = sum of the parts.
Generic: no reaction, catalyst or plant names.
"""
import json
import math
import re
from pathlib import Path

import capex_fixed as cf

HERE = Path(__file__).resolve().parent
PRIMARY_EFF = 0.38          # electricity -> primary energy: fixed harness convention (unitops.compressor docstring example;
                            # the physics gate's floor is 0.30)
FIRED_EFF = 0.85            # absorbed / fired duty when a fired unit gives only its fuel (unitops.fired_heater default)
HEAT_CLOSE = 0.9            # heaters >= 0.9 x endothermic reactor duty (the physics gate's reaction-heat tolerance)
P_CLOSE = 1.05              # reactor above 1.05 x the fresh-feed pressure needs a feed machine
TRACE_REL = 0.02            # a traced unit operation matches a unit within 2 %
TRACE_FAIL_SHARE = 0.05     # unmatched traced equipment above 5 % of sum C_BM fails the gate
NO_MACHINE_ROLES = ("offsites", "utilities")
METHOD = ("equipment_auto (A23): equipment from unit fields, reactor, heat/pressure closures and the unit-operation trace; "
          + cf.METHOD + f"; energy: final electricity and purchased fuel, primary = fuel + electricity / {PRIMARY_EFF}")


def _n(x):
    return cf._num(x)


def _low(u, k):
    return str(u.get(k, "") or "").lower()


def _shaft(u):
    return _n(u.get("power_GJ_per_t")) or _n(u.get("shaft_power_GJ_per_t"))


def _cooling(u):
    return _n(u.get("cooling_duty_GJ_per_t"))


def _utility_cooler(u):
    """A cooling-water or air cooler: its power/electricity runs pumps and fans of the utility, not a process machine."""
    return _cooling(u) > 0 and _low(u, "cooling_medium") != "refrigeration" and _low(u, "type") != "compressor"


def _separator(u):
    return isinstance(u.get("feed"), dict) and bool(u.get("outlets")) or "separator" in _low(u, "energy_method") \
        or "psa" in _low(u, "energy_method")


def electricity(u):
    """Final electricity of a unit, GJ/t: the electricity field, else the shaft power (electric drive)."""
    return _n(u.get("electricity_GJ_per_t")) or _shaft(u)


def fuel_purchase(u):
    """Purchased fuel / heat that is not electricity, GJ/t."""
    named = _n(u.get("purchased_fuel_GJ_per_t"))
    if named:
        return named
    bought = _n(u.get("purchased_energy_GJ_per_t"))
    if bought <= 1e-12 or electricity(u) > 1e-12 or _cooling(u) > 0 or u.get("service") == "cooling":
        return 0.0
    return bought


def _burns(u):
    return _n(u.get("internal_fuel_GJ_per_t")) > 0 or _n(u.get("fuel_fired_GJ_per_t")) > 0 or fuel_purchase(u) > 0


def _absorbed(u, fuel):
    d = _n(u.get("heat_duty_GJ_per_t")) or _n(u.get("duty_GJ_per_t")) or _n(u.get("process_duty_GJ_per_t"))
    return d if d > 0 else FIRED_EFF * fuel


def _set_furnace_duty(u):
    """Keep absorbed heat distinct from the utilities that supply it."""
    if _low(u, "type") != "furnace":
        return
    internal = _n(u.get("internal_fuel_GJ_per_t"))
    fired = _n(u.get("fuel_fired_GJ_per_t"))
    duty = _absorbed(u, 0)
    legacy_power = _n(u.get("power_GJ_per_t"))
    burns_fuel = internal > 0 or fired > 0 or _n(u.get("purchased_fuel_GJ_per_t")) > 0
    explicit_zero_electricity = u.get("electricity_GJ_per_t") == 0
    duplicates_duty = math.isclose(legacy_power, duty, rel_tol=1e-9, abs_tol=1e-12)
    if (burns_fuel and duty > 0 and legacy_power > 0 and not _n(u.get("shaft_power_GJ_per_t"))
            and (explicit_zero_electricity or duplicates_duty)):
        # A fired heater can carry a legacy thermal value in the generic power field.
        u["power_GJ_per_t"] = 0.0
    fuel = fired or (internal + fuel_purchase(u))
    u["furnace_absorbed_GJ_per_t"] = duty or _absorbed(u, fuel) or electricity(u)


def _electric_heater(u, *, declared_services=False):
    electric = _n(u.get("electricity_GJ_per_t"))
    if electric <= 0 or _shaft(u) > 0 or _cooling(u) > 0 or _separator(u) or _low(u, "type") in ("compressor", "pump"):
        return False
    if _low(u, "boundary_role") not in NO_MACHINE_ROLES:
        return True
    # A utility total or fan load is not an electric process heater. A declared
    # heating service with a matching electrical input and delivered duty is.
    duty = _absorbed(u, 0)
    return (declared_services and _low(u, "service") == "heating"
            and 0 < duty <= electric * 1.000001 and not _n(u.get("recovered_heat_GJ_per_t")))


def _adsorber(u):
    if _low(u, "type") == "column" or _n(u.get("reflux_ratio")) > 0:
        return False
    labels = " ".join(_low(u, k) for k in ("type", "separation_method", "energy_method", "computed_by", "name"))
    return bool(re.search(r"\b(?:psa|vpsa|pressure swing adsorption|vacuum swing adsorption|adsorber)\b",
                          labels.replace("_", " ").replace("-", " ")))


def field_items(u, tph, *, size_knockout=False, declared_services=False):
    """{role: [(kind, size, pressure_barg, diameter, note)]} from the unit's physical fields."""
    out = {}
    feed = u.get("feed") if isinstance(u.get("feed"), dict) else {}
    P = _n(u.get("P_bar")) or _n(feed.get("P_bar")) or _n(u.get("P_in_bar")) or 1.01325
    pg = max(0.0, P - 1.01325)
    shaft = _shaft(u)
    is_pump = "pump" in _low(u, "type") or "pump" in _low(u, "name")
    if _low(u, "cooling_medium") == "refrigeration" and electricity(u) > 0:
        out["shaft"] = [("compressor", cf._kw(electricity(u), tph), 0, None, "refrigeration compressor (electricity)")]
    elif shaft > 0 and not _utility_cooler(u):
        out["shaft"] = [("pump" if is_pump else "compressor", cf._kw(shaft, tph), 0, None, "shaft power")]
    fuel = _n(u.get("internal_fuel_GJ_per_t")) + fuel_purchase(u)
    fired = _n(u.get("fuel_fired_GJ_per_t")) or fuel
    if _burns(u):
        out["heat"] = [("fired_heater", cf._kw(_absorbed(u, fired), tph), 0, None, "fired heater (fuel burned)")]
    elif _electric_heater(u, declared_services=declared_services):
        d = _n(u.get("heat_duty_GJ_per_t")) or _n(u.get("duty_GJ_per_t")) or _n(u.get("electricity_GJ_per_t"))
        out["heat"] = [("fired_heater", cf._kw(d, tph), 0, None,
                        "electric process heater (fired-heater correlation on the absorbed duty)")]
    ex = []
    for k, note in (("recovered_heat_GJ_per_t", "heat recovery exchanger"), ("cooling_duty_GJ_per_t", "cooler")):
        d = _n(u.get(k))
        if d > 0:
            ex.append(("heat_exchanger", cf._kw(d, tph) / (cf.U_KW_M2K * cf.DT_LM_K), pg, None, note))
    if "heat" not in out and not ex:
        d = _n(u.get("heat_duty_GJ_per_t")) or _n(u.get("duty_GJ_per_t"))
        if d > 0 and _low(u, "type") != "reactor":
            ex.append(("heat_exchanger", cf._kw(d, tph) / (cf.U_KW_M2K * cf.DT_LM_K), pg, None, "heater (bought heat duty)"))
    if ex:
        out["exchange"] = ex
    if size_knockout and _low(u, "type") == "knockout":
        vapor = u.get("vapor_kmol_per_t")
        n = sum(_n(x) for x in vapor.values()) if isinstance(vapor, dict) else 0.0
        n = n or _n(feed.get("kmol_per_t"))
        temperature = _n(u.get("T_K")) or _n(u.get("T_process_out_K"))
        pressure = _n(u.get("P_bar")) or _n(feed.get("P_bar")) or _n(u.get("P_in_bar"))
        if n > 0 and temperature > 0 and pressure > 0:
            volume = cf._gas_m3_per_s(n, tph, temperature, pressure) * cf.SEP_RESIDENCE_S
            out["vessel"] = [("vessel_vertical", volume, max(0, pressure - 1.01325),
                              cf._vessel_diameter(min(volume, 520.0)), "knockout vessel (one shell; separator residence basis)")]
    elif _separator(u):
        adsorber = declared_services and _adsorber(u)
        v = cf.size_unit(dict(u, type="separation"), tph, adsorber=adsorber)
        if v:
            label = "adsorber (separator vessel proxy)" if adsorber else "separator vessel"
            out["vessel"] = [(k, s, p, d, label if k != "trays" else "column trays") for k, s, p, d in v]
    return out


ROLE_OF = {"compressor": "shaft", "pump": "shaft", "fired_heater": "heat", "heat_exchanger": "exchange",
           "reactor_vessel": "reactor", "vessel_vertical": "vessel", "trays": "vessel"}


def unit_items(u, tph, *, suppressed=(), size_knockout=False, declared_services=False):
    """Field items; a unit whose fields give none keeps the A22 type-based sizing (reactor units, typed columns)."""
    f = field_items(u, tph, size_knockout=size_knockout, declared_services=declared_services)
    try:
        legacy = [] if f else cf.size_unit(u, tph)
    except Exception:  # noqa: BLE001
        legacy = []
    for kind, size, pg, dia in legacy:
        role = ROLE_OF.get(kind, "vessel")
        f.setdefault("_legacy_" + role, []).append((kind, size, pg, dia, f"A22 sizing by type '{u.get('type')}'"))
    items = []
    for role, lst in f.items():
        for kind, size, pg, dia, note in lst:
            duty_field = {"heat recovery exchanger": "recovered_heat_GJ_per_t", "cooler": "cooling_duty_GJ_per_t"}
            thermal_field = duty_field.get(note)
            if role == "heat" or note == "heater (bought heat duty)":
                thermal_field = "heat_duty_GJ_per_t"
            if (u.get("name"), thermal_field) in suppressed:
                continue
            items.append(dict(unit=u.get("name"), role=role.replace("_legacy_", ""), kind=kind, size=size, pressure_barg=pg,
                              diameter_m=dia, source="unit fields" if not role.startswith("_legacy_") else "unit type",
                              note=note))
    return items


def _reactors(physics):
    r = physics.get("reactors")
    if isinstance(r, list) and r:
        return [x for x in r if isinstance(x, dict)]
    r = physics.get("reactor")
    return [r] if isinstance(r, dict) else []


def reactor_items(physics, units, tph):
    if any(_low(u, "type") == "reactor" and cf.size_unit(u, tph) for u in units):
        return []                                    # sized from the reactor unit(s) (catalyst inventory or inlet flow)
    items = []
    for i, r in enumerate(_reactors(physics)):
        v = cf.size_unit(dict(r, type="reactor"), tph)
        for kind, size, pg, dia in v:
            items.append(dict(unit=r.get("name") or f"reactor {i + 1}", role="reactor", kind=kind, size=size,
                              pressure_barg=pg, diameter_m=dia, source="physics reactor", note="reactor vessel"))
    return items


def _basis_feeds(ws):
    try:
        b = json.loads((Path(ws) / "basis.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    out = {}
    for s, f in (b.get("feeds") or {}).items():
        try:
            out[s] = (float(f["P_bar"]["value"]), float(f["T_K"]["value"]))
        except (KeyError, TypeError, ValueError):
            pass
    return out


def closures(out, items, units, tph, ws, reactor_supplied=None):
    """Closure items and their failure messages."""
    add, fails = [], []
    physics = out.get("physics") or {}
    reactors = _reactors(physics)
    q = sum(max(0.0, _n(r.get("heat_duty_GJ_per_t"))) for r in reactors)
    heat_kw = (cf._kw(reactor_supplied, tph) if reactor_supplied is not None else
               sum(i["size"] for i in items if i["role"] == "heat"))
    need_kw = cf._kw(q, tph)
    if q > 0 and heat_kw < HEAT_CLOSE * need_kw:
        gap = need_kw - heat_kw
        fueled = any(_burns(u) for u in units)
        add.append(dict(unit=(reactors[0].get("name") if reactors else None) or "reactor heat supply", role="heat",
                        kind="fired_heater", size=gap, pressure_barg=0, diameter_m=None, source="closure: reactor heat",
                        note=("fired" if fueled else "electric") + " heater for the reactor heat no unit supplies"))
        fails.append(f"reactor heat {q:.4g} GJ/t ({need_kw:.4g} kW) has heaters of only {heat_kw:.4g} kW: the heat that "
                     f"enters the reactor needs a heating unit in physics.units (fired heater with its fuel, or electric "
                     f"heater with electricity_GJ_per_t); the harness priced the missing {gap:.4g} kW")
    feeds = _basis_feeds(ws)
    bnd = (physics.get("boundary") or {}).get("in_t_per_t") or {}
    pr = max((_n(r.get("P_bar")) for r in reactors), default=0.0)
    if pr > 0 and feeds and not any(i["role"] == "shaft" for i in items):
        low = {s: v for s, v in feeds.items() if v[0] * P_CLOSE < pr and _n(bnd.get(s)) > 0}
        for s, (pf, tf) in low.items():
            from physics_gate import formula_mw
            import unitops
            kmol = _n(bnd.get(s)) * 1000.0 / formula_mw(s)
            liquid = False
            try:
                import unitops_equipment as ue
                liquid = pf >= ue.vapor_pressure(s, tf)["P_sat_bar"]
            except Exception:  # noqa: BLE001
                liquid = False
            if liquid:
                w = unitops.pump(kmol, formula_mw(s), 650.0, pr - pf)          # generic liquid density 650 kg/m3
                kind = "pump"
            else:
                w = unitops.compressor(kmol, tf, pf, pr)["power_GJ_per_t"]
                kind = "compressor"
            add.append(dict(unit=f"{s} feed {kind}", role="shaft", kind=kind, size=cf._kw(w, tph), pressure_barg=0,
                            diameter_m=None, source="closure: feed pressure", note=f"{s} {pf:g} -> {pr:g} bar"))
            fails.append(f"fresh {s} enters at {pf:g} bar and the reactor runs at {pr:g} bar, but no unit raises the "
                         f"pressure: add the {kind} to physics.units (harness priced {cf._kw(w, tph):.4g} kW)")
    return add, fails


def _unit_sizes(units):
    """Per role, the sizes (GJ/t) physics.units carry, for the trace audit."""
    s = {"shaft": [], "heat": [], "exchange": []}
    for u in units:
        for k in ("power_GJ_per_t", "shaft_power_GJ_per_t", "electricity_GJ_per_t"):
            if _n(u.get(k)) > 0:
                s["shaft"].append(_n(u.get(k)))
        for k in ("heat_duty_GJ_per_t", "duty_GJ_per_t", "process_duty_GJ_per_t", "fuel_fired_GJ_per_t",
                  "purchased_energy_GJ_per_t", "internal_fuel_GJ_per_t"):
            if _n(u.get(k)) > 0:
                s["heat"].append(_n(u.get(k)))
        for k in ("recovered_heat_GJ_per_t", "cooling_duty_GJ_per_t", "heat_duty_GJ_per_t", "duty_GJ_per_t"):
            if _n(u.get(k)) > 0:
                s["exchange"].append(_n(u.get(k)))
    return s


def inventory_balance(calls, units, tph, engineering):
    """Check a traced inventory actually used to size a single reactor, at net or gross production."""
    reactors = [u for u in units if _low(u, "type") == "reactor"]
    if len(reactors) != 1:
        return
    u = reactors[0]
    kg = _n(u.get("catalyst_kg")) or _n(u.get("catalyst_inventory_kg"))
    used = [c for c in (calls or []) if c["role"] == "inventory" and kg > 0
            and math.isclose(kg, c["catalyst_kg"], rel_tol=1e-6)]
    if not used:
        return
    net = tph * 1000
    gross = net * _n((engineering.get("reaction") or {}).get("gross_product_t_per_t"))
    targets = [net] + ([gross] if gross > net else [])
    for c in used:
        actual = kg * c["rate_kg_per_kgcat_h"] * c["mean_activity"]
        if any(math.isclose(actual, target, rel_tol=TRACE_REL) for target in targets):
            return
    engineering["failures"].append(
        f"catalyst inventory: {kg:.5g} kg x rate x mean activity implies {actual:.5g} kg product/h. "
        f"Net design output is {net:.5g} kg/h. Pass production=capacity_t_per_y*1000/hours_per_y "
        "(or gross production), rate in kg product/kg catalyst/h, deactivation as mean activity. "
        "Do not divide production by the rate before calling catalyst_inventory.")


def trace_audit(calls, units, tph):
    """Unit operations the model computed that no physics unit carries: (items, messages)."""
    have = _unit_sizes(units)
    seen, items, msgs = set(), [], []
    for c in calls or []:
        if c["role"] == "inventory":
            continue
        key = (c["function"], round(c["GJ_per_t"], 9))
        if key in seen:
            continue
        seen.add(key)
        q = c["GJ_per_t"]
        vals = have.get(c["role"], [])
        sums = vals + [a + b for i, a in enumerate(vals) for b in vals[i + 1:]]     # one call split over two units
        cand = [x for x in (q, c.get("alt_GJ_per_t")) if x]     # a fired heater may be recorded by duty or by fuel fired
        if any(abs(x - v) <= TRACE_REL * max(x, v) for x in cand for v in sums):
            continue
        if c["function"] in ("compressor", "pump"):
            kind, size = c["function"], cf._kw(q, tph)
        elif c["function"] == "fired_heater":
            kind, size = "fired_heater", cf._kw(q, tph)
        else:
            kind, size = "heat_exchanger", cf._kw(q, tph) / (cf.U_KW_M2K * cf.DT_LM_K)
        items.append(dict(unit=f"{c['function']}() call", role=c["role"], kind=kind, size=size, pressure_barg=0,
                          diameter_m=None, source="unit-operation trace", note=f"{c['function']}() {q:.4g} GJ/t"))
        msgs.append(f"{c['function']}() computed {q:.4g} GJ/t but no unit in physics.units carries it")
    return items, msgs


def price(items):
    cbm = cbm0 = 0.0
    for it in items:
        if it["kind"] == "trays":
            c = c0 = cf._tray_cost(it["size"], it["pressure_barg"])
            info = dict(kind="sieve trays", size=it["size"], unit=f"m2 x {it['pressure_barg']} trays", parallel=1)
        else:
            if it["size"] <= 0:
                it.update(bare_module_usd=0.0, base_usd=0.0)
                continue
            c, c0, notes, info = cf._cost(it["kind"], it["size"], it["pressure_barg"], it["diameter_m"])
            it["notes"] = notes
        it.update(bare_module_usd=c, base_usd=c0, unit_of_size=info.get("unit"), parallel=info.get("parallel"))
        cbm += c
        cbm0 += c0
    return cbm, cbm0


def _prices(ws):
    for p in (Path(ws) / "prices.json", HERE / "prices.json"):
        try:
            pr = json.loads(p.read_text(encoding="utf-8")).get("prices") or {}
        except (OSError, ValueError):
            continue

        def get(*names):
            for n in names:
                v = pr.get(n)
                if isinstance(v, dict) and isinstance(v.get("value"), (int, float)):
                    return float(v["value"]), str(v.get("unit", ""))
            return None, ""
        pe, ue = get("electricity")
        pf, _ = get("natural_gas", "fuel_gas")
        if pe is None:
            continue
        pe_gj = pe / 3.6 if "mwh" in ue.lower() else pe / 0.0036 if "kwh" in ue.lower() else pe
        return pe_gj, pf
    return None, None


def account(out, ws, hours_per_y=8000.0, capacity_t_per_y=None, calls=None, *, furnace_duty=False,
            engineering=None, suppressed=(), size_knockout=False, declared_services=False):
    """Replace capital, energy and the balance fields of one plant_cost output by the harness accounting (in place)."""
    if not isinstance(out, dict) or out.get("accounting"):
        return out
    bal = out.setdefault("balances", {})
    parts = out.setdefault("parts", {})
    physics = out.get("physics") or {}
    units = physics.get("units") or []
    cap = _n(capacity_t_per_y) or _n(bal.get("capacity_t_per_y"))
    if cap <= 0 or not units:
        raise ValueError("harness accounting needs a capacity (task card or balances.capacity_t_per_y) and physics.units")
    tph = cap / hours_per_y
    agent = dict(parts=dict(parts), cost_usd_per_t=out.get("cost_usd_per_t"),
                 balances={k: bal.get(k) for k in ("capex_usd", "energy_GJ_per_t", "capacity_t_per_y", "operating_hours_per_y")},
                 unit_capex={u.get("name"): u.get("capex_usd") for u in units},
                 unit_purchased={u.get("name"): u.get("purchased_energy_GJ_per_t") for u in units})
    if furnace_duty:
        for u in units:
            _set_furnace_duty(u)
    if engineering is not None:
        for u in units:
            # A24 energy comes from the explicit carrier fields. The primary-energy total is derived below.
            purchased = _n(u.get("purchased_fuel_GJ_per_t"))
            power = electricity(u)
            if _n(u.get("purchased_energy_GJ_per_t")) > 1e-6 and not (purchased or power):
                engineering["failures"].append(f"{u['name']}: declare purchased fuel or final electricity explicitly")
            u["purchased_energy_GJ_per_t"] = purchased
    items = [it for u in units for it in unit_items(u, tph, suppressed=suppressed, size_knockout=size_knockout,
                                                   declared_services=declared_services)]
    if size_knockout:
        sized_knockouts = {i["unit"] for i in items if i["role"] == "vessel"}
        for u in units:
            if _low(u, "type") == "knockout" and u["name"] not in sized_knockouts:
                engineering["failures"].append(
                    f"{u['name']}: knockout sizing needs vapor_kmol_per_t or feed.kmol_per_t, plus temperature and pressure")
    items += reactor_items(physics, units, tph)
    add, fails = closures(out, items, units, tph, ws, (engineering or {}).get("reactor_supplied_GJ_per_t"))
    if declared_services and engineering is not None:
        inventory_balance(calls, units, tph, engineering)
    titems, tmsgs = trace_audit(calls, units, tph)
    items += add
    cbm, cbm0 = price(items)
    tb, _ = price(titems)
    traced_share = tb / cbm if cbm else 0.0
    warnings = []
    if tmsgs:
        # material (> 5 % of sum C_BM): priced and fails the gate; otherwise a warning, not priced (the call may be a
        # trial or a unit split differently, and pricing it would count it twice)
        if traced_share > TRACE_FAIL_SHARE:
            items += titems
            cbm, cbm0 = price(items)
            fails.extend([f"unit-operation trace ({100 * traced_share:.1f} % of the bare-module cost): " + m for m in tmsgs[:5]])
        else:
            warnings.extend([f"unit-operation trace ({100 * traced_share:.1f} % of the bare-module cost, not priced): " + m
                             for m in tmsgs[:5]])
    total = cf.TOTAL_MODULE * cbm + cf.AUXILIARY * cbm0
    # capital of each physics unit: its own items; closure / trace items go to the unit that takes their role
    names = [u.get("name") for u in units]
    per = {n: 0.0 for n in names}
    reactor_unit = next((u.get("name") for u in units if _low(u, "type") == "reactor"), names[0])
    for it in items:
        n = it["unit"] if it["unit"] in per else reactor_unit
        bare = it.get("bare_module_usd", 0.0)
        if engineering is not None:
            it["installed_usd"] = cf.TOTAL_MODULE * bare + cf.AUXILIARY * it.get("base_usd", 0.0)
            per[n] += it["installed_usd"]
        else:
            per[n] += bare
    for u in units:
        denominator = total if engineering is not None else cbm
        share = per[u.get("name")] / denominator if denominator else 0.0
        u["capex_usd"] = total * share
        u["capex_basis"] = dict(method="size_based", correlation="Turton bare module (equipment_auto, A23)",
                                cost_year=cf.COST_YEAR, installed=True, installation_factor=1.0, share=share,
                                size_basis="; ".join(f"{i['kind']} {i['size']:.4g} {i.get('unit_of_size') or ''} ({i['source']})"
                                                     for i in items if (i['unit'] if i['unit'] in per else reactor_unit) == u.get("name"))
                                or "no own equipment", source="Turton et al. 5e App. A; grass roots eq. 7.13-7.15")
    # energy on one basis
    elec = fuel = internal = 0.0
    for u in units:
        e, f = electricity(u), fuel_purchase(u)
        elec += e
        fuel += f
        internal += _n(u.get("internal_fuel_GJ_per_t"))
        u["purchased_energy_GJ_per_t"] = f + e / PRIMARY_EFF
    pe_gj, pf = _prices(ws)
    old_cap, old_en = _n(parts.get("capital")), _n(parts.get("energy"))
    parts["capital"] = cf.capital_usd_per_t(total, cap)
    if pe_gj is not None:
        parts["energy"] = elec * pe_gj + fuel * (pf or 0.0)
    if engineering is not None and "catalyst" in engineering:
        parts["catalyst"] = engineering["catalyst"]["usd_per_t_product"]
    if engineering is not None and (feed := engineering.get("fresh_feed")):
        feed["agent_usd_per_t_product"] = agent["parts"].get("feed")
        if feed["complete"]:
            parts["feed"] = feed["usd_per_t_product"]
    out["cost_usd_per_t"] = sum(_n(v) for v in parts.values())
    bal.update(capex_usd=total, capacity_t_per_y=cap, operating_hours_per_y=hours_per_y, electricity_GJ_per_t=elec,
               purchased_fuel_GJ_per_t=fuel, internal_fuel_GJ_per_t=internal,
               energy_GJ_per_t=sum(u["purchased_energy_GJ_per_t"] for u in units))
    unsized = [f"{u.get('name')}: {cf.missing_fields(u)}" for u in units
               if cf.missing_fields(u) and not any(i["unit"] == u.get("name") for i in items)]
    out["capex_program"] = dict(grass_roots_usd=total, bare_module_usd=cbm, unsized=unsized,
                                capital_usd_per_t=parts["capital"], agent_capital_usd_per_t=old_cap, method=METHOD)
    out["accounting"] = dict(
        method=METHOD, primary_efficiency=PRIMARY_EFF, grass_roots_usd=total, bare_module_usd=cbm,
        **({"furnace_capex_basis": "absorbed_duty"} if furnace_duty else {}),
        capex_usd_per_t_y=total / cap,
        equipment=[{k: (round(v, 6) if isinstance(v, float) else v) for k, v in i.items()} for i in items],
        energy=dict(electricity_final_GJ_per_t=elec, purchased_fuel_GJ_per_t=fuel, internal_fuel_GJ_per_t=internal,
                    primary_GJ_per_t=bal["energy_GJ_per_t"], electricity_price_usd_per_GJ=pe_gj, fuel_price_usd_per_GJ=pf),
        failures=fails, warnings=warnings, agent=agent,
        differences=dict(capital_usd_per_t=parts["capital"] - old_cap, energy_usd_per_t=_n(parts.get("energy")) - old_en))
    if engineering is not None:
        out["accounting"]["engineering"] = engineering
    return out
