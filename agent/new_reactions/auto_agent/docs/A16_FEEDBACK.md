# A16：报错带位置、按检查类型的提示、前后对比、开发集常见问题（2026-11-23）

依据：用户 2026-11-23 的要求。上限和计时两项同时改。全部改动只改 AI 收到的反馈，不改任何门控阈值、价格、留出名单、目标或评分；只在 `build_version.json` 带 `"amendment": "A16"` 的新建模里启用，旧工作区回放行为不变。

| 改动 | 内容 | 位置 |
|---|---|---|
| 上限 | 单次建模费用上限 60 → 80 USD（gpt-5.5 标价折算）；85 % 时提示收尾 | `runner.py` `MAX_USD_PER_BUILD` |
| 计时 | 等额度恢复（以及等回到首选路由）的时间单独记为 `wait_minutes`，`wall_minutes` 和各阶段 `wall_s`、各工具耗时只算干活的时间；多个抽取线程同时等待只算一次 | `llm_route.wait_s / waited_s`、`runner.write_ledger`、`build_mode._close_stage` |
| 报错带位置 | 工具抛出的异常附上出错的文件、行号和调用链最后几帧（只列工作区和 harness 的文件）；缺文件时说明它由哪个工具写出、先调用它（如 `evidence_debt.json` 由 assess_assumptions 写出），写错名字时给出最接近的正确名字；缺键时说明哪个检查要它、应放在哪个字段、由谁产生；check_model 读模型失败、逐条记录出错、check_atomic 出错同样带位置 | `feedback.explain_exception / missing_hint`、`runner.py`、`build_mode.b_check_model`、`atomic_layer.check_atomic` |
| 按检查类型的提示 | 38 类检查各有一条固定说明：字段路径、合法取值、最小示例（如 TOF 单位只能写 `s^-1`、`1/s` 或 `site^-1 s^-1`）。化学计量失败列出偏差最大的物种和差值（反应式的元素不平衡、边界质量和元素不平衡、反应器进出口元素不平衡、关键原料低于化学计量下限）。数值和允许范围直接取自门控常量，提示与检查本身一致 | `feedback.CHECK_HINTS`、`physics_gate.py`、`interfaces.py`、`build_mode.py` |
| 和上次对比 | 同一工具的每次检查标出「已修好 / 新出现 / 仍未修好（连续第 N 次）」；同一条错误连续 3 次没修好，附上对应检查的源码片段或样例文件（每次最多一段）。只差名称的同类错误合并成一条并列出涉及的参数或单元；提示在新出现和第 3 次时给出 | `feedback.review`、`check_history.json` |
| 输出长度 | 工具输出上限 7000 字符；超出时依次精简提示、去掉参考工厂细节、每类最多 3 条，完整结果始终在 `model_check.json`。开发集 t7 只读副本回放：A15 输出 9006 字符（被截断），A16 三次检查 6179 / 3527 / 6780 字符 | `build_mode.slim_for_agent` |
| 常见问题清单 | 只读开发集（甲烷化 ch4_*、丙烷脱氢 pdh_*）23 次建模的 trace，按 20 类问题统计失败的工具调用，配上通用修法；AI 第一次进入建模阶段（reactor_flowsheet、parameters 或 model_code）时看一次；若在 model_code 这类会重置上下文的阶段给出，重置摘要里保留 | `dev_common_problems.py` → `dev_common_problems.json`、`docs/DEV_COMMON_PROBLEMS.md`；`build_mode.b_set_stage / stage_handoff` |

通用性：提示、字段说明和常见问题都按单元类型、单位、字段和工具来写；离线测试逐字检查其中不含任何反应、催化剂或工厂名称。常见问题脚本按运行名前缀只选开发集，盲测运行名一律拒绝。

离线验收：`tests_v3/run_v36_acceptance.py` 14 个脚本全部通过（新增 `validate_a15.py`、`validate_a16.py`），不调用 API/LLM。

背景如实记录：这次改动是在看到盲测第 1 次运行（V3.6-A15）的进度和费用之后提出的；改动内容只涉及反馈的形式和开发集记录，不使用盲测的输出内容。A16 冻结后，三反应盲测 9 次全部在 A16 上重新运行，A15 上的尝试作为历史保留。
