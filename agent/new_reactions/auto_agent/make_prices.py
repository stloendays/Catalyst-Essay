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
P.update({
    "capital_recovery_factor": dict(value=0.0944, unit="1/y", low=0.08, high=0.13,
                                    source="7 %/y over 20 y (Enterprise Products PDH, EPA GHG permit application 2012); range 5-12 %/y"),
    "fixed_om_fraction_of_capex": dict(value=0.04, unit="1/y", low=0.02, high=0.06, source="NCE chain assumption, 4 %/y of installed capital"),
})
out = {"basis": "US Gulf Coast, 2024 USD unless otherwise stated in source; the agent must cite these and may not set prices", "prices": P}
(HERE / "prices.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(f"written prices.json with {len(P)} prices")
