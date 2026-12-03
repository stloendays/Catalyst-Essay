"""Empirical correlations for constants the literature does not report (A19, user 2026-11-26: "文献中确实缺乏的常数可以使用一些
常见的经验公式得到，你可以在模块中提前收集").

Generic property, transport, kinetic and cost estimates with their source, applicability and a stated error band. The
agent calls estimate_constant(method, inputs); the result is logged in estimates.json with an id, and a sources.csv row
that uses it reads: type=assumption, source=correlation:<method>, location=estimates.json#<id>, value/low/high from the
estimate (a unit-prefix factor 10^k is allowed). The error band therefore enters run_sensitivity like any assumption
range. No reaction or catalyst identity is used anywhere in this file.

SI units unless the input name says otherwise: K, bar, J/mol, m3/mol, m2/s, kg/mol.
"""
import hashlib
import json
import math
from pathlib import Path

R = 8.314462618          # J/mol/K
KB = 1.380649e-23        # J/K
H_PLANCK = 6.62607015e-34  # J s
PRAUSNITZ = "Poling, Prausnitz and O'Connell, The Properties of Gases and Liquids, 5th ed., McGraw-Hill (2001)"
ESTIMATES_FILE = "estimates.json"
DB_URL = "https://github.com/CalebBell/chemicals#"


def _lk_f(tr):
    f0 = 5.92714 - 6.09648 / tr - 1.28862 * math.log(tr) + 0.169347 * tr ** 6
    f1 = 15.2518 - 15.6875 / tr - 13.4721 * math.log(tr) + 0.43577 * tr ** 6
    return f0, f1


def riedel_dHvap_Tb(Tb_K, Tc_K, Pc_bar):
    tbr = Tb_K / Tc_K
    return {"dHvap_J_mol": 1.093 * R * Tc_K * tbr * (math.log(Pc_bar) - 1.013) / (0.930 - tbr)}


def watson_dHvap(dHvap1_J_mol, T1_K, T2_K, Tc_K):
    return {"dHvap_J_mol": dHvap1_J_mol * ((1 - T2_K / Tc_K) / (1 - T1_K / Tc_K)) ** 0.38}


def trouton_dHvap(Tb_K):
    return {"dHvap_J_mol": 88.0 * Tb_K}


def lee_kesler_psat(T_K, Tc_K, Pc_bar, omega):
    f0, f1 = _lk_f(T_K / Tc_K)
    return {"Psat_bar": Pc_bar * math.exp(f0 + omega * f1)}


def lee_kesler_omega(Tb_K, Tc_K, Pc_bar):
    f0, f1 = _lk_f(Tb_K / Tc_K)
    return {"omega": (math.log(1.01325 / Pc_bar) - f0) / f1}


def rackett_liquid_volume(T_K, Tc_K, Pc_bar, Zc):
    v = R * Tc_K / (Pc_bar * 1e5) * Zc ** (1 + (1 - T_K / Tc_K) ** (2 / 7))
    return {"V_m3_mol": v}


def pitzer_virial_Z(T_K, P_bar, Tc_K, Pc_bar, omega):
    tr, pr = T_K / Tc_K, P_bar / Pc_bar
    b0, b1 = 0.083 - 0.422 / tr ** 1.6, 0.139 - 0.172 / tr ** 4.2
    return {"Z": 1 + (b0 + omega * b1) * pr / tr}


def fuller_diffusivity(T_K, P_bar, MA_g_mol, MB_g_mol, sum_vA, sum_vB):
    mab = 2 / (1 / MA_g_mol + 1 / MB_g_mol)
    d_cm2 = 0.00143 * T_K ** 1.75 / (P_bar * mab ** 0.5 * (sum_vA ** (1 / 3) + sum_vB ** (1 / 3)) ** 2)
    return {"D_m2_s": d_cm2 * 1e-4}


def knudsen_diffusivity(T_K, pore_diameter_m, M_kg_mol):
    return {"DK_m2_s": pore_diameter_m / 3 * math.sqrt(8 * R * T_K / (math.pi * M_kg_mol))}


def effective_diffusivity(D_m2_s, DK_m2_s, porosity, tortuosity=3.0):
    return {"De_m2_s": porosity / tortuosity / (1 / D_m2_s + 1 / DK_m2_s)}


def tst_prefactor(T_K):
    return {"A_s_inv": KB * T_K / H_PLANCK}


def clausius_clapeyron_psat(T_K, Tb_K, dHvap_J_mol):
    return {"Psat_bar": 1.01325 * math.exp(-dHvap_J_mol / R * (1 / T_K - 1 / Tb_K))}


def six_tenths_capex(cost1_usd, capacity1, capacity2, exponent=0.6):
    return {"cost_usd": cost1_usd * (capacity2 / capacity1) ** exponent}


def _rel(p):
    return lambda inp, out, v: (v * (1 - p), v * (1 + p))


def _z_band(inp, out, v):
    d = abs(1 - v) * 0.2
    return v - d, v + d


def _tortuosity_band(inp, out, v):
    if "tortuosity" in inp:                      # measured or stated tortuosity: no extra band
        return v, v
    f = effective_diffusivity(inp["D_m2_s"], inp["DK_m2_s"], inp["porosity"], 6.0)["De_m2_s"]
    g = effective_diffusivity(inp["D_m2_s"], inp["DK_m2_s"], inp["porosity"], 2.0)["De_m2_s"]
    return f, g


def _exponent_band(inp, out, v):
    a = six_tenths_capex(inp["cost1_usd"], inp["capacity1"], inp["capacity2"], 0.4)["cost_usd"]
    b = six_tenths_capex(inp["cost1_usd"], inp["capacity1"], inp["capacity2"], 0.8)["cost_usd"]
    return min(a, b, v), max(a, b, v)


def _tr_below(lo, hi, T="T_K"):
    def check(inp):
        tr = inp[T] / inp["Tc_K"]
        return [] if lo < tr < hi else [f"reduced temperature {tr:.3f} outside {lo}-{hi}"]
    return check


def _fuller_check(inp):
    return [] if inp["P_bar"] <= 10 else ["Fuller is a low-pressure correlation (P <= 10 bar); scale D ~ 1/P with care"]


def _z_check(inp):
    z = pitzer_virial_Z(**inp)["Z"]
    return [] if z >= 0.8 else [f"Z = {z:.3f} < 0.8: the truncated virial equation is outside its range; use a cubic EOS"]


# method: (function, primary output, unit, band, source, applicability, check)
CORRELATIONS = {
    "riedel_dHvap_Tb": (riedel_dHvap_Tb, "dHvap_J_mol", "J/mol", _rel(0.05), PRAUSNITZ + ", ch. 7 (Riedel)",
                        "enthalpy of vaporisation at the normal boiling point from Tb, Tc, Pc", _tr_below(0, 1, "Tb_K")),
    "watson_dHvap": (watson_dHvap, "dHvap_J_mol", "J/mol", _rel(0.05), PRAUSNITZ + ", ch. 7 (Watson, exponent 0.38)",
                     "enthalpy of vaporisation moved from T1 to T2 below Tc", _tr_below(0, 1, "T2_K")),
    "trouton_dHvap": (trouton_dHvap, "dHvap_J_mol", "J/mol", _rel(0.15), "Trouton's rule, 88 J/mol/K x Tb",
                      "non-associating liquids; use Riedel when Tc and Pc are known", lambda inp: []),
    "lee_kesler_psat": (lee_kesler_psat, "Psat_bar", "bar", _rel(0.10), PRAUSNITZ + ", ch. 7 (Lee-Kesler)",
                        "vapour pressure from Tc, Pc and acentric factor, 0.3 < Tr < 1", _tr_below(0.3, 1)),
    "lee_kesler_omega": (lee_kesler_omega, "omega", "1", _rel(0.10), PRAUSNITZ + ", ch. 2 (Lee-Kesler)",
                         "acentric factor from Tb, Tc and Pc", _tr_below(0.3, 1, "Tb_K")),
    "rackett_liquid_volume": (rackett_liquid_volume, "V_m3_mol", "m3/mol", _rel(0.05), PRAUSNITZ + ", ch. 4 (Rackett)",
                              "saturated liquid molar volume below Tc", _tr_below(0, 1)),
    "pitzer_virial_Z": (pitzer_virial_Z, "Z", "1", _z_band, PRAUSNITZ + ", ch. 4 (Pitzer second virial correlation)",
                        "gas compressibility at low to moderate pressure (Z >= 0.8)", _z_check),
    "fuller_diffusivity": (fuller_diffusivity, "D_m2_s", "m2/s", _rel(0.10),
                           "Fuller, Schettler and Giddings, Ind. Eng. Chem. 58 (1966) 18; " + PRAUSNITZ + ", ch. 11",
                           "binary gas diffusivity at low pressure; sum_vA/sum_vB are the atomic diffusion volume sums",
                           _fuller_check),
    "knudsen_diffusivity": (knudsen_diffusivity, "DK_m2_s", "m2/s", _rel(0.10),
                            "kinetic theory, D_K = (d_pore/3) (8RT/(pi M))^0.5",
                            "pore diffusion when the pore diameter is below the mean free path", lambda inp: []),
    "effective_diffusivity": (effective_diffusivity, "De_m2_s", "m2/s", _tortuosity_band,
                              "parallel-pore model, De = (porosity/tortuosity) (1/D + 1/D_K)^-1; tortuosity 2-6 when not "
                              "measured (Satterfield, Mass Transfer in Heterogeneous Catalysis, 1970)",
                              "pellet effective diffusivity", lambda inp: []),
    "tst_prefactor": (tst_prefactor, "A_s_inv", "1/s", lambda inp, out, v: (v / 100, v * 100),
                      "transition-state theory, A = kB T / h (Eyring 1935); band x/100 to x100 for the activation entropy",
                      "pre-exponential factor of an elementary surface step without a reported value", lambda inp: []),
    "clausius_clapeyron_psat": (clausius_clapeyron_psat, "Psat_bar", "bar", _rel(0.10),
                                "Clausius-Clapeyron with constant enthalpy of vaporisation from the normal boiling point",
                                "vapour pressure near Tb", lambda inp: []),
    "six_tenths_capex": (six_tenths_capex, "cost_usd", "USD", _exponent_band,
                         "capacity scaling C2 = C1 (S2/S1)^n, n = 0.6 (0.4-0.8); Peters, Timmerhaus and West, Plant "
                         "Design and Economics for Chemical Engineers, 5th ed. (2003), ch. 6",
                         "same equipment type and cost year; capacity ratio within 0.1-10", lambda inp: (
                             [] if 0.1 <= inp["capacity2"] / inp["capacity1"] <= 10 else ["capacity ratio outside 0.1-10"])),
}


def catalogue():
    """Compact list for the agent."""
    import inspect
    return [dict(method=k, inputs=list(inspect.signature(v[0]).parameters), output=f"{v[1]} [{v[2]}]", source=v[4],
                 applicability=v[5]) for k, v in CORRELATIONS.items()]


def estimate(ws, method, inputs):
    """Evaluate one correlation, log it in estimates.json and return the sources.csv row to use."""
    if method not in CORRELATIONS:
        raise ValueError(f"unknown method {method}; list_correlations shows the methods")
    fn, key, unit, band, source, applicability, check = CORRELATIONS[method]
    inputs = {k: float(v) for k, v in (inputs or {}).items()}
    out = fn(**inputs)
    v = out[key]
    lo, hi = band(inputs, out, v)
    if not all(math.isfinite(x) for x in (v, lo, hi)):
        raise ValueError("non-finite estimate; check the inputs and units")
    eid = hashlib.sha256(json.dumps([method, inputs], sort_keys=True).encode()).hexdigest()[:10]
    rec = dict(id=eid, method=method, inputs=inputs, outputs=out, value=v, low=min(lo, hi), high=max(lo, hi), unit=unit,
               source=source, applicability=applicability, warnings=check(inputs))
    p = Path(ws) / ESTIMATES_FILE
    log = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    log[eid] = rec
    p.write_text(json.dumps(log, indent=1), encoding="utf-8")
    return dict(rec, sources_row=dict(type="assumption", source=f"correlation:{method}",
                                      location=f"{ESTIMATES_FILE}#{eid}", value=v, low=rec["low"], high=rec["high"],
                                      unit=unit, note=source))


PROPERTIES = ("Tc_K", "Pc_bar", "omega", "Tb_K", "Tm_K", "MW", "Hf_gas_J_mol", "Gf_gas_J_mol", "Hvap_Tb_J_mol",
              "Hvap_J_mol",
              "Cp_gas_J_mol_K", "Psat_bar", "Zc", "Vc_m3_mol")
T_DEPENDENT = ("Cp_gas_J_mol_K", "Psat_bar", "Hvap_J_mol")


def lookup(ws, species, properties, T_K=None):
    """Pure-component data from the open chemicals/thermo database (github.com/CalebBell/chemicals, MIT). Each value
    is logged in estimates.json (kind database) so a sources.csv row can cite it."""
    import chemicals
    from chemicals import identifiers
    try:
        cas = identifiers.CAS_from_any(str(species))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"species not found in the database: {species} ({e})") from e
    props = [p for p in (properties or PROPERTIES)]
    unknown = [p for p in props if p not in PROPERTIES]
    if unknown:
        raise ValueError(f"unknown properties {unknown}; available {list(PROPERTIES)}")
    if any(p in T_DEPENDENT for p in props) and not T_K:
        raise ValueError("Cp_gas_J_mol_K, Psat_bar and Hvap_J_mol need T_K")

    def value(p):
        c = chemicals
        if p == "Tc_K":
            return c.critical.Tc(cas)
        if p == "Pc_bar":
            v = c.critical.Pc(cas)
            return None if v is None else v / 1e5
        if p == "omega":
            return c.acentric.omega(cas)
        if p == "Tb_K":
            return c.phase_change.Tb(cas)
        if p == "Tm_K":
            return c.phase_change.Tm(cas)
        if p == "MW":
            return c.elements.molecular_weight(c.elements.simple_formula_parser(identifiers.search_chemical(cas).formula))
        if p == "Hf_gas_J_mol":
            return c.reaction.Hfg(cas)
        if p == "Gf_gas_J_mol":
            return c.reaction.Gfg(cas)
        if p == "Zc":
            return c.critical.Zc(cas)
        if p == "Vc_m3_mol":
            return c.critical.Vc(cas)
        from thermo import Chemical
        if p == "Hvap_Tb_J_mol":
            tb = c.phase_change.Tb(cas)
            return None if tb is None else Chemical(cas, T=tb).Hvapm
        ch = Chemical(cas, T=float(T_K))
        if p == "Hvap_J_mol":
            return (ch.EnthalpyVaporization.T_dependent_property(float(T_K))
                    if ch.Tc is not None and 0 < float(T_K) < ch.Tc else None)
        if p == "Cp_gas_J_mol_K":
            return ch.HeatCapacityGas.T_dependent_property(float(T_K))
        if p == "Psat_bar":
            v = ch.VaporPressure.T_dependent_property(float(T_K))
            return None if v is None else v / 1e5
    log_p = Path(ws) / ESTIMATES_FILE
    log = json.loads(log_p.read_text(encoding="utf-8")) if log_p.exists() else {}
    out, missing = {}, []
    import thermo
    for p in props:
        try:
            v = value(p)
        except Exception:  # noqa: BLE001
            v = None
        if v is None or not math.isfinite(float(v)):
            missing.append(p)
            continue
        v = float(v)
        inputs = {"species": str(species), "CAS": cas,
                  **({"T_K": float(T_K)} if p in T_DEPENDENT else {})}
        eid = hashlib.sha256(json.dumps(["database", p, inputs], sort_keys=True).encode()).hexdigest()[:10]
        src = f"chemicals {chemicals.__version__} / thermo {thermo.__version__} (github.com/CalebBell), default data source"
        unit = "J/mol" if p == "Hvap_J_mol" else p.split("_", 1)[1] if "_" in p else "1"
        applicability = ("pure-component saturation enthalpy correlation at T_K; use a mixture model for "
                         "nonideal column duties" if p == "Hvap_J_mol" else "tabulated pure-component value")
        log[eid] = dict(id=eid, method=f"database:chemicals/{p}", kind="database", inputs=inputs, outputs={p: v}, value=v,
                        low=v, high=v, unit=unit, source=src, applicability=applicability, warnings=[])
        out[p] = dict(value=v, id=eid, sources_row=dict(type="published", source=f"{DB_URL}database:chemicals/{p}",
                                                        location=f"{ESTIMATES_FILE}#{eid}", value=v))
        if p == "Hvap_J_mol":
            out[p].update(unit=unit, applicability=applicability)
    log_p.write_text(json.dumps(log, indent=1), encoding="utf-8")
    return dict(species=species, CAS=cas, values=out, missing=missing,
                note="missing values: search the literature, then estimate_constant")


def _close(a, b):
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b), 1e-300)


def source_failures(ws, rows):
    """sources.csv rows citing a correlation must match a logged estimate (value, low, high; a 10^k unit factor)."""
    p = Path(ws) / ESTIMATES_FILE
    log = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    bad = []
    for r in rows:
        src = str(r.get("source") or "").strip()
        db = any(t in src for t in ("database:chemicals/", "database:dft/", "database:engineering/"))   # A21: DFT, engineering
        if not (src.startswith("correlation:") or db):
            continue
        if db:
            src = src[src.index("database:"):]
        name = r.get("parameter")
        eid = str(r.get("location") or "").split("#")[-1].split(";")[0].strip()
        rec = log.get(eid)
        if not rec or rec["method"] != (src if db else src.split(":", 1)[1]):
            bad.append(f"{name}: {src} needs location {ESTIMATES_FILE}#<id> of a "
                       f"{'lookup_property' if db else 'estimate_constant'} result")
            continue
        if str(r.get("type") or "").strip() == "design":
            continue    # a design value computed from the logged lookup/estimate: only the reference is checked
        try:
            val = float(r.get("value"))
            lo, hi = (val, val) if db else (float(r.get("low")), float(r.get("high")))
        except (TypeError, ValueError):
            bad.append(f"{name}: value{'' if db else ', low and high'} must be numbers from estimate {eid}")
            continue
        if not any(_close(val, rec["value"] * 10 ** k) and (db or _close(lo, rec["low"] * 10 ** k) and _close(hi, rec["high"] * 10 ** k))
                   for k in range(-9, 10)):
            bad.append(f"{name}: value/low/high differ from estimate {eid} ({rec['value']:.6g} [{rec['low']:.6g}, "
                       f"{rec['high']:.6g}] {rec['unit']}); cite the result for the actual quantity and operating "
                       "conditions. Use type=design for a controllable process variable only")
    return bad


def self_test():
    """Reference cases against tabulated data (relative error of the correlation itself)."""
    cases = [
        ("riedel water", riedel_dHvap_Tb(373.15, 647.1, 220.64)["dHvap_J_mol"], 40660, 0.05),
        ("watson water 298 K", watson_dHvap(40660, 373.15, 298.15, 647.1)["dHvap_J_mol"], 43990, 0.03),
        ("trouton benzene", trouton_dHvap(353.2)["dHvap_J_mol"], 30720, 0.05),
        ("lee-kesler benzene at Tb", lee_kesler_psat(353.2, 562.05, 48.95, 0.210)["Psat_bar"], 1.01325, 0.03),
        ("lee-kesler omega benzene", lee_kesler_omega(353.2, 562.05, 48.95)["omega"], 0.210, 0.05),
        ("rackett benzene 298 K", rackett_liquid_volume(298.15, 562.05, 48.95, 0.268)["V_m3_mol"], 89.4e-6, 0.03),
        ("pitzer CO2 300 K 10 bar", pitzer_virial_Z(300.0, 10.0, 304.2, 73.83, 0.224)["Z"], 0.949, 0.01),
        ("fuller CO2-N2 298 K", fuller_diffusivity(298.0, 1.01325, 44.01, 28.01, 26.9, 18.5)["D_m2_s"], 0.165e-4, 0.05),
        ("knudsen 10 nm 500 K M 0.044", knudsen_diffusivity(500.0, 1e-8, 0.044)["DK_m2_s"], 1.635e-6, 0.01),
        ("tst 300 K", tst_prefactor(300.0)["A_s_inv"], 6.251e12, 0.001),
        ("clausius-clapeyron water 353 K", clausius_clapeyron_psat(353.15, 373.15, 40660)["Psat_bar"], 0.4739, 0.03),
        ("six-tenths x2", six_tenths_capex(100.0, 1.0, 2.0)["cost_usd"], 151.57, 0.001),
    ]
    return [dict(case=c, value=v, reference=ref, rel_error=abs(v - ref) / abs(ref), passed=abs(v - ref) <= tol * abs(ref))
            for c, v, ref, tol in cases]


if __name__ == "__main__":
    for r in self_test():
        print(f"{'ok ' if r['passed'] else 'BAD'} {r['case']}: {r['value']:.5g} vs {r['reference']:.5g} ({100 * r['rel_error']:.2f} %)")
