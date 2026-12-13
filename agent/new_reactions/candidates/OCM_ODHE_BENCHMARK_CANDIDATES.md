# New-reaction benchmark candidates: OCM and ODHE

**Status: proposed candidates only.** This document is a source-screening dossier, not a preregistration. Neither reaction has been launched as a formal A34 blind run, and neither is approved as a held-out test until the source/cache/trace leakage audit and supervisor review are complete.

Date: 2026-12-13  
Parent implementation: A34  
Candidate branch: research/new-reaction-benchmark-ocm-odhe-2026-12-13  
Base branch: claude/a34-feed-price-portability

## Executive comparison

| Dimension | OCM | ODHE |
|---|---|---|
| Full name | Oxidative coupling of methane | Oxidative dehydrogenation of ethane |
| Target product | Ethylene (via C2 coupling / subsequent dehydrogenation) | Ethylene |
| TEA anchor | Cruellas et al. (2019), Energy Conversion and Management 198, 111789 | Chen et al. (2024), Green Chemistry 26, 2903–2911 |
| TEA catalyst | La2O3/CaO | B-containing chabazite (B-CHA) |
| Kinetics anchor | Stansch et al. (1997), 10-step La2O3/CaO network | Kuo et al. (2024), B-CHA kinetics |
| Additional kinetics | Catalyst-specific models for Mn/Na2WO4/SiO2 and other families | Che-Galicia et al. (2014), MoVTeNbO; other catalyst-specific studies |
| Public catalyst data | CADS HTE: 12,708 points, 59 catalysts, 216 conditions, three successive operations | No same-scale unified HTE dataset identified in this source scan; build a literature/SI corpus |
| Main scientific challenge | C2 selectivity vs conversion, consecutive oxidation, exothermic heat management | Ethylene overoxidation, activity/selectivity, catalyst-state evolution |
| Main process challenge | Cryogenic ASU, reactor cooling/quench, methanation, cryogenic C2 separation and recycle | Water/CO2 removal, dehydration, compression, cryogenic ethylene/ethane separation and recycle |
| Agent test emphasis | Large structured-data extraction, deduplication, condition matching, ranking inversion | Sparse/multi-paper kinetics, cross-catalyst model discipline, separation economics |

Both reactions produce ethylene, enabling a shared product-cost reporting unit (USD/t ethylene). Their feedstocks, reaction networks, process boundaries and reference TEA assumptions remain different; absolute TEA costs must not be compared as if they described the same plant.

## 1. OCM — Oxidative Coupling of Methane

### 1.1 Why select OCM?

OCM converts methane to C2 hydrocarbons through a network containing desired coupling and consecutive reactions as well as undesired deep oxidation/reforming. Catalyst ranking cannot be based on methane conversion alone. At minimum, the comparison must preserve the definitions and bases of CH4 conversion, C2 selectivity, C2 yield, ethylene/ethane split, CO/CO2 formation and catalyst stability.

OCM is particularly suitable for an autonomous-agent benchmark because a public industrial TEA is linked to a mature catalyst-specific kinetic model, while a large public high-throughput dataset can test literature/data intake and candidate ranking at scale.

### 1.2 Public TEA

**Cruellas et al. (2019), “Techno-economic analysis of oxidative coupling of methane: Current state of the art and future perspectives”, Energy Conversion and Management 198, 111789.**

- DOI: https://doi.org/10.1016/j.enconman.2019.111789
- Open author manuscript: https://pure.tue.nl/ws/portalfiles/portal/132348637/1_s2.0_S019689041930771X_main.pdf
- The study integrates a 1-D OCM reactor model with an Aspen Plus plant model. The reference catalyst is La2O3/CaO, with kinetics from Stansch et al. (1997).
- Reactor assumptions include 3 m diameter, 1 m/s inlet gas velocity, 0.5 bed porosity, 10 bar inlet pressure, 1 bar pressure drop and maximum axial length 15 m. Catalyst dilution and cooling tubes are included in the reactor design assumptions.
- The plant boundary includes 95% oxygen from cryogenic air separation (ASU), the strongly exothermic OCM reactor with internal cooling/high-pressure steam generation, rapid quench, cooling and water separation, amine-based CO2 removal, methanation, light-gas handling, cryogenic de-methanizer/de-ethanizer separation and ethane recycle.
- Reference case: CH4 conversion 31.8%, C2 selectivity 43.8%, C2 yield 13.9%, ethylene price 1,541 EUR/t.
- Higher-selectivity case: conversion remains 31.8%, C2 selectivity rises to 56.2%, yield is 17.9%, and ethylene price falls to 1,223 EUR/t.
- Higher-conversion case: conversion rises to 40.8%, selectivity remains 43.8%, yield is also 17.9%, and ethylene price is 1,460 EUR/t.
- The paper identifies approximately 25–30% C2 reactor yield as the target range for an ethylene cost below 1,000 EUR/t under industrially applicable conditions.

**Benchmark value:** At the same 17.9% C2 yield, improving selectivity rather than conversion gives a lower modeled ethylene cost (1,223 vs 1,460 EUR/t). This is a direct test case for whether an experimental activity/conversion leader remains the plant-cost leader.

### 1.3 Kinetics

**Stansch, Mleczko & Baerns (1997), “Comprehensive Kinetics of Oxidative Coupling of Methane over the La2O3/CaO Catalyst”, Industrial & Engineering Chemistry Research 36(7), 2568–2579.**

- DOI: https://doi.org/10.1021/ie960562k
- Ten-step kinetic model: three primary reactions and seven consecutive reactions.
- Experimental domain: 1 < pO2 < 20 kPa; 10 < pCH4 < 95 kPa; 700 < T < 955 °C; catalyst mass / standard-state volumetric flow ratio 0.76–250 kg s/m3.
- Hydrocarbon and CO oxidation use Hougen–Watson-type rate equations; other reactions use power-law equations.
- Estimated parameters include frequency factors, apparent activation energies and adsorption enthalpies. The reported mean prediction accuracy for methane/oxygen conversion and C2/carbon-oxide yields is approximately ±20%.

**Applicability boundary:** This is a La2O3/CaO-specific model, not a universal OCM model. It must not be transferred unchanged to Mn/Na2WO4/SiO2 or other catalyst families. Other catalyst families require their own kinetic sources or must be explicitly labelled as extrapolations.

### 1.4 Catalyst data

**Public high-throughput source:**

- CADS catalogue: https://cads.eng.hokudai.ac.jp/datamanagement/
- Dataset entry: https://cads.eng.hokudai.ac.jp/datamanagement/datasources/21010bbe-0a5c-4d12-a5fa-84eea540e4be/
- Associated paper: “High-Throughput Experimentation and Catalyst Informatics for Oxidative Coupling of Methane”, ACS Catalysis 2020, 10, 921–932.
- Dataset listing: 12,708 data points, 59 catalysts, 216 reaction conditions and three successive operations. CADS lists the dataset as Public, approximately 1.76 MB and 32 columns.

Other CADS OCM resources include a 2,700-row multicomponent La2O3-based catalyst dataset, a 2,928-row catalyst-informatics dataset, a 196-row NaMnW condition dataset and a 1,307-row literature/HTE dataset. These resources may overlap by paper, catalyst and experimental record; do not sum them as independent samples.

**Required data preflight:**
1. Download the raw CSV and inspect the 32-column schema, units, missingness and catalyst-composition encoding.
2. Establish whether rows represent raw measurements, repeated condition measurements or derived values; preserve the three successive-operation structure.
3. Harmonize conversion, selectivity and yield definitions and carbon basis; distinguish total C2, C2+, ethylene and ethane.
4. Deduplicate DOI, catalyst composition, conditions and repeat measurements.
5. Check whether La2O3/CaO has enough matched records in the HTE corpus. If not, use Stansch to reproduce the TEA baseline and keep the HTE ranking as a separate evidence layer.

### 1.5 Engineering requirements

1. **Oxygen supply / ASU:** The TEA uses 95% oxygen from cryogenic ASU. Model ASU CAPEX, power, oxygen purity/pressure and flow; oxygen is not a free feed.
2. **Heat management:** Strongly exothermic reaction; cooling tubes, heat recovery and hotspot risk affect selectivity and equipment size.
3. **Quench / consecutive reactions:** Rapid quench is required to limit undesired follow-up reactions of ethane/ethylene.
4. **Separation and recycle:** Water removal, CO2 removal, methanation, light-gas handling, cryogenic C2 separation and ethane recycle.
5. **Fuel/co-product credits:** Account for CO/H2/CH4 streams within the TEA boundary without double counting or omitting fuel value.

## 2. ODHE — Oxidative Dehydrogenation of Ethane

### 2.1 Why select ODHE?

ODHE converts ethane directly to ethylene. The main complication is that ethylene can be further oxidized to CO/CO2. Plant economics therefore depend not only on ethane conversion and ethylene selectivity but also on water/CO2 removal, compression, cryogenic separation and unreacted ethane recycle.

The strongest feature is a direct link between the 2024 B-CHA TEA and a 2024 B-CHA kinetics study. MoVTeNbO and other catalysts provide an independent catalyst-family comparison.

### 2.2 Public TEA

**Chen, Kuo, Lobo & Ierapetritou (2024), “Ethylene production: process design, techno-economic and life-cycle assessments”, Green Chemistry 26, 2903–2911.**

- DOI: https://doi.org/10.1039/D3GC03858K
- Open article: https://pubs.rsc.org/en/content/articlehtml/2024/gc/d3gc03858k
- The ODHE process uses boron-containing zeolite chabazite (B-CHA), with Aspen Plus V12 process simulation.
- ODHE reactor: 580 °C and 1 bar; feed composition 20 vol% ethane, 12 vol% oxygen and 68 vol% steam.
- The reported experimental/model benchmark outlet composition includes 18.8 mol% ethylene, 29.7 mol% H2O, 1.19 mol% CO and 1.08 mol% CO2. The experimental-scale description is 15 mL/min gas feed and 750 mg B-CHA.
- The process includes reaction, cooling/flash water removal, MDEA CO2 removal, dehydration, compression, low-temperature cooling, ethylene/ethane separation and ethane recycle.
- Reported ethylene minimum selling price: ODHE 790 USD/t ethylene; steam-cracking comparator 832 USD/t.
- Reported GHG intensity: ODHE 2.42 kg CO2-eq/kg ethylene; steam cracking 1.34 kg CO2-eq/kg ethylene. The paper identifies refrigerant and steam requirements as important environmental burdens.

**Important correction:** The “79.4 t/h ethylene from 88 t/h ethane and 35 t/h water” statement belongs to the steam-cracking comparison section. Do not copy those values into the ODHE task card. Extract ODHE throughput and streams only from the ODHE section, process flow diagram, stream tables and SI.

### 2.3 Kinetics

**Kuo et al. (2024), “Oxidative dehydrogenation of ethane over boron-containing chabazite”, Applied Catalysis A: General 680, 119740.**

- DOI: https://doi.org/10.1016/j.apcata.2024.119740
- B-CHA reports >70% ethylene selectivity and good time-on-stream stability over 500–600 °C; rates increase with time on stream.
- Apparent activation energy: 126 kJ/mol.
- Oxygen partial pressure has Langmuirian dependence.
- Ethane reaction order changes with temperature/mechanism. The abstract describes first-order dependence, while the conclusion gives ethane reaction orders of 1.21–1.53. Extract temperature-specific values from the article figures/SI; do not force a single fixed first-order expression.
- NMR/FTIR identifies defect trigonal boron B-OH species, including B(OSi)(OH)2, as involved in reaction initiation; rate increases with the number of B-OH sites.
- This kinetics source directly corresponds to the B-CHA catalyst used in the TEA.

**Independent catalyst-family kinetics:**

Che-Galicia et al. (2014), “Kinetic modeling of the oxidative dehydrogenation of ethane to ethylene over a MoVTeNbO catalytic system”, Chemical Engineering Journal 252, 75–88.

- DOI: https://doi.org/10.1016/j.cej.2014.04.042
- Compares four kinetic models based on LHHW and Mars–van Krevelen mechanisms; LHHW gives the best statistical description.
- COx can form from both ethane and ethylene; include ethylene overoxidation in the reaction network.
- This is MoVTeNbO-specific kinetics and must not be transferred to B-CHA.

### 2.4 Catalyst data

Build a source-matched corpus from original papers and SI. Candidate catalyst families include:

| Catalyst family | Evidence direction | Role |
|---|---|---|
| B-CHA | Kuo et al. 2024: TEA-matched catalyst, kinetics and stability | Primary baseline |
| MoVTeNbO / M1 | Che-Galicia et al. 2014: kinetic models and COx pathways | Independent kinetic comparator |
| h-BN | Multiple ODHE papers with conversion/selectivity data | Non-metal boron catalyst comparator; verify pretreatment and conditions |
| Li/MgO | Classical ODHE studies report ethylene selectivity/conversion | Traditional oxide comparator |
| VOx-based catalysts | Multiple oxide studies | Include only records with complete kinetics/conditions |

**Data maturity:** A direct B-CHA TEA/kinetics link and independent MoVTeNbO kinetics have been identified. No public ODHE HTE dataset comparable in scale to the OCM CADS 12,708-point dataset was identified in this scan. ODHE therefore needs a structured corpus from papers and SI. Run a data-volume preflight before calling the evidence sufficient.

## 3. Prior-work / leakage audit

Audit scope: current Catalyst-Essay A34 branch files under agent/new_reactions, including README, PLAN_AI_CHAIN, A30/A31 protocol notes, A32/A33/A34 records, task cards and evaluation/run ledger, plus related Notion research records.

| Reaction | Prior record | New-test decision |
|---|---|---|
| NH3 decomposition | Multiple development/test runs | Exclude |
| NH3 synthesis | Multiple development/test runs | Exclude |
| CO2-to-methanol | Multiple development/test runs | Exclude |
| PDH | Candidate extraction, development runs and A27/A30/A31 records | Exclude |
| CO2 methanation | Development runs and model replay | Exclude |
| RWGS | Included in the 2026-11-11 PLAN_AI_CHAIN five-reaction plan | Do not present as an unplanned new reaction |
| Ethanol dehydration | Included in the same plan | Do not present as an unplanned new reaction |
| DRM | Separate Catalyst Longevity Benchmark research; not OCM | OCM is chemically distinct, but disclose the shared methane-conversion research area |
| OCM | No formal Agent run found in the audited task cards, run ledger or development plan | Provisional new candidate; complete DOI/PDF/cache/trace audit |
| ODHE | No formal Agent run found in the audited task cards, run ledger or development plan | Provisional new candidate; complete DOI/PDF/cache/trace audit |

This is a preliminary audit of the repository and visible Notion records, not proof of complete historical non-exposure. Before preregistration, inspect local PDF caches, DOI lists, Agent traces, knowledge/vector stores and reaction identifier aliases. Any data previously used for model debugging, prompt changes or scorer development disqualifies that reaction from a fully unseen test.

## 4. A34 compatibility and engineering close-out

The current A34 a34.py PRICED_SPECIES mapping does not include CH4, C2H6 or O2. prices.json has a natural-gas reference price but does not yet define the two reaction-specific feed boundaries and oxygen supply route. Do not apply the generic price table blindly.

### OCM
- Define natural-gas/methane price, purity, desulfurization and feed boundary.
- Model 95% oxygen cryogenic ASU as equipment and power, not free O2.
- Independently account for reactor heat removal, cooling tubes, heat recovery and steam credit.
- Include quench, flash, CO2 removal, methanation, de-methanizer, de-ethanizer, refrigeration and ethane recycle.
- Align CO/H2/CH4 fuel/recycle routes with A33/A34 fuel checks.
- Harmonize C2 yield, C2 selectivity, ethylene selectivity and carbon-balance definitions.

### ODHE
- Define ethane feed price, purity, source and boundary; do not use steam-cracking comparator throughput as ODHE feed.
- Freeze oxygen source, purity, pressure and cost boundary; if onsite oxygen is assumed, include ASU equipment and energy.
- Include reactor, flash, MDEA CO2 removal, TEG dehydration, compression, low-temperature cooling, ethylene/ethane separation and ethane recycle.
- Account for ethylene overoxidation to COx.
- Record B-CHA time-on-stream activity evolution; do not assume constant activity without evidence.
- Keep MoVTeNbO kinetics separate from B-CHA parameters.

### Shared A34 interface
- Task cards must define stoichiometry, product specification, capacity, operating hours, feed basis and plant boundary.
- Add sourced, year-specific, unit-consistent CH4/C2H6/O2/steam/utility prices or internal supply models.
- Ensure feed_price covers fresh reactants without double charging internally generated/recycled streams.
- Ensure plant_cost uses only the record contract and passes portability tests.
- Equipment auto-list must cover ASU, heaters, heat exchangers, separators, compressors, refrigeration and distillation columns.
- Independently recalculate material/element/carbon balances, energy balance, oxygen demand, reaction heat, CAPEX and product cost.

## 5. Preflight and freeze sequence

Suggested order; exact thresholds remain to be agreed with the supervisor:

1. Source audit: download TEA, kinetics, catalyst papers and SI; record DOI, page, table/figure, raw value, unit and extraction method.
2. Data sufficiency: inspect CADS schema and duplicates for OCM; count usable papers/records, catalyst coverage and condition coverage for ODHE. Stop or replace a candidate if a reliable comparison cannot be built.
3. TEA replay: reproduce key streams, capacity, cost boundary and major equipment using deterministic models. Report deviations; do not tune assumptions merely to force agreement.
4. Kinetics validation: validate the TEA-matched catalyst kinetics; other catalysts need their own parameters or explicit extrapolation uncertainty.
5. Engineering closure: pass A34 feed-price, record-portability, equipment, heat/material/pressure/separation and fuel checks.
6. Leakage audit: inspect DOI/PDF/cache/trace/datasets/task cards/model and prompt change history.
7. Freeze: register commit SHA, prompts, model/router, tool versions, prices, task cards, TEA baselines, scorer and budget.
8. Independent test: only then start formal builds. Preserve failures and invalid runs; do not modify the system mid-test and count subsequent runs under the same frozen version.

Proposed repeat count: three independent builds per reaction. Repeat count, turn/token/USD budgets, success thresholds and human-intervention rules require supervisor confirmation before preregistration.

## 6. Recommendation for supervisor review

Submit both candidates for review:

- **OCM:** high-throughput, large structured dataset and complex reaction network; public HTE plus TEA-linked classical kinetics.
- **ODHE:** literature-based catalyst corpus, catalyst-specific kinetics and strong coupling between selectivity and downstream separation economics; 2024 TEA and B-CHA kinetics are directly linked.

Ask the supervisor to approve the two candidates after reviewing the source dossier and data-sufficiency preflight. Until then, both remain proposed candidates, not registered blind tests.

## 7. Core sources

### OCM
1. Cruellas et al. (2019), Energy Conversion and Management 198, 111789. DOI: https://doi.org/10.1016/j.enconman.2019.111789. Open PDF: https://pure.tue.nl/ws/portalfiles/portal/132348637/1_s2.0_S019689041930771X_main.pdf
2. Stansch, Mleczko & Baerns (1997), Ind. Eng. Chem. Res. 36, 2568–2579. DOI: https://doi.org/10.1021/ie960562k
3. “High-Throughput Experimentation and Catalyst Informatics for Oxidative Coupling of Methane” (2020), ACS Catalysis 10, 921–932. ACS: https://pubs.acs.org/doi/10.1021/acscatal.9b04531
4. CADS public data catalogue: https://cads.eng.hokudai.ac.jp/datamanagement/
5. 12,708-row HTE OCM dataset: https://cads.eng.hokudai.ac.jp/datamanagement/datasources/21010bbe-0a5c-4d12-a5fa-84eea540e4be/

### ODHE
1. Chen, Kuo, Lobo & Ierapetritou (2024), Green Chem. 26, 2903–2911. DOI: https://doi.org/10.1039/D3GC03858K. Open article: https://pubs.rsc.org/en/content/articlehtml/2024/gc/d3gc03858k
2. Kuo et al. (2024), Applied Catalysis A: General 680, 119740. DOI: https://doi.org/10.1016/j.apcata.2024.119740
3. Che-Galicia et al. (2014), Chemical Engineering Journal 252, 75–88. DOI: https://doi.org/10.1016/j.cej.2014.04.042

### Project provenance
- Agent project: https://github.com/stloendays/Catalyst-Essay
- A34 source branch: https://github.com/stloendays/Catalyst-Essay/tree/claude/a34-feed-price-portability
- Historical development plan: https://github.com/stloendays/Catalyst-Essay/blob/claude/a34-feed-price-portability/agent/new_reactions/PLAN_AI_CHAIN.md
- A34 implementation: https://github.com/stloendays/Catalyst-Essay/blob/claude/a34-feed-price-portability/agent/new_reactions/auto_agent/a34.py

**Final status: OCM = proposed candidate; ODHE = proposed candidate. Both await raw-data preflight, complete leakage audit, supervisor approval and formal preregistration.**
