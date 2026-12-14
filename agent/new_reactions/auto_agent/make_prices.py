"""Writes prices.json: the fixed price table every AI build cites (user 2026-11-13: one price table; the AI cites prices,
it may not set them). Basis: US Gulf Coast, 2024 USD unless stated; low/high are the sensitivity ranges used by
run_sensitivity. Values follow public sources; where the hand-built configs used the same public figure it is reused
(the hand models themselves stay hidden).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
metals = json.loads((HERE.parent / "configs" / "metal_prices.json").read_text(encoding="utf-8"))
metal_src = metals.pop("_source")

P = {
    "natural_gas": dict(value=2.5, unit="USD/GJ", low=2.0, high=12.0,
                        source="PetroLogistics Catofin plant gas cost 2.60 USD/MMBtu (SEC 424B4, 2012); Henry Hub 2024 average 2.19 USD/MMBtu (EIA)",
                        note="high end covers European hub prices"),
    "electricity": dict(value=80.0, unit="USD/MWh", low=40.0, high=150.0,
                        source="industrial power assumption used across the NCE chains; EIA 2024 US industrial average about 80 USD/MWh"),
    "hydrogen": dict(value=3.0, unit="USD/kg", low=1.5, high=7.0,
                     source="Becker, Penev & Braun, J. Energy Resour. Technol. 2019 anchor 3 USD/kg; grey about 2, electrolytic 5-7 (DOE Pathways to Commercial Liftoff: Clean Hydrogen, 2024)"),
    "carbon_dioxide": dict(value=100.0, unit="USD/t", low=20.0, high=200.0,
                           source="104 USD/t CO2 captured, Enterprise Products EPA GHG permit application 2012, rounded"),
    "propane": dict(value=408.0, unit="USD/t", low=300.0, high=700.0,
                    source="EIA Mont Belvieu propane spot 2024, 0.778 USD/gal at 4.2 lb/gal"),
    "ammonia": dict(value=445.0, unit="USD/t", low=300.0, high=900.0,
                    source="Tampa CFR ammonia, March 2024 contract settlement (trade press summary)"),
    "ethanol": dict(value=716.1, unit="USD/t", low=500.0, high=1000.0,
                    source="Haro et al. 2013, Table 9 (Brazilian hydrated ethanol)"),
    "catalyst_support_and_manufacturing": dict(value=20.0, unit="USD/kg", low=5.0, high=100.0,
                                               source="NCE chain assumption for support plus manufacturing per kg of finished catalyst, excluding active metals"),
}
for el, v in metals.items():
    P[f"metal_{el}"] = dict(value=float(v), unit="USD/kg", low=0.5 * float(v), high=2.0 * float(v),
                            source=metal_src + " (per kg contained element)")
# Convert each carbonate's quoted mass to the mass of its contained element.
def carbonate_price(usd_per_kg, element_mass, count, purity=1.0):
    return usd_per_kg * (element_mass * count + 12.011 + 3 * 15.999) / (element_mass * count * purity)


# Additional fixed contained-element proxies use the same vintage and sensitivity
# convention as the USGS MCS 2026 additions. Keep the hand-model inputs intact.
for element, value, source in (
    ("C", 420_944_860 / 186_422_000,
     "World Bank WITS / UN Comtrade, US carbon imports HS 280300, 2025: 420,944.86 thousand USD / 186,422,000 kg. "
     "Bulk carbon unit value per kg C. https://wits.worldbank.org/trade/comtrade/en/country/USA/year/2025/tradeflow/Imports/partner/ALL/product/280300"),
    ("Na", carbonate_price(150 / 1000, 22.990, 2),
     "USGS MCS 2026 Soda Ash, 2025 estimate, 150 USD/t Na2CO3 FOB mine or plant, converted to USD/kg Na. "
     "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026.pdf#page=178"),
    ("Li", carbonate_price(9000 / 1000, 6.94, 2),
     "USGS MCS 2026 Lithium, 2025 estimate, 9,000 USD/t battery grade Li2CO3, converted to USD/kg Li. "
     "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026.pdf#page=122"),
    ("Cs", carbonate_price(120, 132.905, 2, purity=0.99),
     "PMET April 2026 p.18 quoting the February 2025 price point, 120 USD/kg 99% Cs2CO3 ex-works China, "
     "converted to USD/kg Cs. A spot proxy, not an annual average. "
     "https://www.pmet.ca/wp-content/uploads/2026/02/PMET-Corporate-Presentation-April-2026.pdf#page=18"),
    ("Sr", carbonate_price(12_296_940 / 6_030_620, 87.62, 1),
     "World Bank WITS / UN Comtrade, US SrCO3 imports HS 283692, 2025: 12,296.94 thousand USD / 6,030,620 kg, "
     "converted to USD/kg Sr. https://wits.worldbank.org/trade/comtrade/en/country/USA/year/2025/tradeflow/Imports/partner/ALL/product/283692"),
    ("P", 28_769_150 / 7_444_890,
     "World Bank WITS / UN Comtrade, US phosphorus imports (HS 280470) from world, 2025: "
     "28,769.15 thousand USD / 7,444,890 kg. Import unit value proxy per kg elemental P. "
     "https://wits.worldbank.org/trade/comtrade/en/country/ALL/year/2025/tradeflow/Imports/partner/WLD/product/280470"),
    ("Ge", 4100.0,
     "USGS Mineral Commodity Summaries 2026, Germanium, annual average germanium metal, "
     "2025 estimate, USD/kg. https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-germanium.pdf"),
):
    if element in metals:
        raise ValueError(f"duplicate price for {element}")
    P[f"metal_{element}"] = dict(value=value, unit="USD/kg", low=0.5 * value, high=2.0 * value, source=source)
# A36: feeds and products of the four new reactions (ODHE, OCM, propylene oxidation, glycerol dehydration). Public 2024
# data points only; none of the held-out TEA sources. Annual averages of olefin contracts are subscription data, so the
# value is a documented 2024 level and low/high span the 2024 range (wider where markets outside the US differ).
LB_PER_T = 2204.62
P.update({
    "ethane": dict(value=round(19.03 / 2.968 / 100 * LB_PER_T, 1), unit="USD/t", low=100.0, high=300.0,
                   source="Mont Belvieu spot ethane averaged 19.03 cents/gal in 2024 (Argus, 'US physical trade in ethane, propane "
                          "rose in 2024', https://www.argusmedia.com/en/news-and-insights/latest-market-news/2645554); "
                          "EIA: under 20 cents/gal, about 3 USD/MMBtu (Today in Energy 64785, "
                          "https://www.eia.gov/todayinenergy/detail.php?id=64785). 2.968 lb/gal liquid ethane (GPSA, sg 0.356)",
                   note="high end covers 2022 Mont Belvieu levels"),
    "ethylene": dict(value=round(26.59 / 100 * LB_PER_T, 1), unit="USD/t", low=430.0, high=1100.0,
                     source="US spot EPC ethylene, July 2024 average 26.59 cents/lb (value) and August 2024 average 30 cents/lb "
                            "(Argus, https://www.argusmedia.com/en/news-and-insights/latest-market-news/2604901); 431 USD/t US "
                            "Gulf Coast pipeline spot, 17 April 2024 (Argus Ethylene and Derivatives 24-16, "
                            "https://view.argusmedia.com/rs/584-BUW-606/images/CHE-Argus-Ethylene.pdf)",
                     note="high end covers European and Asian contract levels"),
    "propylene": dict(value=round(45.0 / 100 * LB_PER_T, 1), unit="USD/t", low=round(35.0 / 100 * LB_PER_T, 1),
                      high=round(58.0 / 100 * LB_PER_T, 1),
                      source="US polymer-grade propylene 2024: spot fell from a 58 cents/lb peak (12 August) to 35 cents/lb "
                             "(9 December) (Argus Viewpoint, https://www.argusmedia.com/en/news-and-insights/latest-market-news/"
                             "2642126); November 2024 contract 41.5 cents/lb; value 45 cents/lb"),
    "oxygen": dict(value=100.0, unit="USD/t", low=40.0, high=350.0,
                   source="about 100 USD/t gives a new cryogenic air separation unit a 20 % IRR including nitrogen and argon "
                          "sales (Thunder Said Energy, 'Cryogenic air separation: the economics', https://thundersaidenergy.com/"
                          "downloads/cryogenic-air-separation-the-economics/); merchant liquid oxygen about 352 USD/t, Q4 2025 "
                          "(ChemAnalyst, https://www.chemanalyst.com/Pricing-data/oxygen-1575)",
                   note="purchased O2 over the fence; a plant that builds its own air separation unit models its power and "
                        "capital instead and must not also buy oxygen"),
    "glycerol_crude": dict(value=round(11.0 / 100 * LB_PER_T / 0.8, 1), unit="USD/t", low=round(8.0 / 100 * LB_PER_T / 0.8, 1),
                           high=round(24.0 / 100 * LB_PER_T / 0.8, 1),
                           source="US crude glycerin 80 % FOB plant: 11 cents/lb in January 2024, 8 to 11-12 cents/lb in "
                                  "September 2024 (The Jacobsen, https://thejacobsen.com/2024/09/17/us-glycerin-prices-rangebound-"
                                  "amid-market-uncertainty); 21-24 cents/lb Midwest, October 2025 (Argus Glycerine sample)",
                           note="per t of contained glycerol (crude price / 0.80); refining to 99.7 % is the plant's own cost"),
})
P.update({
    "capital_recovery_factor": dict(value=0.0944, unit="1/y", low=0.08, high=0.13,
                                    source="7 %/y over 20 y (Enterprise Products PDH, EPA GHG permit application 2012); range 5-12 %/y"),
    "fixed_om_fraction_of_capex": dict(value=0.04, unit="1/y", low=0.02, high=0.06, source="NCE chain assumption, 4 %/y of installed capital"),
})
out = {"basis": "US Gulf Coast, 2024 USD unless otherwise stated in source; the agent must cite these and may not set prices", "prices": P}
(HERE / "prices.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(f"written prices.json with {len(P)} prices")
