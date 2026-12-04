# Catalyst selection across sensitivity endpoints

A28 uses the one-at-a-time plant costs to compare two records from the screened literature. Each candidate represents one experimental record, identified by its paper and record index. The first choice minimizes modeled cost at nominal inputs. The second minimizes the largest observed cost premium over the least-cost feasible record in each evaluated scenario. Ties use nominal cost and then the deterministic panel order.

The legacy sensitivity panel covers up to 80 normalized records. The decision check includes the full nominal ranking's least-cost record when the panel omitted it. This adds at most one candidate evaluation per scenario and preserves the legacy sensitivity panel and estimates. The saved output identifies the record, experimental location, worst observed premium in USD per tonne of product and the alternative setting the benchmark in that scenario. The nominal premium shows how much the more resilient record costs at nominal inputs.

A record must yield a positive finite cost and pass engineering checks across the evaluated scenarios to qualify for selection. A partial record can set the benchmark where its cost passes. Bounds with a failed reference evaluation, invalid reference cost or zero successfully evaluated records are counted and excluded. An endpoint identical to the nominal input is counted once. The output covers the stated panel and the one-at-a-time endpoints. Combined perturbations, between-endpoint behavior and the unsampled records require their own evaluations.

The nominal comparator's failed endpoints retain the parameter, bound, error class and message. For exceptions raised in the model or its modules, the diagnostic includes the workspace source line. A bounded summary of the first failure joins the existing independent review call when the sensitivity result is current. The sensitivity tool reply still has the legacy fields.

## Development verification

- Use the archived PDH and CO₂ methanation development models with their existing record extraction, plant models and source ranges. Compare the legacy estimates and tool response to the same-input replay. Independently reconstruct the costs of choosing one fixed record and the scenario minima, including failures.
- Exercise a case with a decision switch, a partially feasible benchmark, an infeasible nominal candidate, unavailable endpoints and a nominal winner missing from a thinned panel. Check decision output, report and checkpoint reuse through the normal sensitivity entry point.
- Count plant calls and added model calls. The target is zero extra LLM requests and zero changes to the sensitivity tool reply. The allowed additional local work is one record per evaluated sensitivity case when the full nominal winner is missing.
- Preserve the A27.6 blind evidence in its frozen workspace. Development replays rely on existing models and do not qualify as prospective builds for the launch gate.

## Literature intake

Dot's handoff is open to development runs through the local DOI-addressed PDF cache after checking its index, PDF contents and held-out identifiers. A DOI becomes a modeling input through the ordinary screening, OCR, extraction and source checks. The handoff supplies full texts, with no changes to the existing reaction screening pools or frozen records.
