# A27.6 development and three-reaction blind test

The primary engineering question is whether the same atomic, laboratory and plant optimum calculations finish within the existing per-tool deadline. The original 201-point descriptor grid, nonlinear convergence checks, steady-state seeds, solver fallback horizons, physical calculations and scientific acceptance rules define the comparison.

The development gate also binds high-impact source checks to the current model inputs. The logged property lookup evaluates pure-component saturation enthalpy at the requested temperature and records its applicability. The PDH development replay motivated both checks before the first blind slot.

- Preserve A27.5 as an earlier cohort. Its three ammonia-decomposition slots ended, including the second slot's adjudicated close-out failure.
- Use the A27.5 failure as an offline performance diagnostic. Use the same physical inputs and keep the recorded run and outcome intact.
- Before freezing, run fresh PDH and CO₂ methanation development builds with the A27.6 harness. Both must finish with a passed model check on the intended harness digest. The methanation build must also complete its atomic checks and three-optima artifact.
- The nine blind builds use one implementation, the reaction cards and acceptance thresholds from the A27.5 registration, 300 turns and $40 list-equivalent per build. Run ammonia decomposition, ammonia synthesis and methanol synthesis in order, three fresh builds per reaction, one build at a time.
- Use a fresh literature screening pool and a fresh engineering candidate store for each phase. Trials of a reaction share screening records within the blind cohort as in A27.5. They have fresh model contexts and disjoint run workspaces. Cached source PDFs and exact-input extraction artifacts are allowed through the existing holdout guard.
- Use the established personal API routes and retain the same interruption and failure rules. A verified external interruption may be repeated under a new suffix. Keep the interrupted attempt alongside the formal slot. An agent failure or a held-out exposure consumes its slot.
- Audit eligibility for each attempt before scoring. Report all nine slots, including failures, together with the scientific target counts, runtime, spend, engineering checks and report completeness. Evaluate agreement under feasible common settings on the eligible finished models and retain the number of scheduled trials.

This is a forward run of the fixed implementation against the existing held-out references. The A27.5 outcome is historical diagnostic evidence. The build agent receives neither historical results nor scorer artifacts.
