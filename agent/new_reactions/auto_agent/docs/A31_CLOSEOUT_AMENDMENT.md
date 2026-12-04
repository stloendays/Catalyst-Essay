# A31 pre-blind close-out amendment

The A30 PDH development run passed the model check, then used its twelve close-out turns and left the C3 splitter duty assumption open. Its sensitivity range was 2 to 8 GJ/t, with a 9.92% reference cost swing. The prior rule already allowed this item to be retained as bounded uncertainty. The run is recorded as close-out incomplete. Zero A30 formal slots started.

At close-out, A31 writes the current evidence log and report for optional-source uncertainties with evaluated finite endpoints. It uses the existing boundary-item rule or the existing cost swing below 10% rule. It publishes the low and high results for both cost and energy. Higher-impact non-boundary evidence and other unresolved review items remain open. Existing resolution and workflow tools stay available in the final report-writing turns.

Restart both prospective development runs on A31. Reuse A30's starting bibliography and route-policy snapshots, with fresh workspaces and screening and engineering stores. The A30 research protocol, thresholds, schedule and scoring rules define the nine new blind slots.

## Design optimization handoff before blind start

The first A31 CH4 development run passed its model and atomic checks and wrote the 201-point atomic analysis. It stopped at close-out with no call to `optimize_design`. An isolated replay on a copy of its generated model found a feasible solution in 36 evaluations. The original run remains close-out incomplete.

The launcher now asks the agent to call the existing optimizer after its first passing check and complete the design handoff before writing the report. It uses that instruction for new development builds and records the exact blind tasks and launcher revision at freeze. The retry reruns CH4 from the starting bibliography in a fresh workspace. The eligible PDH development run already completed design optimization and is reused at the same runtime revision, subject to the existing freeze checks. No formal slot had started when the handoff changed.
