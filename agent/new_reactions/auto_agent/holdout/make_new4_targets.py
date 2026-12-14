"""Gated targets of the four new reactions on one price basis and one tolerance rule (user 2026-12-14).

Price year 2024 (prices.json basis, US Gulf Coast 2024 USD). One restatement rule for every public plant study:
  cost_2024 = key-feed consumption printed by the study x prices.json 2024 price
            + (study cost - study key-feed cost) x FX(study year, annual average, USD per unit) x CEPCI(2024)/CEPCI(year)
Capital: study fixed capital x FX x CEPCI ratio, gated only when the study's cost basis is US or European (the basis of
the Turton equipment costs the builds use); other bases are reported.
Tolerance: evaluate_builds.formula_tolerance, 0.3 x (target - physical bound); bound = stoichiometric feed per t for
feed targets, stoichiometric feed x 2024 price for cost targets, 0 for capital.
FX: Federal Reserve G.5A annual averages (USD per EUR 2019 1.1194; CNY per USD 2021 6.4508). CEPCI: unitops_equipment.
Run: cfpy holdout/make_new4_targets.py (rewrites targets, restatement and pass_rule in holdout/<key>.json).
"""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from physics_gate import formula_mw  # noqa: E402
from unitops_equipment import CEPCI  # noqa: E402
import evaluate_builds  # noqa: E402

PRICES = json.loads((HERE / "prices.json").read_text(encoding="utf-8"))["prices"]
FX_USD_PER = {("EUR", 2019): 1.1194, ("CNY", 2021): 1 / 6.4508, ("USD", 2023): 1.0}
FX_SOURCE = ("Federal Reserve G.5A annual averages: https://www.federalreserve.gov/releases/g5a/20200102/default.htm "
             "(EUR 2019), https://www.federalreserve.gov/releases/g5a/20250106/default.htm (CNY 2021)")
CH4_HHV, CH4_LHV = 55.5, 50.0          # GJ/t; Henry Hub is HHV-based


def price_usd_t(key):
    e = PRICES[key]
    return e["value"] * (CH4_HHV if e["unit"] == "USD/GJ" else 1.0)


def stoich_min(feed, product, ratio):
    """t feed per t product at 100 % selectivity (ratio = mol feed per mol product)."""
    return ratio * formula_mw(feed) / formula_mw(product)


def restate(cost, currency, year, feed_t_per_t, feed_price_study, feed_price_2024):
    rest = (cost - feed_t_per_t * feed_price_study) * FX_USD_PER[(currency, year)] * CEPCI[2024] / CEPCI[year]
    return feed_t_per_t * feed_price_2024 + rest, rest


def targets():
    out = {}
    tol = evaluate_builds.formula_tolerance
    # ---- ODHE, Chen 2024 (US, 2023 USD: prices accessed May 2023, ESI notes 4-6)
    m, ce = 1.234, price_usd_t("ethane")
    b = stoich_min("C2H6", "C2H4", 1)
    cost, rest = restate(790.0, "USD", 2023, m, 200.0, ce)
    fixed = (407.79 + 244.78) * 1e6 * CEPCI[2024] / CEPCI[2023] / 733000
    out["odhe"] = {
        "ethane per t ethylene": dict(quantity="boundary_in:C2H6", value=m, bound=round(b, 4),
            source="Chen 2024 Section 3.2: 113 t/h ethane -> 91.6 t/h ethylene; ESI Table S3: 1.24 kg/kg"),
        "plant cost 2024 USD per t ethylene": dict(quantity="total_cost", value=round(cost, 1), bound=round(b * ce, 1),
            source=f"Chen 2024 MSP 790 USD/t (2023 USD); ethane 1.234 t/t at 200 USD/t (ESI note 4) replaced by "
                   f"{ce} USD/t (prices.json); remainder {rest:.1f} USD/t x CEPCI 2024/2023"),
        "fixed capital 2024 USD per annual t": dict(quantity="capex_usd_per_t_y", value=round(fixed, 1), bound=0.0,
            source="Chen 2024 ESI Table S2: direct 407.79 + indirect 244.78 MM$ (working capital and land excluded), "
                   "733,000 t/y (ESI note 1), CEPCI 2024/2023; US basis"),
    }
    # ---- OCM, Cruellas 2019 (Europe, EUR; 'current European market', taken as 2019)
    m, cn = 2.36, price_usd_t("natural_gas")
    b = stoich_min("CH4", "C2H4", 2)
    ng_gj = 127.1                                 # GJ LHV natural gas per t ethylene (Table A1 P01, computed)
    rest = (1541.0 - ng_gj * 5.0) * FX_USD_PER[("EUR", 2019)] * CEPCI[2024] / CEPCI[2019]
    cost = ng_gj * PRICES["natural_gas"]["value"] * CH4_HHV / CH4_LHV + rest
    out["ocm"] = {
        "methane per t ethylene": dict(quantity="boundary_in:CH4", value=m, bound=round(b, 4),
            source="Cruellas 2019 Table A1: P01 88.0 kg/s at CH4 0.920 mol -> 75.3 kg/s CH4 per 31.9 kg/s ethylene"),
        "plant cost 2024 USD per t ethylene": dict(quantity="total_cost", value=round(cost, 1), bound=round(b * cn, 1),
            source=f"Cruellas 2019 Table 4: 1541 EUR/t; natural gas {ng_gj} GJ(LHV)/t (Table A1 P01 with CH4 50.0 and "
                   f"C2H6 47.5 MJ/kg) at 5 EUR/GJ replaced by the 2024 natural gas price on an LHV basis; remainder "
                   f"{rest:.1f} USD/t at 1.1194 USD/EUR (2019) x CEPCI 2024/2019; capital only in Figs. 6 and 8 (not gated)"),
    }
    # ---- propylene to acrolein, Yang 2022 (China, CNY; taken as 2021)
    m, cp = 0.844, price_usd_t("propylene")
    b = stoich_min("C3H6", "CH2CHCHO", 1)
    feed_cny = 0.8146 * 8873.0
    rest = (8873.0 - feed_cny) * FX_USD_PER[("CNY", 2021)] * CEPCI[2024] / CEPCI[2021]
    cost = m * cp + rest
    out["acro_c3"] = {
        "propylene per t acrolein": dict(quantity="boundary_in:C3H6", value=m, bound=round(b, 4),
            source="Yang 2022 SI Table S2 (computed: reactor feed minus recovered propylene, per 5,000 kg/h)"),
        "plant cost 2024 USD per t acrolein": dict(quantity="total_cost", value=round(cost, 1), bound=round(b * cp, 1),
            source=f"Yang 2022: 8,873 CNY/t, propylene 81.46 % of it; propylene 0.844 t/t at {cp} USD/t; remainder "
                   f"{rest:.1f} USD/t at 6.4508 CNY/USD (2021) x CEPCI 2024/2021; Chinese capital basis (fixed assets "
                   "4,173 x 10^4 CNY) reported, not gated"),
    }
    # ---- glycerol to acrolein, Yang 2022 glycerol route
    m, cg = 2.12, price_usd_t("glycerol_crude")
    b = stoich_min("HOCH2CHOHCH2OH", "CH2CHCHO", 1)
    rest = (8974.0 - m * 3800.0) * FX_USD_PER[("CNY", 2021)] * CEPCI[2024] / CEPCI[2021]
    cost = m * cg + rest
    out["acro_gly"] = {
        "glycerol per t acrolein": dict(quantity="boundary_in:HOCH2CHOHCH2OH", value=m, bound=round(b, 4),
            source="Yang 2022 SI Table S3 (computed: glycerin in the reactor feed per 5,000 kg/h acrolein)"),
        "plant cost 2024 USD per t acrolein": dict(quantity="total_cost", value=round(cost, 1), bound=round(b * cg, 1),
            source=f"Yang 2022: 8,974 CNY/t; glycerol 2.12 t/t at 3,800 CNY/t replaced by {cg} USD/t (crude, per t "
                   f"glycerol); remainder {rest:.1f} USD/t at 6.4508 CNY/USD (2021) x CEPCI 2024/2021; Chinese capital "
                   "basis reported, not gated"),
    }
    for rx in out.values():
        for t in rx.values():
            t["tolerance_abs"] = round(tol(t["value"], t["bound"]), 4)     # informative; evaluate_builds recomputes
    return out


def main():
    rule = ("plant targets: pass = all within the formula tolerance 0.3 x (target - bound) (evaluate_builds."
            "formula_tolerance); partial = all within twice it; fail otherwise. reported_not_gated entries and the atomic "
            "layer are reported only.")
    basis = dict(price_year=2024, rule=" ".join(__doc__.split("Run:")[0].split()), fx=FX_SOURCE,
                 cepci={str(y): CEPCI[y] for y in (2019, 2021, 2023, 2024)})
    for rx, tg in targets().items():
        p = HERE / "holdout" / f"{rx}.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["targets"] = tg
        d["price_basis"] = basis
        d["status"] = ("2026-12-14 (Claude): price year 2024 and the formula tolerance (user decisions of 2026-12-14); "
                       "atomic layer reported, not scored.")
        d["pass_rule"] = dict(min_within=len(tg), rule=rule)
        p.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(rx, {k: (v["value"], v["bound"], v["tolerance_abs"]) for k, v in tg.items()})


if __name__ == "__main__":
    main()
