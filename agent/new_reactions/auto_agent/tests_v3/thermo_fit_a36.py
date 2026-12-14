"""Regenerate the A36 species data for the four new reactions (ODHE, OCM, propylene oxidation, glycerol dehydration).

Formation enthalpy and entropy: the default (highest-priority) method of the `chemicals` package 1.5.2 (Bell et al.),
recorded per species (ATcT > CRC > API TDB > WebBook > TRC > Yaws > Joback). Hydroxyacetone has no measured gas
data; its Hf and S come from the Joback group-contribution Hf and Gf. Ideal-gas Cp: Shomate A-E fitted to the
`thermo` HeatCapacityGas default method, 298.15-1000 K, the method already used for C2H6, C3H8, C3H6, CH3OH and
C2H5OH in physics_gate.py. Enthalpy of vaporisation at the normal boiling point: CRC Handbook (chemicals Hvap_data_CRC).
Wide-range vapour pressure: Perry's 8e Table 2-8 (DIPPR EQ 101) or VDI Heat Atlas PPDS3 when Perry's has no row.

Run with the CatalystForge interpreter (cfpy). Prints the rows pasted into physics_gate.py, unitops.py and
unitops_equipment.py and writes tests_v3/thermo_fit_a36.json."""
import json
from pathlib import Path
import warnings

import numpy as np

warnings.filterwarnings("ignore")
import chemicals as C  # noqa: E402
from chemicals import phase_change, vapor_pressure  # noqa: E402
from thermo import HeatCapacityGas  # noqa: E402

SPECIES = {  # harness key (structural formula, parseable by physics_gate.formula_elements) -> CAS
    "CH2CHCHO": "107-02-8",          # acrolein
    "HOCH2CHOHCH2OH": "56-81-5",     # glycerol
    "CH2CHCOOH": "79-10-7",          # acrylic acid
    "CH3COOH": "64-19-7",            # acetic acid
    "CH3COCH2OH": "116-09-6",        # hydroxyacetone (acetol)
    "CH3CHO": "75-07-0",             # acetaldehyde
    "HCHO": "50-00-0",               # formaldehyde
    "CH3CH2CHO": "123-38-6",         # propanal
    "CH2CHCH2OH": "107-18-6",        # allyl alcohol
    "CH3COCH3": "67-64-1",           # acetone (glycerol dehydration by-product, Pala-Rosas 2021)
}
WIDE_PSAT = {"C2H4": "74-85-1", "C3H6": "115-07-1", "C2H6": "74-84-0", "C3H8": "74-98-6", "CH4": "74-82-8"}
S_ELEMENT = {"C": 5.74, "H": 130.68 / 2, "O": 205.152 / 2}   # J/mol/K, NIST (graphite, H2, O2)


def cp_source(cas):
    """TRC ideal-gas tables when available (valid 50-1500 K), else the thermo default. The A16 fits used the
    default HEOS_FIT for C2H6/C3H8/C3H6/CH3OH/C2H5OH, which is valid only to 575-675 K; extrapolated to 1000 K it
    overstated Cp by 3-6 % at 900 K (C3H6 9 % at 1000 K)."""
    h = HeatCapacityGas(CASRN=cas)
    method = "TRCIG" if "TRCIG" in h.all_methods else h.method
    return h, method, h.T_limits[method]


def shomate_fit(cas, lo=298.15, hi=1000.0):
    h, method, (tmin, tmax) = cp_source(cas)
    hi = min(hi, float(tmax))
    if hi <= lo:
        return None, None, method
    T = np.linspace(lo, hi, 200)
    cp = np.array([h.calculate(t, method) for t in T])
    t = T / 1000
    A = np.column_stack([np.ones_like(t), t, t**2, t**3, 1 / t**2])
    coef, *_ = np.linalg.lstsq(A, cp, rcond=None)
    err = float(np.max(np.abs(A @ coef - cp) / cp))
    return [float(round(c, 6)) for c in coef] + [round(hi, 2)], err, method


def entropy(cas, key, hf):
    s = C.S0g(cas)
    if s is not None:
        return s, C.S0g_methods(cas)[0]
    if cas != "116-09-6":
        raise ValueError(f"no entropy for {key}")
    # Joback (Joback & Reid 1987, Poling 5e Table 2-2) for CH3-C(=O)-CH2-OH: -CH3, >C=O (non-ring), -CH2-, -OH (alcohol).
    # The same groups give Hf = 68.29 - 76.45 - 133.22 - 20.64 - 208.04 = -370.06 kJ/mol, the chemicals value.
    gf = (53.88 - 43.96 - 120.50 + 8.42 - 189.20) * 1000
    from physics_gate import formula_elements
    s_el = sum(S_ELEMENT[e] * n for e, n in formula_elements(key).items())
    return (hf - gf) / 298.15 + s_el, "JOBACK (from Joback Hf and Gf)"


def main():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    out = {}
    for key, cas in SPECIES.items():
        hf = C.Hfg(cas)
        s, s_method = entropy(cas, key, hf)
        coef, err, cp_method = shomate_fit(cas)
        cp298 = sum(c * (0.29815 ** p) for c, p in zip(coef[:4], range(4))) + coef[4] / 0.29815**2
        crc = phase_change.Hvap_data_CRC
        hvap = float(crc.loc[cas, "HvapTb"]) / 1000 if cas in crc.index and np.isfinite(crc.loc[cas, "HvapTb"]) else None
        upper, upper_err, _ = shomate_fit(cas, 1000.0, 1500.0)
        out[key] = dict(cas=cas, shomate_1000_1500=upper, upper_fit_max_rel_err=upper_err and round(upper_err, 4), Hf_kJ_mol=round(hf / 1000, 2), Hf_method=C.Hfg_methods(cas)[0],
                        S_J_mol_K=round(s, 2), S_method=s_method, Cp298=round(cp298, 2), shomate=coef,
                        cp_method=cp_method, cp_fit_max_rel_err=round(err, 4), Tb_K=C.Tb(cas), Hvap_Tb_kJ_mol=hvap)
    # existing species refitted on TRC tables (see cp_source), lower and upper segment (OCM runs at ~1123 K)
    extend = {}
    for k, cas in (("C2H6", "74-84-0"), ("C3H8", "74-98-6"), ("C3H6", "115-07-1"), ("CH3OH", "67-56-1"),
                   ("C2H5OH", "64-17-5")):
        lo, lo_err, method = shomate_fit(cas)
        up, up_err, _ = shomate_fit(cas, 1000.0, 1500.0)
        extend[k] = dict(shomate=lo, shomate_1000_1500=up, fit_max_rel_err=round(max(lo_err, up_err or 0), 4),
                         cp_method=method)
    psat = {}
    for key, cas in {**WIDE_PSAT, **SPECIES}.items():
        p = vapor_pressure.Psat_data_Perrys2_8
        if cas in p.index:
            r = p.loc[cas]
            psat[key] = dict(form="DIPPR101", coef=[float(r[c]) for c in ("C1", "C2", "C3", "C4", "C5")],
                             Tmin=float(r.Tmin), Tmax=float(r.Tmax), source="Perry's 8e Table 2-8")
            continue
        v = vapor_pressure.Psat_data_VDI_PPDS_3
        if cas in v.index:
            r = v.loc[cas]
            psat[key] = dict(form="PPDS3", coef=[float(r[c]) for c in ("A", "B", "C", "D")], Tc=float(r.Tc),
                             Pc_bar=float(r.Pc) / 1e5, Tmin=float(r.Tm), Tmax=float(r.Tc), source="VDI Heat Atlas PPDS3")
    data = dict(species=out, extend=extend, psat=psat)
    Path(__file__).with_suffix(".json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
