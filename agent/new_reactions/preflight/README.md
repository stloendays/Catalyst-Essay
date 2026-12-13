# New-reaction source preflight

This folder contains source/data sufficiency checks only. No formal blind test is registered and no A34 Agent run has been started for OCM or ODHE.

## Decisions

| Candidate | Current decision | Main reason |
|---|---|---|
| OCM | CONDITIONAL GO | Large CADS HTE dataset, Mn–Na2WO4/SiO2-family TEA and kinetics exist; pressure/diluent mismatch and selectivity-closure diagnostics need reconciliation. |
| ODHE | CONDITIONAL GO | Direct B-CHA TEA/kinetics plus independent MoVTeNb-M1, NiSnOx, VOx/Al2O3 and commercial MoVNbTeOx evidence; 2024 TEA/SI feed and oxygen-boundary discrepancies need reconciliation. |

## Files

- [OCM CADS data QA](OCM_DATA_QA.md)
- [ODHE source inventory](ODHE_SOURCE_INVENTORY.md)
- [Aggregate-only CADS QA script](ocm_cads_preflight.py)

## Evidence discipline

- Candidate status is not preregistration or blind-test approval.
- Keep source versions, DOI, page/table/figure and units with every extracted value.
- Keep catalyst-specific kinetic models separate; do not transfer parameters across catalyst families.
- Keep process feed, reactor feed, recycle and furnace/utility streams separate.
- Preserve negative/invalid records; only apply filters that are source-supported and declared before scoring.
- Do not upload the CADS raw CSV. The source page says “Not for redistribution”; the script operates on a user-downloaded local copy and emits aggregate diagnostics only.
- Full local PDF-cache, DOI, vector-store and Agent-trace leakage audit remains outstanding.
