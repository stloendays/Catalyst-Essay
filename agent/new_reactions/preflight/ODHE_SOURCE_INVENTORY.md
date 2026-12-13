# ODHE preflight — source inventory and TEA/kinetics/data sufficiency

**Status: CONDITIONAL GO for data-preflight continuation. Not preregistered; no Agent run has started.**

Date: 2026-12-13

## 1. Reaction and benchmark scope

Oxidative dehydrogenation of ethane (ODHE):

C2H6 + 1/2 O2 -> C2H4 + H2O

The benchmark target is thermocatalytic ethylene production. Photocatalytic/photothermal ODHE data should not be pooled into the primary catalyst ranking because the energy input and process boundary differ.

The main evaluation challenge is not simply ethane conversion. It is the joint effect of ethylene selectivity, ethylene overoxidation, catalyst-state evolution, water/CO2 removal, compression, cryogenic ethylene/ethane separation and ethane recycle.

## 2. Primary public TEA — B-CHA

Chen, Kuo, Lobo & Ierapetritou (2024), *Ethylene production: process design, techno-economic and life-cycle assessments*, Green Chemistry 26, 2903–2911. DOI: [10.1039/D3GC03858K](https://doi.org/10.1039/D3GC03858K). [Open article](https://pubs.rsc.org/en/content/articlehtml/2024/gc/d3gc03858k).

- Catalyst: boron-containing chabazite (B-CHA).
- Aspen Plus V12 process simulation.
- Reported ODHE capacity: 733,000 t/y ethylene (91.6 t/h at 8,000 operating hours/y).
- Reactor: 580 °C, 1 bar.
- Reported ethylene minimum selling price: 790 USD/t; steam-cracking comparator 832 USD/t.
- Total capital cost: 706.13 million USD.
- Annual manufacturing cost: 577.95 million USD/y.
- Published raw-material price assumptions include ethane 200 USD/t and oxygen 85 USD/t; catalyst cost 165,000 USD/t and 12-month catalyst life. These are historical paper assumptions, not current market prices.
- Process units include reactor, cooling/flash water removal, MDEA CO2 removal, TEG dehydration, compression, low-temperature cooling, ethylene/ethane separation and ethane recycle.
- The TEA uses kinetic parameters for the main reaction, but side reactions are represented with RStoic because the authors report insufficient kinetic data for a full side-reaction model. This is a validation limitation, not a complete kinetic network.

### Important source-basis discrepancies — must resolve before freezing

1. Main article Section 3.2 describes the experimental feed as 20 vol% ethane, 12 vol% oxygen and 68 vol% steam.
2. The SI Experimental Procedures describes 20 vol% ethane, 12 vol% oxygen and 68 vol% helium (He).
3. SI Table S3 reports 0.00 kg external water input per kg ethylene, while reporting 1.30 kg low-pressure steam and 3.18 kg high-pressure steam outputs per kg ethylene.
4. Main text reports 113 t/h ethane and 298 t/h oxygen for 91.6 t/h ethylene. SI inventory reports 1.24 kg ethane and 3.25 kg oxygen per kg ethylene. The 298 t/h oxygen appears to be the total process-level input, but the stream boundary (including the oxygen-enrichment furnace) must be reconciled with the reactor feed composition. Do not hard-code this as reactor oxygen consumption.
5. The TEA process flow sends an oxygen-containing off-gas with CO/CH4 to an oxygen-enrichment furnace. Separate reactor-feed oxygen, furnace oxygen and total fresh oxygen supply in the reconstructed mass balance.

The SI should be treated as a distinct source layer, not silently harmonized with the main article. Until the process stream basis is reconstructed, the published 790 USD/t value can be cited as a reference result but cannot be used as a fully reproduced model target.

## 3. Direct B-CHA kinetics

Kuo et al. (2024), *Oxidative dehydrogenation of ethane over boron-containing chabazite*, Applied Catalysis A: General 680, 119740. DOI: [10.1016/j.apcata.2024.119740](https://doi.org/10.1016/j.apcata.2024.119740).

- B-CHA reports >70% ethylene selectivity over 500–600 °C.
- Ethane-consumption apparent activation energy: 126 kJ/mol.
- Rate dependence: Langmuirian with oxygen partial pressure; first-order ethane dependence in the article abstract.
- Rates increase with time on stream; catalyst showed good stability in the reported study.
- The kinetics source is directly matched to the B-CHA catalyst family used by the TEA. Extract full temperature-specific rate equations and parameter covariance from the article/SI before implementing the model; do not substitute a single apparent activation energy for a complete kinetic law.

## 4. Independent catalyst-family kinetics

Che-Galicia et al. (2014), *Kinetic modeling of the oxidative dehydrogenation of ethane to ethylene over a MoVTeNbO catalytic system*, Chemical Engineering Journal 252, 75–88. DOI: [10.1016/j.cej.2014.04.042](https://doi.org/10.1016/j.cej.2014.04.042).

- Catalyst: MoVTeNb mixed oxide.
- Experimental temperature: 400–480 °C.
- Ethane and oxygen inlet partial pressures: 5.0–24.2 kPa.
- Space-times: 10–140 gcat·h/mol ethane.
- Ethane conversion: 17–85%; ethylene selectivity: 76–96%.
- Four LHHW/Mars–van Krevelen model variants were compared; LHHW gave the best statistical fit.
- The paper reports that ethylene can also be oxidized to COx; retain this secondary reaction path.
- Do not transfer MoVTeNbO kinetic parameters to B-CHA.

## 5. Multi-catalyst comparison data

de Arriba et al. (2022), *Evolution of optimal catalytic systems for the oxidative dehydrogenation of ethane*, Journal of Catalysis 408, 388–400. DOI: [10.1016/j.jcat.2021.07.015](https://doi.org/10.1016/j.jcat.2021.07.015).

Three catalyst families were compared:
- MoVTeNb-M1 mixed oxide.
- NiSnOx.
- VOx/Al2O3.

The paper provides ethane and ethylene oxidation rates, selectivity-versus-conversion comparisons and catalyst-property/adsorption information. The comparison uses 400 °C and C2H6/O2/He = 5/5/90 for the relevant rate measurements. Reported ethane-consumption rates at 400 °C are approximately 0.68, 17.6 and 2.29 mmol gcat-1 h-1 for VOx/Al2O3, NiSnOx and MoVTeNb-M1, respectively; ethylene-formation rates are approximately 0.42, 14.9 and 2.27 mmol gcat-1 h-1. The paper shows the M1 catalyst has the highest ethylene selectivity, while its relative ethylene/ethane oxidation-rate ratio is also substantially higher.

These are valuable independent catalyst records, but they are not all supported by a full reactor-scale kinetic model. Preserve this evidence distinction.

## 6. Industrially relevant commercial catalyst data

Weis et al. (2026), *Impact of Reaction Conditions on Product Distribution in Oxidative Dehydrogenation of Ethane over MoVNbTeOx Catalysts*, Industrial & Engineering Chemistry Research 65(40), 21525–21541. DOI: [10.1021/acs.iecr.6c02345](https://doi.org/10.1021/acs.iecr.6c02345). [Open full text](https://pmc.ncbi.nlm.nih.gov/articles/PMC13679875/).

- Commercial MoVNbTeOx OxyMax E catalyst tablets supplied by Clariant.
- Three catalyst variants (A/B/C) differ in binder type/content; these are variants within one active catalyst family, not three independent active chemistries.
- Conditions systematically varied: catalyst-bed inert dilution, steam/ethane ratio, reactor inlet pressure, coolant temperature and WHSV.
- Process-relevant baseline includes 3.5 bar inlet pressure, O2/C2H6 = 0.373 and H2O/C2H6 = 0.427; WHSV ranges approximately 0.7–8.6 h-1. Pressure experiments span approximately 2.3–5.5 bar.
- A 13-step reaction network is used to describe product formation. Reported apparent activation energies include approximately 86 kJ/mol for ethylene, 56 for acetic acid, 125 for CO and 116 for CO2.
- SI contains extensive tabulated experimental data: 481 numeric table rows in S2.1, 46 in S2.2, 22 in S2.3 and 332 in S2.4. These are table rows, not a count of unique independent experiments.
- A standard operating point was repeated 15 times; plots report mean values with ±2σ error bars. The SI explicitly defines carbon-based conversion/selectivity using ethylene, acetic acid, CO, CO2, methane and acetylene product flows.
- This source adds a process-relevant catalyst family and a better-documented repeatability/balance basis, but it is not the B-CHA TEA catalyst. Model it as a separate catalyst family and include acetic acid as a coproduct.

## 7. Data-sufficiency judgement

The current source set supports an initial ODHE catalyst corpus with at least four distinct active catalyst families:
1. B-CHA (direct TEA and kinetics match).
2. MoVTeNb-M1 (kinetics and catalyst-comparison data).
3. NiSnOx (comparative rates/selectivity data).
4. VOx/Al2O3 (comparative rates/selectivity data).
5. Commercial MoVNbTeOx/OxyMax E variants (process-relevant conditions, apparent kinetics and stability).

**Decision: CONDITIONAL GO.** Evidence is sufficient to continue source extraction and build an independent data corpus. It is not yet sufficient to freeze the final benchmark until the 2024 TEA/SI feed-basis discrepancy and oxygen supply boundary are reconciled, and the per-catalyst evidence tier is explicit.

## 8. A34 modelling rules and open tasks

- Keep B-CHA, MoVTeNb-M1, NiSnOx, VOx/Al2O3 and commercial MoVNbTeOx as separate catalyst families.
- Do not transfer B-CHA kinetics to MoVTeNbO or vice versa.
- Do not use the 2024 TEA's side-reaction RStoic assumptions as if they were experimentally validated kinetics.
- Model oxygen supplied to the reactor separately from oxygen used by the oxygen-enrichment furnace.
- Preserve steam/He feed-basis ambiguity as an unresolved source conflict until the authors' stream tables or original model basis resolves it.
- Include water removal, MDEA CO2 removal, TEG dehydration, compression, refrigeration, ethylene/ethane separation and ethane recycle.
- Include acetic acid coproduct in the MoVNbTeOx alternative model; do not apply the B-CHA product slate unchanged.
- A34 currently lacks dedicated CH4/C2H6/O2 feed-price mappings in its shared PRICED_SPECIES table. Use reaction-specific, year-stamped price assumptions and keep them separate from the generic shared prices until approved.

## 9. Leakage audit and next steps

The current audited GitHub default branch and A34 branch have no OCM/ODHE task card, formal run, evaluation record or prior development-plan entry. Notion searches found no prior ODHE research record; OCM appears only in broader literature/project context and is not recorded as an Agent run. This is a preliminary repository/workspace audit, not a complete proof of non-exposure.

Before formal registration:
- [ ] Search local PDF cache, DOI manifest, vector store, prompts and historical Agent traces for all OCM/ODHE source DOIs and aliases.
- [ ] Extract B-CHA kinetics tables and SI rate equations.
- [ ] Extract the 2022 J Catal SI and create normalized records for M1, NiSnOx and VOx/Al2O3.
- [ ] Extract the 2026 MoVNbTeOx SI into a provenance-tracked data table; preserve the original 15-repeat variance.
- [ ] Reconcile the 2024 TEA main-text/SI feed composition and process oxygen boundary.
- [ ] Rebuild the ODHE TEA mass/energy ledger before using 790 USD/t as a reproduction target.
- [ ] Freeze a source-specific data split and scorer only after supervisor review.

## 10. Primary sources

1. Chen et al. (2024), Green Chemistry 26, 2903–2911. DOI: https://doi.org/10.1039/D3GC03858K.
2. Kuo et al. (2024), Applied Catalysis A: General 680, 119740. DOI: https://doi.org/10.1016/j.apcata.2024.119740.
3. Che-Galicia et al. (2014), Chemical Engineering Journal 252, 75–88. DOI: https://doi.org/10.1016/j.cej.2014.04.042.
4. de Arriba et al. (2022), Journal of Catalysis 408, 388–400. DOI: https://doi.org/10.1016/j.jcat.2021.07.015.
5. Weis et al. (2026), Industrial & Engineering Chemistry Research 65(40), 21525–21541. DOI: https://doi.org/10.1021/acs.iecr.6c02345.
