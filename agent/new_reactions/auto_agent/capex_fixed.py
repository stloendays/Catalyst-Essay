"""A22 fixed capital program (user 2026-11-27: "把资本估算也改成程序化的"). Generic: no reaction, catalyst or plant names.

Why: three builds of one reaction put the same plant at 117, 149 and 272 USD/t of capital because each took a different
published plant total, scale exponent and per-unit share. Here the harness sizes every unit from the physical quantities
the model already computes and prices it with one set of correlations, so capital differs between builds only when the
plants differ.

Method (Turton et al., Analysis, Synthesis and Design of Chemical Processes, 5th ed., ch. 7 and App. A; the correlations
are those of unitops_equipment.turton_cost):
- size of each physics unit (per year of operation at the capacity and hours of the plant):
    compressor, pump    shaft power (power_GJ_per_t, else electricity_GJ_per_t) -> kW
    fired heater        absorbed duty (heat_duty_GJ_per_t, else duty_GJ_per_t, else process_duty_GJ_per_t) -> kW
    heat exchanger      area = duty / (U dT_lm), U = 0.10 kW m-2 K-1 and dT_lm = 30 K for every service (one rule
                        for all builds; duty = heat, recovered or cooling duty, the largest)
    reactor             vertical vessel of the catalyst volume (catalyst_kg / 800 kg m-3) x 1.25; without catalyst_kg
                        the inlet gas volume flow at T, P over a space velocity of 5000 h-1 (normal m3)
    separation          two vertical vessels each of 60 s of the inlet gas volume flow at its pressure
    column              (distillation, absorption, stripping: 'stages' given, or a column-like name) shell of a
                        vertical vessel, diameter from the vapour flow (feed x (1 + reflux_ratio, default 1.5)) at
                        1.0 m s-1, height 0.6 m per actual tray (stages / 0.7) + 4 m; sieve trays from Turton Table A.1
                        (K = 2.9949, 0.4465, 0.3961 on tray area, F_BM = 1)
Sizing contract (A22 check 'capital_sizing'): compressor/pump power_GJ_per_t; fired heater/regenerator heat_duty_GJ_per_t
(or duty_GJ_per_t); exchanger/cooler/condenser/knockout a duty field; reactor catalyst_kg (or catalyst_inventory_kg) or
inlet_kmol_per_t; separation and column feed {kmol_per_t, P_bar}, columns also stages. A priceable unit that cannot be
sized fails check_model with the missing field named.
- a unit above the correlation range is split into equal parallel units; below the range it is costed at the lower
  limit scaled by (size / lower limit)^0.6;
- vessel pressure factor from P (gauge, capped below 100 barg with a note) and the diameter of a vessel with L/D = 3;
  carbon steel; compressors and fired heaters at base conditions (Turton App. A);
- bare-module costs escalated with CEPCI to COST_YEAR; grass-roots capital = 1.18 x sum(C_BM) + 0.50 x sum(C_BM at base
  pressure) (Turton eq. 7.13-7.15: contingency and fees, auxiliary facilities);
- annual capital charge = grass-roots capital x (CRF + fixed O&M) / capacity, CRF at 8 %/y over 20 y, fixed O&M 4 %/y.
Units of other types (offsites, utilities without power or duty) carry no equipment of their own: the grass-roots
factor covers them. The harness applies this to every plant_cost output (wrap): parts['capital'], balances['capex_usd'],
each unit's capex_usd and capex_basis.
"""
import math

COST_YEAR = 2023
U_KW_M2K, DT_LM_K = 0.10, 30.0
CAT_DENSITY, VESSEL_ALLOWANCE = 800.0, 1.25
GHSV_FALLBACK = 5000.0
SEP_RESIDENCE_S, SEP_VESSELS = 60.0, 2
LD = 3.0
DISCOUNT, LIFE_Y, FIXED_OM = 0.08, 20, 0.04
TOTAL_MODULE, AUXILIARY = 1.18, 0.50
METHOD = (f"capex_fixed (A22): Turton 5e bare-module correlations, CEPCI {COST_YEAR}, grass roots = {TOTAL_MODULE} x "
          f"sum C_BM + {AUXILIARY} x sum C_BM(base), CRF {DISCOUNT:.0%}/{LIFE_Y} y + fixed O&M {FIXED_OM:.0%}")


def crf(i=DISCOUNT, n=LIFE_Y):
    return i * (1 + i) ** n / ((1 + i) ** n - 1)


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _kw(gj_per_t, t_per_h):
    return gj_per_t * t_per_h * 1e9 / 3600.0 / 1e3


def _gas_m3_per_s(kmol_per_t, t_per_h, T_K, P_bar):
    n = sum(_num(v) for v in (kmol_per_t or {}).values()) if isinstance(kmol_per_t, dict) else _num(kmol_per_t)
    return n * t_per_h / 3600.0 * 8.314462618 * T_K / (P_bar * 1e5) * 1e3


def _cost(kind, size, pressure_barg=0.0, diameter_m=None):
    """(C_BM, C_BM at base pressure, notes) in COST_YEAR USD for one equipment item of any size."""
    import unitops_equipment as ue
    k1, k2, k3, lo, hi, unit, b1, b2 = ue.COST_TABLE[kind]
    notes = []
    n = max(1, math.ceil(size / hi)) if size > hi else 1
    each = size / n
    scale = 1.0
    if each < lo:
        scale = (each / lo) ** 0.6
        each = lo
    vessel = kind.startswith("vessel") or kind == "reactor_vessel"
    p = 0.0
    if vessel and pressure_barg > 0:
        p = min(pressure_barg, 99.0)
        if pressure_barg > 99.0:
            notes.append(f"pressure {pressure_barg:.0f} barg beyond the vessel correlation; costed at 99 barg")
    kw = dict(pressure_barg=p, diameter_m=diameter_m) if (vessel and p > 0) else {}
    full = ue.turton_cost(kind, each, cost_year=COST_YEAR, **kw)["capex_usd"]
    base = ue.turton_cost(kind, each, cost_year=COST_YEAR)["capex_usd"]
    if n > 1:
        notes.append(f"{n} parallel units of {each:.4g} {unit}")
    return n * full * scale, n * base * scale, notes, dict(kind=kind, size=size, unit=unit, parallel=n)


def _vessel_diameter(volume_m3):
    return (4 * volume_m3 / (math.pi * LD)) ** (1 / 3)


TRAY = (2.9949, 0.4465, 0.3961, 0.07, 12.3)        # Turton Table A.1 sieve trays, tray area m2
COLUMN_WORDS = ("column", "splitter", "distill", "absorber", "stripper", "fractionat")
PRICEABLE = ("compressor", "pump", "furnace", "fired_heater", "heater", "boiler", "regenerator", "heat_exchanger", "cooler",
             "condenser", "reboiler", "knockout", "reactor", "separation", "column")


def _tray_cost(area_m2, n_trays):
    """Bare-module cost of n sieve trays of one area, COST_YEAR USD (F_BM = 1, quantity factor 1 for >= 20 trays)."""
    import unitops_equipment as ue
    k1, k2, k3, lo, hi = TRAY
    a = min(max(area_m2, lo), hi)
    scale = (area_m2 / hi) if area_m2 > hi else 1.0
    lg = math.log10(a)
    fq = 1.0 if n_trays >= 20 else 10 ** (0.4771 + 0.0816 * math.log10(max(n_trays, 1)) - 0.3473 * math.log10(max(n_trays, 1)) ** 2)
    return n_trays * fq * 10 ** (k1 + k2 * lg + k3 * lg * lg) * scale * ue.cepci(COST_YEAR)["index"] / 397.0


def _feed(u):
    f = u.get("feed") if isinstance(u.get("feed"), dict) else {}
    n = f.get("kmol_per_t", u.get("feed_kmol_per_t", u.get("kmol_per_t")))
    return n, _num(f.get("P_bar") or u.get("P_bar") or u.get("P_in_bar"))


def missing_fields(u):
    """'' when the unit can be sized (or carries no equipment of its own); otherwise what is missing."""
    typ = str(u.get("type", "")).lower()
    name = str(u.get("name", "")).lower()
    kind = "column" if (typ in ("separation", "column") and (u.get("stages") or any(w in name for w in COLUMN_WORDS))) else typ
    if kind not in PRICEABLE and not any(w in name for w in ("compressor", "furnace", "fired")):
        return ""
    if size_unit(u, 1.0):
        return ""
    need = {"compressor": "power_GJ_per_t", "pump": "power_GJ_per_t", "reactor": "catalyst_kg or inlet_kmol_per_t",
            "separation": "feed {kmol_per_t, P_bar}", "column": "feed {kmol_per_t, P_bar} and stages"}
    return need.get(kind, "heat_duty_GJ_per_t (or duty_GJ_per_t)")


def size_unit(u, t_per_h, *, adsorber=False):
    """[(turton kind, size, pressure_barg, diameter)] for one physics unit; [] when it carries no own equipment."""
    typ = str(u.get("type", "")).lower()
    name = str(u.get("name", "")).lower()
    P = _num(u.get("P_bar") or (u.get("feed") or {}).get("P_bar") or u.get("P_in_bar") or 1.01325) or 1.01325
    T = _num(u.get("T_K") or 600.0) or 600.0
    power = _num(u.get("power_GJ_per_t")) or _num(u.get("electricity_GJ_per_t"))
    if typ == "compressor" or "compressor" in name:
        return [("compressor", _kw(power, t_per_h), 0, None)] if power > 0 else []
    if typ == "pump":
        return [("pump", _kw(power, t_per_h), 0, None)] if power > 0 else []
    if typ in ("furnace", "fired_heater", "heater", "boiler", "regenerator") or "fired" in name or "furnace" in name:
        duty = _num(u.get("heat_duty_GJ_per_t")) or _num(u.get("duty_GJ_per_t")) or _num(u.get("process_duty_GJ_per_t"))
        return [("fired_heater", _kw(duty, t_per_h), 0, None)] if duty > 0 else []
    if typ in ("heat_exchanger", "cooler", "heater_exchanger", "condenser", "reboiler", "knockout"):
        duty = max(_num(u.get("heat_duty_GJ_per_t")), _num(u.get("duty_GJ_per_t")), _num(u.get("recovered_heat_GJ_per_t")),
                   _num(u.get("cooling_duty_GJ_per_t")))
        area = _kw(duty, t_per_h) / (U_KW_M2K * DT_LM_K)
        return [("heat_exchanger", area, max(0.0, P - 1.01325), None)] if area > 0 else []
    if typ == "reactor":
        cat = _num(u.get("catalyst_kg")) or _num(u.get("catalyst_inventory_kg"))
        if cat > 0:
            vol = cat / CAT_DENSITY * VESSEL_ALLOWANCE
        else:
            n_in = u.get("inlet_kmol_per_t") or {}
            n = sum(_num(v) for v in n_in.values()) if isinstance(n_in, dict) else _num(n_in)
            vol = n * t_per_h * 22.414 / GHSV_FALLBACK * VESSEL_ALLOWANCE
        if vol <= 0:
            return []
        return [("reactor_vessel", vol, max(0.0, P - 1.01325), _vessel_diameter(min(vol, 520.0)))]
    if typ in ("separation", "column"):
        n, Pf = _feed(u)
        Pf = Pf or P
        q = _gas_m3_per_s(n, t_per_h, min(T, 400.0), Pf) if n else 0.0
        if q <= 0:
            return []
        Pg = max(0.0, Pf - 1.01325)
        # Adsorption cycle steps are not equilibrium trays. Keep the existing
        # gas separation vessel proxy even when the cycle reports a stage count.
        if not adsorber and (u.get("stages") or any(w in name for w in COLUMN_WORDS)):
            stages = _num(u.get("stages"))
            if stages <= 0:
                return []
            qv = q * (1 + (_num(u.get("reflux_ratio")) or 1.5))
            area = qv / 1.0
            trays = max(1, math.ceil(stages / 0.7))
            height = 0.6 * trays + 4.0
            vol = area * height
            return [("vessel_vertical", vol, Pg, math.sqrt(4 * min(area, 520.0 / height) / math.pi)),
                    ("trays", area, trays, None)]
        vol = q * SEP_RESIDENCE_S
        return [("vessel_vertical", vol, Pg, _vessel_diameter(min(vol, 520.0)))] * SEP_VESSELS
    return []


def plant_capex(units, capacity_t_per_y, hours_per_y):
    t_per_h = capacity_t_per_y / hours_per_y
    rows, cbm, cbm0, notes = [], 0.0, 0.0, []
    for u in units:
        items = size_unit(u, t_per_h)
        uc, uc0, sizes = 0.0, 0.0, []
        for kind, size, pg, dia in items:
            if kind == "trays":                      # (trays, area, number, None)
                c = c0 = _tray_cost(size, pg)
                nts, info = [], dict(kind="sieve trays", size=size, unit="m2 x %d trays" % pg, parallel=1)
            else:
                c, c0, nts, info = _cost(kind, size, pg, dia)
            uc += c
            uc0 += c0
            sizes.append(info)
            notes += [f"{u.get('name')}: {x}" for x in nts]
        rows.append(dict(name=u.get("name"), type=u.get("type"), bare_module_usd=uc, sizes=sizes))
        cbm += uc
        cbm0 += uc0
    total = TOTAL_MODULE * cbm + AUXILIARY * cbm0
    share = {r["name"]: (r["bare_module_usd"] / cbm if cbm else 0.0) for r in rows}
    return dict(grass_roots_usd=total, bare_module_usd=cbm, bare_module_base_usd=cbm0, units=rows, unit_share=share,
                notes=notes, method=METHOD, cost_year=COST_YEAR)


def capital_usd_per_t(grass_roots_usd, capacity_t_per_y):
    return grass_roots_usd * (crf() + FIXED_OM) / capacity_t_per_y


def apply(out, hours_per_y=8000.0):
    """Replace the capital of one plant_cost output by the fixed program (in place); returns the output."""
    bal = out.setdefault("balances", {})
    cap = _num(bal.get("capacity_t_per_y"))
    units = ((out.get("physics") or {}).get("units")) or []
    if cap <= 0 or not units:
        raise ValueError("capital program needs balances.capacity_t_per_y and physics.units")
    res = plant_capex(units, cap, hours_per_y)
    total = res["grass_roots_usd"]
    old = _num((out.get("parts") or {}).get("capital"))
    new = capital_usd_per_t(total, cap)
    parts = out.setdefault("parts", {})
    parts["capital"] = new
    out["cost_usd_per_t"] = _num(out.get("cost_usd_per_t")) - old + new
    bal["capex_usd"] = total
    for u in units:
        share = res["unit_share"].get(u.get("name"), 0.0)
        u["capex_usd"] = total * share
        u["capex_basis"] = dict(method="size_based", correlation="Turton bare module (capex_fixed)", cost_year=COST_YEAR,
                                installed=True, installation_factor=1.0, share=share,
                                size_basis="; ".join(f"{s['kind']} {s['size']:.4g} {s['unit']}" for r in res["units"]
                                                     if r["name"] == u.get("name") for s in r["sizes"]) or "no own equipment",
                                source="Turton et al. 5e App. A; grass roots eq. 7.13-7.15", unit_share=share)
    unsized = [f"{u.get('name')}: {missing_fields(u)}" for u in units if missing_fields(u)]
    out["capex_program"] = dict(grass_roots_usd=total, bare_module_usd=res["bare_module_usd"], unsized=unsized,
                                capital_usd_per_t=new, agent_capital_usd_per_t=old, notes=res["notes"][:10],
                                method=METHOD)
    return out


def wrap(m, hours_per_y=8000.0):
    """Make m.plant_cost and m.reference return the program's capital (idempotent)."""
    if getattr(m, "_capex_fixed", False):
        return m
    pc, rf = m.plant_cost, m.reference

    def plant_cost(rec):
        return apply(pc(rec), hours_per_y)

    def reference():
        return apply(rf(), hours_per_y)
    m.plant_cost, m.reference = plant_cost, reference
    m._capex_fixed = True
    return m
