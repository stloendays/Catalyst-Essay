# A22: run-to-run consistency (2026-11-27)

User decision 2026-11-27 after the A21 blind round of ammonia decomposition (nh3dec_a21_r1b 3521.4 USD/t H2,
nh3dec_a21_r2 3139.4 USD/t H2, different cheapest catalysts). Diagnosis: `work/a22_upgrade/claude_findings_2026-11-27.md`.

| cause | run | effect on the reference cost |
|---|---|---|
| PSA product recompressed from the tail pressure (1.3 → 10 → 20 bar) | r2 | +122 USD/t |
| H2 recovery 0.75 with tail gas as the only heat vs 0.90 with purchased natural gas (not fixed by the task, not optimised) | both | ≈ 510 USD/t |
| same recovery and PSA pressure | both | 9 USD/t (0.3 %) remains |
| lab → plant transfer silently skipped (`.get('rate_plant', …, rec['r'])` on a module that returns another key) | r1b | ranking only |
| fixed Ea = 100 kJ/mol from 300–500 K below the plant and near-equilibrium records taken as rates | r2 | ranking only |

Both runs agree that the catalyst is < 0.1 % of the plant cost; the "cheapest catalyst" lies inside the noise.

## Changes (generic; on for builds stamped `A22`)

Program checks in `check_model` (fail the gate), `a22.py`:

| check | rule |
|---|---|
| `module_outputs` | `.get(key, fallback)` on the output of an agent module (workspace `modules/` or own `.py`) is refused: a wrong key must raise |
| `activity_transfer` | records > 25 K from the plant temperature: moving the record's `T_K` by 20 K must move its plant cost |
| `transfer_spread` | one catalyst (one paper), one plant activity: geometric mean per lab temperature, max/min ≤ 10×; cycle time removed from the probe |
| near equilibrium | `X ≥ 0.9 X_eq` (record's own T, P, feed) is a lower bound: costed, not ranked, not in the spread check |
| `separator_pressure` | a pressure-driven separator (feed > 1.5 bar) keeps one outlet at ≥ 0.8 × feed pressure |
| `task_card` | `task_cards/<reaction>.json`: product purity (and pressure where given), capacity, hours, purchased fuel allowed or not; also bounds `optimize_design` |
| `design_variables` | a design key (`design.*`, recovery, purge/split fraction, reflux, recycle ratio, per-pass, reactor T/P) with type `assumption` fails unless fixed by the task card |
| stoichiometry | minimum key feed per t product uses the stoichiometric coefficients (was the molar-mass ratio: 8.45 instead of 5.63 t NH3/t H2) |

Helpers (read-only copy `kinetics_fit.py` in the workspace): `rate_constant(r, X, x_eq)` for integral records,
`apparent_Ea(rec, default, x_eq=f)` fitted on the paper's own temperature series, `nearest_record(rec, T_plant)`.

Ranking and finish: `run_analysis` writes `a22_ranking` (leading group within 1 % of the cheapest plant cost, catalyst
share of the cost, near-equilibrium records apart); the report shows it. `finish` requires the reference within 1 % of
the `optimize_design` optimum.

Review (user 2026-11-27, Notion page 44): C3 judges whether the extrapolation is stated (record range, plant condition,
basis, bounds) and bounded in the conclusions; missing direct validation is not a failure. The reviewer fails an item
only for a defect that can change feasibility, the reference cost by > ~1 %, the leading group or a main conclusion.
A review fix changes the ranking only when the leading groups before and after do not overlap. Minor and record issues
can be answered `deferred` with a reason.

Post-run: `replicate_compare.py OUT RUN RUN [RUN]`: reference parts, energy by boundary role, design choices,
cross-evaluation of every model on every run's records, leading-group Jaccard and Spearman on common catalysts.

## Verification

- `tests_v3/validate_a22.py` 10/10 (includes the replay of nh3dec_a21_r1b and nh3dec_a21_r2: both defects caught);
  `run_v36_acceptance.py` 23/23 (A19 15/15, A20 8/8, A21 11/11 unchanged).
- Satisfiability on the r1b/r2 records: integral rate constant + the paper's own apparent Ea leaves 1 catalyst group
  at 10.4× (from 6–8 groups up to 15,000×); `nearest_record` anchoring removes the rest.
- Replay of the A21 development runs: ch4_a21_d2 fails `transfer_spread` (4 groups) and passes the rest; pdh_a21_d2
  fails only on the new task card capacity.

Replicate comparison of r1b and r2 (A21 models, their own records): leading groups 68 of 86 and 34 of 69 catalysts,
Jaccard 0.36, Spearman 0.54 over 50 common catalysts; cross-evaluation shows the model, not the records, moves the
cost (r1b model 3546 / 3613, r2 model 3199 / 3256 USD/t median on r1b / r2 records).
