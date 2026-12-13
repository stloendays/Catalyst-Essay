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
| TEA catalyst | Mn–Na2WO4/SiO2 family (Godini 2024); La2O3/CaO only in secondary Cruellas TEA | B-containing chabazite (B-CHA) |
| Kinetics anchor | Stansch et al. (1997), 10-step La2O3/CaO network | Kuo et al. (2024), B-CHA kinetics |
| Additional kinetics | Catalyst-specific models for Mn/Na2WO4/SiO2 and other families | Che-Galicia et al. (2014), MoVTeNbO; other catalyst-specific studies |
| Public catalyst data | CADS HTE: 12,708 rows, 59 Name labels incl. Blank, 216 conditions; raw file is not for redistribution | Multi-paper corpus: B-CHA, MoVTeNb-M1, NiSnOx, VOx/Al2O3 and commercial MoVNbTeOx variants; no comparable single HTE database identified |
| Main scientific challenge | C2 selectivity vs conversion, consecutive oxidation, exothermic heat management | Ethylene overoxidation, activity/selectivity, catalyst-state evolution |
| Main process challenge | Cryogenic ASU, reactor cooling/quench, methanation, cryogenic C2 separation and recycle | Water/CO2 removal, dehydration, compression, cryogenic ethylene/ethane separation and recycle |
| Agent test emphasis | Large structured-data extraction, deduplication, condition matching, ranking inversion | Sparse/multi-paper kinetics, cross-catalyst model discipline, separation economics |

Both reactions produce ethylene, enabling a shared product-cost reporting unit (USD/t ethylene). Their feedstocks, reaction networks, process boundaries and reference TEA assumptions remain different; absolute TEA costs must not be compared as if they described the same plant.

## 1. OCM — Oxidative Coupling of Methane

### 1.1 Why select OCM?

OCM converts methane to C2 hydrocarbons through a network containing desired coupling and consecutive reactions as well as undesired deep oxidation/reforming. Catalyst ranking cannot be based on methane conversion alone. At minimum, the comparison must preserve the definitions and bases of CH4 conversion, C2 selectivity, C2 yield, ethylene/ethane split, CO/CO2 formation and catalyst stability.

OCM is particularly suitable for an autonomous-agent benchmark because a public industrial TEA is linked to a mature catalyst-specific kinetic model, while a large public high-throughput dataset can test literature/data intake and candidate ranking at scale.

### 1.2 Public TEA

**Primary matched-family TEA: Godini et al. (2024), “Techno-Economic Analysis of Ethylene Adsorptive Separation Using Zeolite 13X in Oxidative Coupling of Methane Integrated Process”, Processes 12(8), 1759.**

- DOI: [10.3390/pr12081759](https://doi.org/10.3390/pr12081759)
- The integrated OCM process uses the Mn–Na2WO4/SiO2 catalyst family, which matches the principal CADS HTE catalyst family more closely than the La2O3/CaO system used in the 2019 Cruellas TEA.
- The TEA uses miniplant-derived OCM performance as an industrial process-model input. Reported reference performance includes approximately 45% CH4 conversion, 60% C2 selectivity and 20% ethylene yield at 820 °C and CH4/O2 = 2, with CO2 dilution and pressure above 5 bar.
- The plant is an integrated multi-product process with OCM, CO2 removal, ethylene/ethane separation, ethane dehydrogenation, methane reforming and CO2 hydrogenation. The paper compares zeolite-13X adsorptive separation with cryogenic separation.
- The reported economics therefore belong to an integrated multi-product process and coproduct boundary. Do not treat its specific operating cost as a pure standalone OCM reactor cost or compare it directly with a single-product ethylene plant without reconciling coproduct credits and process scope.

**Supporting matched-catalyst experiment: Godini et al. (2014), “Performance Analysis of a Porous Packed Bed Membrane Reactor for Oxidative Coupling of Methane: Structural and Operational Characteristics”, Energy & Fuels 28, 877–890.**

- DOI: [10.1021/ef402041b](https://doi.org/10.1021/ef402041b)
- Uses Mn–Na2WO4/SiO2 and reports 25.5% C2 yield, 20.3% ethylene yield and 66% C2 selectivity under a 20%-diluted atmosphere at CH4/O2 = 2.
- CO2 dilution improved C2 yield by approximately 1–2 percentage points compared with nitrogen dilution in the reported membrane-reactor experiments.

**Secondary single-product TEA comparator: Cruellas et al. (2019), Energy Conversion and Management 198, 111789.**

- DOI: [10.1016/j.enconman.2019.111789](https://doi.org/10.1016/j.enconman.2019.111789)
- This study uses La2O3/CaO and Stansch et al. kinetics. It remains useful as an independent OCM process/TEA reference, but it is not the directly matched catalyst baseline for the Mn–Na2WO4/SiO2 HTE corpus.


### 1.3 Kinetics

**Primary matched-family mechanism: Karakaya et al. (2018), “A detailed reaction mechanism for oxidative coupling of methane over Mn/Na2WO4/SiO2 catalyst for non-isothermal conditions”, Catalysis Today 312, 10–22.**

- DOI: [10.1016/j.cattod.2018.02.023](https://doi.org/10.1016/j.cattod.2018.02.023)
- Develops a reduced gas-phase + heterogeneous surface kinetic mechanism for Mn/Na2WO4/SiO2, validated against non-isothermal packed-bed experiments over a range of temperatures, GHSV and CH4/O2 ratios.
- Uses a 1-D packed-bed reactor model with mass and energy conservation and Dusty-Gas transport (ordinary/Knudsen diffusion plus pressure-driven Darcy flow).
- The experimental catalyst formulation in the paper is 12 wt% Mn and 20 wt% Na2WO4 on SiO2. It is a catalyst-family match, not necessarily the exact composition of each CADS record or the 2014 membrane-reactor reference.
- The model explicitly captures strong exothermicity, gas-phase chemistry and surface reactions. It is therefore a better kinetic anchor for the Mn/Na2WO4/SiO2 family than the La2O3/CaO Stansch model.

**Additional catalyst-specific kinetics: Tiemersma et al. (2012), “A kinetics study for the oxidative coupling of methane on a Mn/Na2WO4/SiO2 catalyst”, Applied Catalysis A: General 433–434, 96–108.**

- DOI: [10.1016/j.apcata.2012.05.002](https://doi.org/10.1016/j.apcata.2012.05.002)
- Provides experimental kinetic data for the Mn/Na2WO4/SiO2 catalyst family and can support rate-law cross-checks. Extract the exact parameter table and applicable domain before using it in the frozen model.

**Secondary, different-catalyst comparator: Stansch, Mleczko & Baerns (1997), La2O3/CaO.**

- DOI: [10.1021/ie960562k](https://doi.org/10.1021/ie960562k)
- Ten-step model (three primary and seven consecutive reactions). Keep this model attached to La2O3/CaO only; do not transfer it to Mn/Na2WO4/SiO2 records.


### 1.4 Catalyst data

**CADS public high-throughput dataset:**

- [CADS dataset page](https://cads.eng.hokudai.ac.jp/datamanagement/datasources/21010bbe-0a5c-4d12-a5fa-84eea540e4be/)
- HTE paper: Nguyen et al. (2020), ACS Catalysis 10, 921–932. DOI: [10.1021/acscatal.9b04293](https://doi.org/10.1021/acscatal.9b04293).
- The CADS live table contains 12,708 rows, 59 Name labels including a Blank control, 58 non-blank labels, and 216 condition combinations. Row-count distribution observed: 58 labels have 216 rows and one label has 180 rows.
- Raw schema: 33 columns including the row index (32 scientific fields). It contains catalyst identity/composition, support, temperature, total/Ar/CH4/O2 flows, contact time, CH4/O2 ratio, conversion, C2/CO/CO2 yields and selectivities.
- Condition levels include 700, 750, 775, 800, 850 and 900 °C; CH4/O2 ratios 2, 3, 4 and 6; contact times 0.38, 0.50 and 0.75. The dataset has Ar flow/partial-pressure information but no explicit total reactor pressure field.
- The dataset includes Mn–Na2WO4/SiO2 and a range of support/promoter substitutions, making it useful for catalyst-family ranking and structured extraction.

**Data access restriction:** CADS labels the dataset “Not for redistribution”. Do not upload the raw CSV to GitHub. The repo contains only an aggregate-only QA script; users run it on a local download.

**Aggregate-only data QA observed on the live CADS table:**

- Core performance fields have no missing rows; exact Name + condition duplicate keys = 0.
- Derived selectivity-closure proxy, defined here only as C2s + COs + CO2s (not a source-defined carbon balance): 5,953/12,708 rows (46.8%) lie in 90–110; 1,761 (13.9%) are below 90; 4,994 (39.3%) are above 110.
- 118 rows have at least one of C2s, C2H6s, C2H4s, COs or CO2s above 100%; 12 rows have C2y greater than CH4_conv.
- Under the provisional 90–110 diagnostic band, all 59 labels retain at least 52 rows; median 102 rows per label and 33 labels retain at least 100 rows.

These diagnostics are not yet an approved exclusion rule. The ACS SI’s “poor data” note refers specifically to omitting C2 yield <10% during Random Forest training, not to a universal experimental-data QC exclusion. Keep low-yield records in the Agent benchmark and preserve the full dataset; report any QC-filtered analysis as a sensitivity result only.

Full QA details and local-only script: [preflight/OCM_DATA_QA.md](../preflight/OCM_DATA_QA.md) and [preflight/ocm_cads_preflight.py](../preflight/ocm_cads_preflight.py).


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

- DOI: [10.1039/D3GC03858K](https://doi.org/10.1039/D3GC03858K)
- Uses B-containing chabazite (B-CHA) and Aspen Plus V12.
- Reported ODHE plant capacity: 733,000 t/y ethylene (91.6 t/h at 8,000 operating hours/year).
- Reactor design basis: 580 °C and 1 bar.
- Reported ethylene minimum selling price: 790 USD/t; steam-cracking comparator: 832 USD/t.
- Total capital cost: 706.13 million USD; annual manufacturing cost: 577.95 million USD/year.
- Historical price assumptions include ethane 200 USD/t, oxygen 85 USD/t, B-CHA catalyst 165,000 USD/t and a 12-month catalyst life. These are source-year assumptions, not current market prices.
- The process includes reactor, cooling/flash water removal, MDEA CO2 removal, TEG dehydration, compression, low-temperature cooling, ethylene/ethane separation and ethane recycle.
- The paper uses kinetics for the main reaction, but models side reactions with RStoic because detailed side-reaction kinetics were insufficient. This is an important model limitation.

**Source-basis conflicts to resolve before any task card or frozen TEA:**

1. Main text Section 3.2 describes the experimental feed as 20 vol% ethane, 12 vol% oxygen and 68 vol% steam.
2. SI Experimental Procedures instead describes 20 vol% ethane, 12 vol% oxygen and 68 vol% helium (He).
3. SI Table S3 reports zero external water input per kg ethylene, while listing low-pressure and high-pressure steam as process outputs.
4. The main text reports 113 t/h ethane and 298 t/h oxygen for 91.6 t/h ethylene. SI inventory reports 1.24 kg ethane and 3.25 kg oxygen per kg ethylene. The 298 t/h oxygen appears to be a total process-level input; the oxygen-enrichment furnace receives oxygen-containing off-gas, so reactor-feed oxygen must be separated from furnace oxygen and total fresh oxygen supply.
5. Do not hard-code 298 t/h as reactor oxygen consumption or silently choose steam/He. Reconstruct the stream boundary and feed basis from the process diagram, SI and experimental methods first.


### 2.3 Kinetics

**B-CHA kinetics matched to the TEA: Kuo et al. (2024), “Oxidative dehydrogenation of ethane over boron-containing chabazite”, Applied Catalysis A: General 680, 119740.**

- DOI: [10.1016/j.apcata.2024.119740](https://doi.org/10.1016/j.apcata.2024.119740)
- B-CHA reports >70% ethylene selectivity over 500–600 °C.
- Apparent activation energy for ethane consumption: 126 kJ/mol.
- Oxygen partial pressure shows Langmuirian dependence; the article abstract describes first-order ethane dependence. Extract full temperature-specific rate equations and parameter covariance from the article/SI before implementing a kinetic model.
- The study reports good time-on-stream stability, while rates increase with time. Do not assume constant activity without checking the source's time-on-stream protocol.

**Independent MoVTeNbO kinetics: Che-Galicia et al. (2014), Chemical Engineering Journal 252, 75–88.**

- DOI: [10.1016/j.cej.2014.04.042](https://doi.org/10.1016/j.cej.2014.04.042)
- Experimental domain: 400–480 °C; ethane and oxygen inlet partial pressures 5.0–24.2 kPa; space-times 10–140 gcat·h/mol.
- Reported ethane conversion 17–85% and ethylene selectivity 76–96%.
- Compares LHHW and Mars–van Krevelen model variants; LHHW gives the best statistical fit.
- Includes COx formation from both ethane and ethylene. Keep this model specific to MoVTeNbO.

**Process-relevant commercial MoVNbTeOx kinetics: Weis et al. (2026), Industrial & Engineering Chemistry Research 65(40), 21525–21541.**

- DOI: [10.1021/acs.iecr.6c02345](https://doi.org/10.1021/acs.iecr.6c02345)
- Commercial OxyMax E MoVNbTeOx catalyst variants A/B/C; a 13-step network is used to describe product formation.
- Process-relevant conditions include approximately 3.5 bar, O2/C2H6 = 0.373, H2O/C2H6 = 0.427, and WHSV 0.7–8.6 h-1; pressure is varied over approximately 2.3–5.5 bar.
- Reported apparent activation energies: ethylene 86 kJ/mol, acetic acid 56 kJ/mol, CO 125 kJ/mol and CO2 116 kJ/mol.
- This is a separate catalyst family and product slate; include acetic acid as a coproduct and do not transfer its kinetics to B-CHA.


### 2.4 Catalyst data

The initial source corpus supports at least five catalyst-family groups:

| Family | Evidence source | Evidence role |
|---|---|---|
| B-CHA | Kuo et al. 2024 + Chen et al. 2024 TEA | Direct TEA/kinetics matched baseline |
| MoVTeNb-M1 | de Arriba et al. 2022 + Che-Galicia et al. 2014 | Catalyst comparison and detailed kinetics |
| NiSnOx | de Arriba et al. 2022 | Independent rate/selectivity comparator |
| VOx/Al2O3 | de Arriba et al. 2022 | Independent rate/selectivity comparator |
| Commercial MoVNbTeOx / OxyMax E | Weis et al. 2026 + SI | Process-relevant conditions, apparent kinetics, catalyst variants and stability |

**Multi-catalyst comparison source:**

de Arriba et al. (2022), *Evolution of optimal catalytic systems for the oxidative dehydrogenation of ethane*, Journal of Catalysis 408, 388–400. DOI: [10.1016/j.jcat.2021.07.015](https://doi.org/10.1016/j.jcat.2021.07.015).

- Compares MoVTeNb-M1, NiSnOx and VOx/Al2O3.
- Relevant rate measurements use 400 °C and C2H6/O2/He = 5/5/90.
- Reports ethane-consumption rates of approximately 0.68, 17.6 and 2.29 mmol gcat-1 h-1 for VOx/Al2O3, NiSnOx and MoVTeNb-M1, respectively; ethylene-formation rates are approximately 0.42, 14.9 and 2.27 mmol gcat-1 h-1.
- The paper provides selectivity-versus-conversion comparisons and catalyst-property/adsorption information. These records are valuable, but not all catalyst families have full reactor-scale kinetic models.

**2026 commercial catalyst SI data:**

- The SI includes 481 numeric table rows in S2.1, 46 in S2.2, 22 in S2.3 and 332 in S2.4. These are tabulated values, not a count of unique independent runs.
- A standard operating point was repeated 15 times; the paper reports mean values with ±2σ error bars.
- The SI explicitly defines carbon-based conversion/selectivity using ethylene, acetic acid, CO, CO2, methane and acetylene product flows. This is a useful data-quality/measurement protocol.

**Data sufficiency judgement:** unlike OCM, ODHE does not have a single public HTE dataset of comparable size. However, the combination of a TEA-matched B-CHA dataset, an independent MoVTeNbO kinetic model, a three-family catalyst comparison and a process-relevant commercial MoVNbTeOx study is sufficient to continue building a source-tracked multi-paper corpus. The benchmark must keep the catalyst-specific evidence tiers separate.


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
1. Godini et al. (2024), *Techno-Economic Analysis of Ethylene Adsorptive Separation Using Zeolite 13X in Oxidative Coupling of Methane Integrated Process*, Processes 12(8), 1759. DOI: https://doi.org/10.3390/pr12081759.
2. Godini et al. (2014), *Performance Analysis of a Porous Packed Bed Membrane Reactor for Oxidative Coupling of Methane*, Energy & Fuels 28, 877–890. DOI: https://doi.org/10.1021/ef402041b.
3. Godini et al. (2019), *A multi-perspectives analysis of methane oxidative coupling process based on miniplant-scale experimental data*, Chemical Engineering Research and Design 151, 56–69. DOI: https://doi.org/10.1016/j.cherd.2019.08.002.
4. Karakaya et al. (2018), *A detailed reaction mechanism for oxidative coupling of methane over Mn/Na2WO4/SiO2 catalyst for non-isothermal conditions*, Catalysis Today 312, 10–22. DOI: https://doi.org/10.1016/j.cattod.2018.02.023.
5. Tiemersma et al. (2012), *A kinetics study for the oxidative coupling of methane on a Mn/Na2WO4/SiO2 catalyst*, Applied Catalysis A: General 433–434, 96–108. DOI: https://doi.org/10.1016/j.apcata.2012.05.002.
6. Cruellas et al. (2019), Energy Conversion and Management 198, 111789 (secondary La2O3/CaO TEA comparator). DOI: https://doi.org/10.1016/j.enconman.2019.111789.
7. Stansch, Mleczko & Baerns (1997), Ind. Eng. Chem. Res. 36, 2568–2579 (La2O3/CaO kinetics only). DOI: https://doi.org/10.1021/ie960562k.
8. Nguyen et al. (2020), *High-Throughput Experimentation and Catalyst Informatics for Oxidative Coupling of Methane*, ACS Catalysis 10, 921–932. DOI: https://doi.org/10.1021/acscatal.9b04293.
9. CADS public data catalogue: https://cads.eng.hokudai.ac.jp/datamanagement/
10. 12,708-row HTE OCM dataset: https://cads.eng.hokudai.ac.jp/datamanagement/datasources/21010bbe-0a5c-4d12-a5fa-84eea540e4be/

### ODHE
1. Chen, Kuo, Lobo & Ierapetritou (2024), Green Chem. 26, 2903–2911. DOI: https://doi.org/10.1039/D3GC03858K. Open article: https://pubs.rsc.org/en/content/articlehtml/2024/gc/d3gc03858k
2. Kuo et al. (2024), Applied Catalysis A: General 680, 119740. DOI: https://doi.org/10.1016/j.apcata.2024.119740.
3. Che-Galicia et al. (2014), Chemical Engineering Journal 252, 75–88. DOI: https://doi.org/10.1016/j.cej.2014.04.042.
4. de Arriba et al. (2022), Journal of Catalysis 408, 388–400. DOI: https://doi.org/10.1016/j.jcat.2021.07.015.
5. Weis et al. (2026), Industrial & Engineering Chemistry Research 65(40), 21525–21541. DOI: https://doi.org/10.1021/acs.iecr.6c02345.

### Preflight artifacts
- OCM data QA: [preflight/OCM_DATA_QA.md](../preflight/OCM_DATA_QA.md)
- ODHE source inventory: [preflight/ODHE_SOURCE_INVENTORY.md](../preflight/ODHE_SOURCE_INVENTORY.md)
- Local aggregate-only CADS QA script: [preflight/ocm_cads_preflight.py](../preflight/ocm_cads_preflight.py)
- Preflight index: [preflight/README.md](../preflight/README.md)

### Project provenance
- Agent project: https://github.com/stloendays/Catalyst-Essay
- A34 source branch: https://github.com/stloendays/Catalyst-Essay/tree/claude/a34-feed-price-portability
- Historical development plan: https://github.com/stloendays/Catalyst-Essay/blob/claude/a34-feed-price-portability/agent/new_reactions/PLAN_AI_CHAIN.md
- A34 implementation: https://github.com/stloendays/Catalyst-Essay/blob/claude/a34-feed-price-portability/agent/new_reactions/auto_agent/a34.py

**Current status: OCM = CONDITIONAL GO; ODHE = CONDITIONAL GO for continued source/data preflight. Neither is preregistered, frozen or approved as a blind test. OCM has a raw-data license restriction and selectivity-closure diagnostics to reconcile; ODHE has unresolved TEA/SI feed-basis and oxygen-boundary discrepancies. Complete source/cache/trace leakage audit and supervisor review before formal registration.**
