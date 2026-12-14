# A35 development protocol

The question is whether whole-set price and portability checks can remove silent errors without excluding valid development records. The two development cases are nonoxidative propane dehydrogenation and carbon dioxide methanation, the latter with the atomic model enabled. Use one fresh build per case, the same code and the prior starting bibliographies. No additional evaluation builds are part of this development step.

## Comparisons

- Keep the price table, the 90% lower bound on fresh priced reactants, price conversions, plant checks, design handoff, and evaluation definitions. Report uncovered reactants separately.
- Check the reference and each usable record. Recalculate each candidate from its ten contract fields. Require a finite positive total on the reduced input and the price floor on both representations. Report the count and maximum relative change with the ordinary input as denominator. A relative difference above 0.000001 counts as changed for reporting only. Missing evidence can legitimately change a kinetic fit.
- Use A32, A33 and A34 development models in temporary copies for retrospective diagnostics only. A34 with its stored inputs is the primary compatibility comparison. The model check must pass both archived A34 development builds and retain both reference costs. Test the late failure, nonfinite cost, partial price coverage, unit conversion, and evidence-change cases explicitly.
- Keep process outcome, model checks, paired count, current analysis and sensitivity, report status, and scientific findings separate. The new development gate requires both builds with the same prospective implementation, all usable inputs paired, current artifacts and a complete report. Methanation also requires the atomic check and all 201 grid points. Report both planned cases even if either fails. No inference about unseen reactions from these two runs.

## Execution

Each development process has its own state, immutable source snapshot, extraction and property caches, route ledger, pool and engineering store. The checked PDF/OCR library stays shared. Use the existing model and personal routes, no advisor budget. Each build is limited to 300 turns and 40 USD list price. Review interruptions before a paid retry. Do not replace an unsuccessful scientific result. The A34 execution order and its assessment files remain unchanged.

## A35.1 interface repair

The A35 launches stay pinned to their starting commit. The follow-up revision is a separate implementation and needs its own development evidence. No changes to the running snapshots or to the scorer.

- The fired heater returned purchased energy but the fuel balance required purchased fuel. On a 10 GJ/t duty and 0.8 efficiency with no internal fuel, passing the heater result directly to the balance raised an error even though fuel use was 12.5 GJ/t. Historical PDH development calls also requested the absent field.
- Supply the same value under the fuel key, keep energy reporting, and count fuel once. Check direct equipment accounting, heat-duty transfer from the scaffold, fresh purchase, mixed fuel, excess internal fuel and an intentionally broken balance. Keep the original rejection for a mismatch.
- Apply the existing evaluator's cost-part sum tolerance and engineering checks to contract-only predictions. Keep the original results if revalidation fails.
- Restoring just the paper key in historical development builds tests dependence on paper-specific kinetic data. Compare the full record, its ten-field representation, and the same ten fields plus the paper key. Count cost changes above 1 ppm and compare the lowest-cost catalysts. Do not force equal costs or change the evaluation records.


## A35.2 matched decisions and the historical reaction series

This round supersedes the development-only schedule above. Use the same prospective implementation for both development builds. The two builds run together. Require the original cost and engineering checks, complete paired coverage, matching inputs for the model, the analysis and sensitivity, a finished report and the existing atomic requirements before registering the historical series. Run three independent builds per historical reaction, serially within a reaction and concurrently across reactions. Preserve interruptions without automatic paid retries. Finish every build before the original audits and scoring. These previously examined reactions measure development progress. Independent evaluation requires new reactions.

The analysis uses the existing matched groups and reports how often different experimental selectivities become a shared plant value. Reprice each group with the ten contract fields, then separately vary one explicitly named selectivity parameter at a time over its declared endpoints. Keep all alternatives in each group and compare at the same realized plant point. Exclude the entire group from that scenario if any competitor fails or the operating point changes. Record the reason. Count changes to the set of cheapest catalyst identities including ties. Report the largest percentage premium for retaining the cheapest original co-winner at the alternative conditions. A failure to identify a ranged selectivity parameter gives zero tested endpoints and supplies no robustness evidence.

The sensitivity focus uses the full parameter list and includes changes to matched choices. Only a short summary is sent to the model. The complete comparisons remain in analysis.json, sensitivity.json and focus.json. No new fixed selectivity, industrial target or scoring threshold is introduced.
