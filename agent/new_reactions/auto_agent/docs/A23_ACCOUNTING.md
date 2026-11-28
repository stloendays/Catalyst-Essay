# Amendment A23: harness equipment list, independent accounting, systematic error handling

User request, 2026-11-28, after the A22 ammonia-decomposition blind round (nh3dec_a22_r1b, r2, r3):

> 先修 harness，加入自动生成设备清单，从 Agent 构建的流程、Unit Operations、物料流和能量需求中自动识别设备，
> 不能再依赖 Agent 手动填写设备清单。独立工程核算。系统性错误处理：修复跨运行污染、核算字段错误、设备遗漏、
> 数值断崖和异常处理问题。重新冻结 A23 再跑。

A23 is on for builds stamped amendment >= "A23"; A16–A22 stay on. The changes are generic: no reaction, catalyst or
plant names.

## Defects found in the A22 round (harness side)

| Class | What happened | Where |
|---|---|---|
| Equipment omission | An electric heater of about 34 MW (30 GJ/t H2) was typed "other" and priced at zero; capital was 272 and 357 USD/(t/y) | nh3dec_a22_r2, r3; capex_fixed.size_unit priced by type label |
| Accounting fields | Each build wrote its own balances: capex_usd hard-coded 0 (r2); electricity on a final basis in r2 and a primary basis in r3 (30 vs 70 GJ/t for the same duty); the evaluation read these fields and showed 0, 0, 2.07 for capital | evaluate_builds read `balances.*` without the harness capital program |
| Cross-run contamination | r1b's model.py replaced `unitops.pump` at import; the evaluator loaded three builds in one process and r2 failed with `dict + float` | evaluate_builds.load_model isolated only `atomic`; pdh_a22_d2b also replaced `unitops.fired_heater` and `unitops.cooling_utility` |
| Numerical cliffs | Impact map flagged recovery 0.95, capture 0.995, conversion near equilibrium and reactor pressure as UNSTABLE | ±10 % steps left the valid range (recovery 1.045, separator outlet above its feed); the models were smooth inside the range |
| Exception handling | One failing build stopped the whole evaluation | evaluate_builds main loop |

## What A23 changes

1. **Equipment list by the harness** (`equipment_auto.py`). Equipment comes from each unit's physical fields, whatever
   its type or name: shaft power → compressor or pump (not the fan/pump power of a utility cooler); refrigeration →
   compressor; burned fuel → fired heater on the absorbed duty; electricity that drives no shaft and cools nothing →
   electric process heater (Turton has no electric-heater correlation; the fired-heater correlation on the absorbed
   duty is used); recovered heat and cooling duty (compressor intercoolers too) → heat exchangers; separation feed and
   outlets → vessels; the physics reactor → reactor vessel. A unit whose fields give nothing keeps the A22 sizing by
   type.
2. **Closures from the balances**: the endothermic reactor duty needs heaters of at least 0.9 × the duty; a reactor above
   the fresh-feed pressure needs a pump (liquid feed, Antoine) or compressor. A missing item is priced and fails
   check_model (`equipment`).
3. **Unit-operation audit**: every top-level `compressor`, `pump`, `fired_heater`, `heat_recovery`, `cooling_utility`,
   `steam_generation` call the model makes while computing an output (recorded by `model_isolation`) must appear as a
   physics unit of the same size (2 %; a call split over two units matches). Unmatched calls above 5 % of the bare-module
   cost are priced and fail the gate; smaller ones are a warning.
4. **Independent accounting**: the harness writes `balances.capex_usd`, capacity and hours (task card),
   `electricity_GJ_per_t` (final), `purchased_fuel_GJ_per_t`, `internal_fuel_GJ_per_t`,
   `energy_GJ_per_t` = fuel + electricity / 0.38 (and each unit's `purchased_energy_GJ_per_t` on the same basis),
   `parts.capital` (Turton bare module, CEPCI 2023, grass roots 1.18 ΣC_BM + 0.50 ΣC_BM(base), CRF 8 %/20 y + 4 % fixed
   O&M, as A22), `parts.energy` = final electricity × electricity price + purchased fuel × fuel price, and the cost total.
   The agent's values are kept in `accounting.agent`; the workspace gets `accounting.json`.
5. **Isolation** (`model_isolation.py`): every load of a model runs on fresh private copies of the library; replaced
   library functions or tables are recorded and fail check_model (`library_patch`); everything the load added to
   `sys.modules` is removed. The build loader, the design search and the evaluators use it.
6. **Bounded impact steps**: a parameter moves ±10 % only inside its valid range; a refused step is shortened to 5, 2,
   1 % or the elasticity comes from the valid side, and the refusal is reported as the domain limit. UNSTABLE remains
   for a model that fails on both sides at 1 % or whose elasticity exceeds 100.
7. **Exception handling in evaluation**: a build that raises is recorded under `build_errors`; the others are evaluated.
   Each build is evaluated with the accounting of its own amendment (A23 accounting, A22 capital program).

## Replay on the A22 workspaces (no LLM)

| Build | Capital A22 → A23, USD/(t/y) | Primary energy A23, GJ/t | Notes |
|---|---|---|---|
| nh3dec_a22_r1b | 2,343 → 2,547 | 7.3 (+35.3 internal fuel) | `unitops.pump` patch found |
| nh3dec_a22_r2 | 272 → 2,381 | 79.8 | electric heater 34.6 MW priced |
| nh3dec_a22_r3 | 357 → 2,318 | 73.7 | electric heater 32 MW priced |
| ch4_a22_d1 | 546 → 582 | 15.1 | intercoolers priced |
| pdh_a22_d1 | 422 → 546 | 10.9 | |

Former UNSTABLE parameters, bounded steps: r1b per-pass conversion E −0.26 (limit: equilibrium approach at +10 %);
r2 product recovery E −1.05 (limit: recovery > 1), NH3 capture E −0.08; r3 reactor pressure E −0.001 (limit: separator
outlet above feed at −5 %), ammonia recovery E −0.13.

Tests: `tests_v3/validate_a23.py` 8/8; V3.6 acceptance 24/24 (A23 added).
