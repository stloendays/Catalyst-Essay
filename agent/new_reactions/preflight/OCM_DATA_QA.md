# OCM preflight — CADS HTE data and TEA/kinetics alignment

**Status: CONDITIONAL GO for data-preflight continuation. Not preregistered; no Agent run has started.**

Date: 2026-12-13

## 1. Source and access conditions

- Dataset: [CADS High-throughput OCM data](https://cads.eng.hokudai.ac.jp/datamanagement/datasources/21010bbe-0a5c-4d12-a5fa-84eea540e4be/)
- Primary dataset paper: Nguyen et al., *High-Throughput Experimentation and Catalyst Informatics for Oxidative Coupling of Methane*, ACS Catalysis 2020, 10, 921–932. DOI: [10.1021/acscatal.9b04293](https://doi.org/10.1021/acscatal.9b04293).
- The paper reports 12,708 data points for 59 catalyst entries, tested over 216 conditions in three successive operations. The ACS Supporting Information includes the list of best-yield conditions and HTS validation/reproducibility checks.
- **License/access warning:** the CADS dataset page explicitly says “Not for redistribution”. Do not commit the raw CSV, mirror it, or attach it to GitHub. Use a local user-downloaded copy only; commit the aggregate-only QA script and derived statistics.

## 2. Actual schema and coverage observed on the CADS page

The raw page schema contains 33 fields including the row index, i.e. 32 scientific fields:

- Catalyst identity/composition: Name, M1, M1_atom_number, M2, M2_atom_number, M3, M3_atom_number, Support, Support_ID, M2_mol, M3_mol, M1_mol%, M2_mol%, M3_mol%.
- Conditions: Temp, Total_flow, Ar_flow, CH4_flow, O2_flow, CT, CH4/O2.
- Performance: CH4_conv, O2_conv, C2y, C2H6y, C2H4y, COy, CO2y, C2s, C2H6s, C2H4s, COs, CO2s.

Aggregate coverage observed in the live public table:

| Diagnostic | Observed |
|---|---:|
| Rows | 12,708 |
| Name labels including Blank | 59 |
| Non-blank catalyst labels | 58 |
| Blank control rows | 216 |
| Rows per label | 58 labels × 216 rows; 1 label × 180 rows |
| Temperature levels | 700, 750, 775, 800, 850, 900 °C |
| Total flow levels | 10, 15, 20 mL/min |
| CH4/O2 ratios | 2, 3, 4, 6 |
| Contact time levels | 0.38, 0.50, 0.75 |
| Core performance fields missing | 0 rows |
| Duplicate Name + condition keys | 0 |

The page does not expose a total reactor pressure field. The data uses Ar flow/partial-pressure information as the diluent basis. This matters because the industrial TEA uses a CO2-diluted, elevated-pressure process basis.

## 3. Aggregate quality diagnostics

A derived diagnostic was calculated from the published fields:

**selectivity-closure proxy = C2s + COs + CO2s**

This is **not** described by the source as its official carbon-balance calculation. It is a screening diagnostic only; do not label it “measured carbon balance” or automatically filter records without checking the source definitions and calibration.

| Proxy range | Rows | Share |
|---|---:|---:|
| 90–110 | 5,953 | 46.8% |
| Below 90 | 1,761 | 13.9% |
| Above 110 | 4,994 | 39.3% |

- Proxy range: 9.8–321.69.
- 118 rows have at least one of C2s, C2H6s, C2H4s, COs or CO2s above 100%.
- Individual counts above 100%: C2s 12; C2H6s 2; C2H4s 0; COs 90; CO2s 17.
- 12 rows have C2y greater than CH4_conv.
- Under the provisional 90–110 closure band, all 59 labels still have at least 52 rows; median 102 rows per label; 33 labels have at least 100 rows.

**Interpretation:** the source dataset is large enough to retain useful coverage under a conservative sensitivity subset, but the selectivity-derived diagnostics show enough anomalous rows to require a source-definition and calibration audit. The 90–110 band is not yet an approved exclusion rule.

The ACS SI states that “poor data” in its Figure S7 means C2 yield below 10% omitted during Random Forest training; the authors note that this makes low-yield data difficult to predict. This is an ML training choice, **not** a blanket data-quality exclusion. Keep low-yield records in the Agent benchmark.

## 4. TEA alignment — improved primary source

### Primary: Godini et al. (2024)

*Techno-Economic Analysis of Ethylene Adsorptive Separation Using Zeolite 13X in Oxidative Coupling of Methane Integrated Process*, Processes 12(8), 1759. DOI: [10.3390/pr12081759](https://doi.org/10.3390/pr12081759).

- Uses Mn–Na2WO4/SiO2 catalyst family, matching the principal CADS catalyst family much better than the La2O3/CaO baseline in Cruellas et al. (2019).
- Uses miniplant-derived OCM performance and an integrated process model; reported reference inputs include approximately 45% CH4 conversion, 60% C2 selectivity and 20% ethylene yield at 820 °C and CH4/O2 = 2, with CO2 dilution and pressure above 5 bar.
- Process boundary includes OCM, downstream CO2 removal, ethylene/ethane separation, ethane dehydrogenation, methane reforming and CO2 hydrogenation; adsorption separation with zeolite 13X is compared with cryogenic separation.
- The model is an integrated multi-product process, not a simple single-product OCM plant. Preserve coproduct and process-boundary assumptions when comparing costs.

### Supporting experimental source

Godini et al. (2014), *Performance Analysis of a Porous Packed Bed Membrane Reactor for Oxidative Coupling of Methane: Structural and Operational Characteristics*, Energy & Fuels 28, 877–890. DOI: [10.1021/ef402041b](https://doi.org/10.1021/ef402041b).

- Mn–Na2WO4/SiO2 catalyst.
- Reports 25.5% C2 yield, 20.3% ethylene yield and 66% C2 selectivity under a 20%-diluted atmosphere at CH4/O2 = 2.
- Reports that CO2 dilution can improve C2 yield by about 1–2 percentage points relative to nitrogen dilution.

### Primary catalyst-specific kinetics

Karakaya et al. (2018), *A detailed reaction mechanism for oxidative coupling of methane over Mn/Na2WO4/SiO2 catalyst for non-isothermal conditions*, Catalysis Today 312, 10–22. DOI: [10.1016/j.cattod.2018.02.023](https://doi.org/10.1016/j.cattod.2018.02.023).

- Detailed gas-phase and heterogeneous surface elementary steps; reduced mechanism for computational efficiency.
- 1-D packed-bed reactor with mass/energy conservation and Dusty-Gas transport.
- Developed and validated against non-isothermal packed-bed experiments over varied temperature, GHSV and CH4/O2 ratios.
- Catalyst formulation in the study: 12 wt% Mn and 20 wt% Na2WO4 on SiO2. This is the same catalyst family, not necessarily the exact formulation of every CADS entry or the 2014 membrane-reactor reference.

### Secondary TEA comparator

Cruellas et al. (2019), Energy Conversion and Management 198, 111789. DOI: [10.1016/j.enconman.2019.111789](https://doi.org/10.1016/j.enconman.2019.111789).

This remains a useful single-product process/TEA comparator, but its La2O3/CaO catalyst and Stansch kinetics are not the same catalyst system as the Mn–Na2WO4/SiO2 HTE library. Do not describe it as the directly matched primary TEA.

## 5. Main alignment gaps

1. CADS records use Ar dilution and do not expose a total reactor-pressure field; the 2024 TEA uses CO2 dilution and elevated pressure. Do not transfer raw HTE rankings directly to the plant basis without a validated correction/model.
2. The 2018 kinetic model is Mn/Na2WO4/SiO2-family specific, but its exact formulation differs from several HTE entries and the 2014 membrane-reactor catalyst.
3. The 2024 integrated TEA includes several coupled process units and coproducts. Reconstruct the exact process boundary before using its cost as an OCM-only cost.
4. The selectivity-closure proxy requires validation against the source’s exact selectivity definitions and instrument calibration.

## 6. Decision and next steps

**Decision: CONDITIONAL GO.** The public HTE corpus, same-family TEA, membrane-reactor data and non-isothermal kinetic model are enough to continue preflight. Formal blind testing should wait until:

- [ ] Downloaded local CADS CSV is hashed and checked with the aggregate-only script.
- [ ] CADS source definitions and selectivity closure anomalies are reconciled.
- [ ] The TEA's CO2 dilution, pressure, reactor boundary and coproduct economics are mapped explicitly.
- [ ] Catalyst-specific kinetic applicability is assigned per record; no universal Mn/Na2WO4 kinetics is assumed.
- [ ] Full DOI/PDF/cache/trace leakage audit is completed.

## 7. Reproducible aggregate QA

Run the local-only script after downloading the CSV manually from CADS:

```bash
python agent/new_reactions/preflight/ocm_cads_preflight.py /path/to/local_cads_ocm.csv --out ocm_cads_aggregate_qa.json
```

The script emits only aggregate statistics and a SHA-256 hash; it does not write row-level data or upload the source CSV.
