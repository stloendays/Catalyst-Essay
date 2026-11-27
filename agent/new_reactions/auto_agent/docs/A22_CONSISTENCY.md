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

## Additions 2026-11-27 evening (user: harmonized recompute, catalyst-dependent ranking, recommended configuration, figures, named cost metrics)

**Run-to-run consistency metric.** `replicate_compare.py` aligns the settings by name (`a22.canonical_map`: reactor
temperature, reactor pressure, per-pass conversion, product recovery, capacity, product pressure), puts every model on
the median setting and recomputes. The method spread (reference-cost range at the common setting) is the core metric;
the report splits the difference automatically by setting (one setting moved at a time, plus interaction) and by cost
part at the common setting, and compares the catalyst rankings on the same pooled records (Spearman, top-5/top-10
overlap, leading-group Jaccard). nh3dec A21 r1b/r2/r3: own settings 382 USD/t (11.6 %) → common setting 161 USD/t
(5.2 %); the remaining method spread is capital 155 and energy 126 USD/t; r1b's recovery 0.75 → 0.90 alone moves its
reference by -517 USD/t. Report: `work/a22_upgrade/replicates_nh3dec_a21/replicates.md`.

**Ranking on the catalyst-dependent cost** = plant cost − plant cost with an ideal catalyst (reference catalyst at 1e4 ×
activity, S = 1, no decay) at the same design. Leading group within 10 % of the best catalyst-dependent cost. Review
rank change uses the same quantity.

**Recommended configuration** (generic, `a22.RECOMMENDED` in the prompt): task card → route and separation (≥ 2
alternatives) → reactor T inside the record window (coldest − 50 K, hottest + 100 K) and P → per-pass conversion within a
20 K approach to equilibrium → product recovery 0.80–0.995 (start 0.90), purge 1e-4–0.2, heat recovery 0.5–0.95 (start
0.80) → optimize_design → catalyst ranking. The four canonical names are required; design bounds outside the envelope
fail check_model unless a measured/published source sets them.

**Three named cost metrics** (`a22_metrics.py`, replaces the single "attribution" in A22 reports): variance attribution
(share of the variance of the record costs explained by one property group; interaction and the largest pair
interactions listed), one-factor perturbation (USD/t for one fixed step at the reference), counterfactual contribution
(Shapley split of a catalyst's cost difference to the reference; parts add up exactly). Activity is swapped together with
its measurement conditions (rate, X, feed, P, T). Swaps outside the model's range (> 100 × the reference cost) are left out
or reported as not decomposable.

**Report figures** drawn by run_analysis: `fig_cost_breakdown.png` (A: reference, cheapest, median and ideal-catalyst
plant by cost part, credits hatched left of zero, net totals; catalyst-dependent cost on a log scale) and
`fig_ranking.png` (B: laboratory rank by the highest rate vs industrial rank by the catalyst-dependent cost; where the
laboratory top 10 land). Replays: `work/a22_upgrade/metrics_replay/<run>/`.

validate_a22 13/13, acceptance 23/23.

**Figures in the paper's visual system** (user 2026-11-27: "参考咱们之前论文里面做的好看的图的代码（我改过的）").
`figstyle/style.py` and `figstyle/tweak.py` are unchanged copies of `wt-sup20/figures/composite/` (the NCE manuscript
figures with the author's FigureTweak edits): 183 mm pages, Arial, full 0.6 pt frames, ticks in, Fe-green / Ru-blue
palette with one red element per panel, no text backgrounds, bold legends, 0.6 pt marker outlines, rings around the
highlighted point; `Page.save` writes svg/pdf/png (600 dpi) and the FigureTweak keys, so a run's figures can be adjusted
in the editor. `a22_figures.py`: cost figure a stacked parts (credits hatched left of zero), b counterfactual waterfall in
the layout of Fig. 2e (fields outside the four groups shown as their own row so the parts add up), c variance attribution
as a lollipop like Fig. 2g; ranking figure a laboratory rate vs catalyst-dependent cost like ED Fig. 5 (industrial best
ringed red, laboratory best ringed blue, named in the key), b industrial rank of the laboratory top 10.
The ideal-catalyst plant is the lowest of the ideal versions of the reference and the 20 cheapest records, so it is a
floor; a catalyst already at the floor has a catalyst-dependent cost of 0 (methanation: the cheapest Ni catalyst has
S = 1 and its activity does not move the equilibrium-limited plant).

## Additions after the d2 development builds started (2026-11-27 night)

- **Capital program** `capex_fixed.py`: the harness sizes every unit from the model's physics fields and prices it with
  the Turton bare-module correlations of `unitops_equipment` (CEPCI 2023; grass roots 1.18 sum C_BM + 0.50 sum C_BM base;
  CRF 8 %/20 y + 4 % fixed O&M); columns as shell + sieve trays; units above a correlation range split into parallel
  units. Every harness model load wraps plant_cost/reference. Priceable units without sizing fields fail check_model
  (`capital_sizing`). nh3dec A21 r1b/r2/r3 capital 139/149/272 -> 410/397/407 USD/t.
- **Spend** `cost_model.py`: list price per model with cached input (gpt-5.6-sol 5/0.5/30, gpt-5.6-luna 0.2/0.02/1.2
  USD per M tokens; OpenAI standard tier, checked 2026-11-27); screening counted as luna; cached input recorded for every
  category. Past runs cost about half of the flat value (agent input 61-69 % cached). Cap 40 USD, feedback stop 7.5 USD.
- **Energy ledger**: purchased heat only in heating units; parts.energy = ledger at the price table (final
  electricity, purchased fuel); the fuel policy counts purchased heat in any unit.
- **Literature pool** `a22_select.py`: one candidate pool and one screening decision per paper across the builds of
  a reaction (held-out sources filtered). The replicate report states the paper/catalyst overlap and why the plant-level
  result is separated from it (cross-evaluation, ranking on pooled records).
- **Impact map** `a22_impact.py` (user's attention specification): after check_model passes, part shares, elasticities
  E = (C(1.1p) - C(0.9p)) / (0.2 C) (temperatures +-1 %), ranking movers, catalyst-dependent share; HIGH (|E| >= 0.1 or
  moves the ranking) needs a source or type=design; LOW may take a typical value; one line after every turn and in
  run_state; the critic fails only HIGH items; literature tools close when the catalyst-dependent share < 1 % and the
  leading group is set. Debts below 1 % are kept by the harness; answers carry over while the swing holds.
- Canonical design settings with a range must act on the plant.

validate_a22 19/19, acceptance 23/23. These were checked by replay on finished workspaces, not by a full development
build.
