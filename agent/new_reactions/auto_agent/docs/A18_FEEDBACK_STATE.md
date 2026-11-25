# A18：状态文件和反馈终止条件（2026-11-24）

依据：用户 2026-11-24 的任务（减少反馈阶段的 token）。只在 `build_version.json` 标 `"amendment": "A18"` 的新建模里启用（`a18_on(h)` = amendment ≥ "A18"）；A17 及以前的工作区照原样回放。A16、A17 的全部内容保留。不改门控阈值、价格、留出名单、目标或评分；单次上限仍是 80 USD。

依据只用到 token 用量，没有用到盲测的模型内容：开发运行 `ch4_v36_t14` 的反馈阶段输入约 0.3M token；A17 盲测运行 `nh3dec_a17_r2` 的阶段账本（只看用量）中，反馈阶段输入 3.3M token、17.2 USD，模型检查阶段 4.2M token、21.6 USD，原因是进入反馈后对话历史一直累积，每轮重发三百多万 token。

## 改动

| 改动 | 内容 | 位置 |
|---|---|---|
| 状态文件 | 工作区 `run_state.json`，字段 run_id、stage、model_check、model_version、key_parameters、key_results、completed_tasks、unresolved_issues、last_iteration_changes、next_action；全部由工作区文件确定性生成，不调模型。每次 check_model、replace_function、check_atomic、换阶段、评估类工具之后，以及 model.py 有任何改动（write_file、run_python）之后自动更新 | `a18_state.update`、`a18_state.after_tool`（runner 每次工具调用后调用） |
| 反馈阶段清空上下文 | 进入 feedback 阶段时，以及之后每次换阶段，对话历史清空，只给 run_state.json、model.py 摘要（每个顶层定义的签名、行号和说明首行）和当前检查结果；用现有的 `stage_handoff` 实现 | `build_mode.b_set_stage`、`build_mode.stage_handoff` → `a18_state.handoff` |
| 反馈终止条件 | 前提：model_check 在当前输入上已通过（要求原子模型的运行还要 check_atomic 通过）。满足任一条件就结束运行：(a) 连续 3 次反馈迭代（check_model、assess_assumptions、request_critique、check_atomic）模型没有实质改动（model.py / atomic.py 去掉说明、注释和排版后的语法树，以及参考装置成本都不变）；(b) 完成检查只剩 report.md 的措辞类条目；(c) 反馈阶段累计花费超过 15 USD | `a18_state.stop_reason`（runner 每轮结束时检查） |
| 确定性收尾 | 结束后由程序直接运行不需要调模型的工具：run_analysis、run_sensitivity（原子模型运行还有 run_three_optima）；report.md 按完成检查的要求补上保留的不确定项和检查警告（取自工具输出）；如果 AI 还没写 report.md，则写一份只列工具输出的报告并注明 | `a18_state.close` |
| 结束原因 | ledger.json 增加 `stop_reason`（反馈终止的具体条件，或 agent called finish / budget limit / turn limit / held-out source reached）和 `feedback_usd`；反馈终止的运行状态记为 finished | `runner.write_ledger` |

规则通用：提示词、状态文件和交接文本里没有任何反应、催化剂或装置的名字（`validate_a18.py` 逐字检查）。

## 检验

离线验收 `tests_v3/run_v36_acceptance.py` 16 个脚本全部通过（新增 `validate_a18.py` 7 项：状态文件字段、更新时机、上下文清空、三种终止条件及其前提、确定性收尾、账本字段、通用性）。

开发集验证：甲烷化（ch4，带原子模型）和 PDH（pdh）各跑一次 A18，和同一反应最近一次跑完的历史开发运行（ch4_v36_t14，A15；pdh_v2_d1，V2）比较总 USD、反馈阶段输入 token 和 model_check，结果见下节；为节省 token 没有另跑 A17 对照（用户 2026-11-25）。调用走 API-YES 的 GPT-个人额度，用完后用 GPT-PRO（两者都用完时等先恢复的那个；只改路由，不影响按 gpt-5.5 标价计的 USD）。

## 开发集对比

（运行结束后填写）
