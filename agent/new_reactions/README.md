# AI-run pipeline on two new reactions: propane dehydrogenation and CO2 methanation (2026-11-10)

The paper's chain (literature -> extracted records -> plant model -> paper ranking vs plant-cost ranking -> where the
cost sits -> what a catalyst would need) run end to end by the agent on two reactions the paper does not cover.
Same logic as the NH3 and methanol chains; the steps that changed are the OCR (Docling instead of page images) and
the two plant models. Everything below was produced in one session, 20:01-21:05 (UTC+8), without hand edits to the
extracted data.

## Pipeline

| Stage | Tool | Output |
|---|---|---|
| 1 search + screening | `search_openalex.py`, `pick.py` (OpenAlex, open-access filter, title search) | `candidates_*.csv`, `selected_*.json` |
| 2 download | `fetch_oa.py` (every OpenAlex OA location, PDF checked against DOI/title), then `nus-fetch` headless | `pdf/` (git-ignored), `fetch_*.json` |
| 3 OCR / layout | [Docling](https://github.com/docling-project/docling) 2.x on GPU (TableFormer ACCURATE, OCR on, figure crops at 4x) in `D:\Tools\docling-env` | `ocr/` (git-ignored) |
| 4 extraction | `extract_new.py`: gpt-5.5, strict JSON schema per reaction, Docling Markdown + up to 12 performance-figure crops per paper, same copy-as-printed rules as `agent/extraction` | `raw/<rxn>/*.json`, `token_usage.csv` |
| 5 normalisation | `normalize.py`: units, composition by element, productivity from printed rate or feed flow x X x S (flagged), deactivation constant from initial/final conversion; physical gate: printed rate > 50 kg kg-1 h-1 is a unit error | `data/<rxn>_records.csv` |
| 6 self-check | `verify.py`: every value marked as printed must appear as a number in the Docling text or the PDF text layer | `results/verify_*.csv` |
| 7 plant models | `plant_models.py`, `params_process.json` + `build_params.py` (metal prices = frozen NH3 set + USGS MCS 2026, as in `analysis/meoh_catalyst_cost_2026_10_06`) | `params.json` |
| 8 analysis | `analyze.py`, `sensitivity.py`, `make_figure.py` | `results/` |
| ledger | `ledger_report.py`, `stages.json` | `results/ledger_*.json/csv` |

Plant models. PDH: Oleflex-type plant, 750 kt/y, 1.5 bar, H2/C3H8 = 0.5, per-pass conversion optimised up to
0.9 x equilibrium; propane, energy (reaction heat + throughput-proportional reheating/compression/separation,
calibrated to the 17.5 GJ/t purchased gas of a Catofin plant), capital (1.30 bn USD, annualised at 7 %/20 y) scaled
with reactor throughput and with the off-stream fraction of cyclic regeneration, catalyst (base + metals, Pt
recovered), H2 and light-ends fuel credits. CO2 methanation: staged adiabatic plant to 98 % overall conversion at
20 bar; H2, CO2, power, capital (175 EUR/kW_SNG, scaled with recycle and reactor volume), catalyst. Activity moves
from the lab to the plant by a first-order approach to equilibrium (`activity_scale`), so a kinetic-regime test (low
conversion) is not charged a recycle it would not have in a plant; selectivity keeps its lab value. Every parameter
and its source: `SOURCES.md`. Reference plants: 772 USD/t propylene (propane 491, i.e. 64 %); 1,899 USD/t CH4 =
123 USD/MWh HHV at 3 USD/kg H2 (Becker, Penev & Braun 2019 report 132 USD/MWh at 3 USD/kg and 65 % capacity factor).

## Numbers

| | PDH | CO2 methanation |
|---|---:|---:|
| papers selected / downloaded / with usable records | 11 / 9 / 6 | 24 / 10 / 8 |
| records extracted / usable for the plant model | 109 / 59 | 329 / 255 |
| printed values found in the paper (self-check) | 326 / 326 | 525 / 570 (38 of the 45 are x-axis temperatures of plots) |
| plot readings (not checkable this way) | 97 | 664 |
| reference plant cost, largest share | 772 USD/t, propane 64 % | 1,899 USD/t, H2 81 % |
| within-paper groups; productivity leader is not the cheapest plant option | 3 of 5 (2 other catalyst, 1 other T); worst regret 157 % | 4 of 10 (2 + 2); regret <= 0.05 % |
| conversion leader is not the cheapest | 4 of 5; worst regret 381 % | 5 of 10; regret <= 0.2 % |
| share of the cost gap to the reference (one-at-a-time swaps) | selectivity 56 %, activity 24 %, temperature 17 %, stability 1 %, metal 1 % | activity 96 %, metal 3 %, temperature 2 % |
| cost change at the reference | +1 pt selectivity -5.7; activity x2 -2.3; cycle x10 -0.2; propane -10 USD/t -12.0 | best literature catalyst -17.0 (-0.9 %); activity x2 -6.5; H2 -0.25 USD/kg -128 |
| records below the reference plant | 13 of 59 | 159 of 255 |

Sensitivity (`results/sensitivity_*.csv`; propane 373-650 USD/t, gas 12 USD/GJ, capex x0.5-1.5, approach 0.8,
3 bar, catalyst life 1 y, 2 h regeneration; H2 2-6 USD/kg, CO2 50 USD/t, capex 130-1000 EUR/kW, 1 bar, catalyst
life 1 y): the largest cost share stays propane (54-75 %) and H2 (71-90 %); the productivity leader differs from the
cheapest option in 3-4 of 5 PDH groups and 4-5 of 10 methanation groups; +1 point selectivity is worth 2.3-9.0 USD/t
propylene against 0.25-0.76 for a 10 % activity gain.

Read with the numbers: lab selectivities are initial gas-phase values; the industrial 0.87 includes coke and
separation losses, so "below the reference" compares different bases. 20 of 59 PDH records were measured at less
than half the plant per-pass conversion, so their selectivity at plant conversion is not known.

## Time and cost

| | |
|---|---:|
| wall clock, search to figures (includes two superseded runs and writing the code) | 64 min |
| Docling, 19 PDFs / 251 pages on the RTX 5060 | 390 s (1.6 s per page) |
| extraction, final pass, 19 papers, 6 in parallel | 9.5 min wall; 116 s and 36 k tokens per paper |
| LLM cost, final pass | USD 9.83 (USD 0.52 per paper) |
| LLM cost, everything logged incl. the superseded first pass | USD 15.17 (1.06 M tokens) |
| methanol extraction (page images, 4 passes incl. SI), for comparison | ~150 k tokens, USD 2.2 per paper |
| manual baseline (single extraction + verification, Gartlehner et al.) | 107 min per paper |

Prices: gpt-5.5 at USD 5 / 30 per M input / output tokens. Two killed first-pass calls are not in the log.

## Not covered

Main text only (no SI pass). Elsevier, RSC and MDPI PDFs that need a browser check were skipped rather than handed
to the user; Docling crops are main-text figures only. Plant parameters are open-literature values (see
`SOURCES.md`); none were checked with plant operators.

## Autonomous agent on the masked database (API-YES, gpt-5.6-sol)

`auto_agent/runner.py --db pdh|ch4`: the agent gets the usable records of this run as a database with paper codes
instead of DOIs, the conditions, lab conversion and the reactant conversion rate visible, and product selectivity and
the stability test masked (`auto_agent/build_db.py`). `reveal` uncovers one cell for one budget unit (30 % of the
masked cells), as in the online label-reveal experiments of the ICML line. It sources plant data with web search,
writes its own plant model and analysis code and the report (`auto_agent/runs/<run>/report.md`); nothing from the
hand-built model above is visible to it. Scored with `auto_agent/evaluate_agent.py` and by rerunning its own scripts
on the fully revealed database (`runs/<run>_oracle/`).

| | PDH | CO2 methanation |
|---|---:|---:|
| wall time, tool turns | 9.8 min, 21 | 10.3 min, 28 |
| tokens (all through API-YES) | 0.79 M | 1.07 M |
| list-price equivalent (gpt-5.5 rates) | USD 4.6 | USD 6.0 |
| reveal budget used | 35 / 35 (27 selectivity, 8 stability) | 153 / 153 (118 selectivity, 35 stability) |
| bottleneck stated by the agent | propane feed and selectivity; metal price and regeneration never dominant | H2 price (90 % of its reference cost); catalyst direct cost negligible |
| same as the hand-built chain | yes | yes |
| plant choice of the agent | PDH-015 PtGa/SiO2 600 C | CH4-036 Ni/TiO2 350 C |
| its own model on the fully revealed database | same record (budget lost nothing) | CH4-108, 0.27 % cheaper |
| rank / regret of its choice in the hand-built model | 15 of 59, +4.6 % | 159 of 255, +0.9 % |
| rank correlation of its model with the hand-built model (all records) | Spearman 0.945; top 5 all Pt-Ga / Pt-Sn on SiO2 | (its script prints groups only) |

The agent kept to the rules: its web searches were plant, price and TEA queries (trace.jsonl); it treated masked
records as uncostable instead of guessing, and stated the residual risk of the masked cells.

## Sample extension (in progress, 2026-11-10; advisor: this goes into the main text as the extension to new reactions)

Target about 30 usable papers per reaction. The model difference between the hand-built chain and the agent's own
plant model is reported as model uncertainty.

- `search_more.py`: OpenAlex, open-access articles with the reaction in the title since 2010, minus the papers
  already fetched. For methanation the title filter keeps only titles that contain "methanation" (OpenAlex stems the
  word to "methane"; the stemmed first pass is kept as `screen_ch4_stemmed_discard.csv`).
- `screen_llm.py`: title + abstract screening by gpt-5.6-sol through API-YES, 40 papers per call (37 calls,
  0.43 M tokens). PDH 287 of 589 included (168 high confidence), methanation 515 of 762 (259 high).
- `selected2_*.json`: 45 high-confidence non-Elsevier papers per reaction, by citations; `fetch2_*.json` download log.
  `elsevier_candidates_*.txt`: high-confidence Elsevier papers (22 PDH, 125 methanation) that need the browser check.
- `auto_agent/build_db.py` keeps record ids and paper codes stable; the 19-paper database used by the agent runs is
  frozen as `auto_agent/db/truth_v1_19papers.json`.
- `../extraction/llm_route.py`: "model not supported" (API-YES does not serve gpt-5.5 at present) now moves the call to
  the next route, so extraction stays on gpt-5.5 for the whole data set.

Next: Docling and gpt-5.5 extraction of the new papers (images only for figures whose caption names performance),
then the same normalisation, self-check and analysis; the agent then only chooses what to reveal, and both frozen plant
models cost the records.


## V3.3 performance roadmap (2026-11-14)

The next development priority is **V3.3.1 Engineering Audit**, not a new agent architecture.

- [Performance improvement roadmap](auto_agent/docs/V3_3_PERFORMANCE_ROADMAP.md)
- [V3 five-layer design](auto_agent/docs/V3_FIVE_LAYER_DESIGN.md)
- [CH4 harness evaluation](auto_agent/evaluation/ch4_v31_test/CH4_HARNESS_TEST.md)

The audit first reconciles the model boundary with the D5.9 reference boundary (notably CO2 supply, SNG purification, cooling utilities and methanation-unit-only CAPEX). It then produces per-unit Energy and CAPEX ledgers with independent calculations. Do not alter reference values or tolerances to force a pass.

After the boundary and engineering audit, run at least three independent builds on frozen inputs before making a version-performance claim. V3.4 process-topology optimization and V3.5 decision-aware resource allocation remain future proposals, not implemented capabilities.

## New reaction benchmark candidates (2026-12-13; proposed, not preregistered)

A source-screening dossier has been added for two candidate reactions:

- **OCM — oxidative coupling of methane:** Godini et al. (2024) Mn–Na2WO4/SiO2 integrated TEA; Karakaya et al. (2018) non-isothermal Mn/Na2WO4/SiO2 kinetics; CADS HTE (12,708 rows, 59 labels including Blank, 216 conditions). Cruellas 2019 / Stansch 1997 remain secondary La2O3/CaO comparators.
- **ODHE — oxidative dehydrogenation of ethane:** Chen et al. (2024) B-CHA TEA and Kuo et al. (2024) B-CHA kinetics, plus de Arriba et al. (2022) three-family catalyst comparison, Che-Galicia et al. (2014) MoVTeNbO kinetics and Weis et al. (2026) commercial MoVNbTeOx process-relevant data.

Full source, data, engineering, A34 compatibility and leakage-screening notes: [OCM / ODHE candidate dossier](candidates/OCM_ODHE_BENCHMARK_CANDIDATES.md).

**Status after source preflight:** both are CONDITIONAL GO for continued data preparation, but neither is preregistered, frozen or run as a formal blind test. OCM has a CADS raw-data redistribution restriction and selectivity-closure diagnostics to reconcile. ODHE has main-text/SI feed-basis and process oxygen-boundary discrepancies to reconcile. Complete source/cache/trace leakage checks and supervisor approval before registration.

**Correction to the ODHE source interpretation:** the 79.4 t/h ethylene from 88 t/h ethane and 35 t/h water figures in the 2024 TEA paper belong to its steam-cracking comparator section; do not use them as ODHE feed/throughput.



## Source preflight results (2026-12-13)

- [Preflight index](preflight/README.md)
- [OCM CADS data QA](preflight/OCM_DATA_QA.md)
- [ODHE source inventory and TEA reconciliation](preflight/ODHE_SOURCE_INVENTORY.md)
- [Aggregate-only CADS QA script](preflight/ocm_cads_preflight.py)

The CADS dataset is marked “Not for redistribution”; do not commit its raw CSV. The QA script accepts a local CSV and writes only aggregate diagnostics plus a SHA-256 hash.

Both reactions remain CONDITIONAL GO. No A34 task card, price configuration, kinetics module or blind run has been created yet. This is deliberate: resolve source-basis conflicts and finish leakage audit before preregistration.
