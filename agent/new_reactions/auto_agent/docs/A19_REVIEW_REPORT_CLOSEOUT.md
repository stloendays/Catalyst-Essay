# A19：审查回答后才算收敛、报告模板、收尾阶段、按化学计量声明选择性

依据：用户 2026-11-26 的决定（停掉 A18 盲测、改成 A19；报告先给框架；选择性规则加入并写明来源）。只在 `build_version.json` 标 `"amendment": "A19"` 的新建模里启用（`a19_on(h)` = amendment ≥ "A19"），A18 及以前的工作区照原样回放。第 1 条（run_python）和第 2 条（路径检查）是环境故障修复，对所有版本生效。不改门控阈值、价格、留出名单、目标或评分；单次上限仍是 80 USD，反馈阶段上限仍是 15 USD。

## 发现的问题

| 问题 | 证据 |
|---|---|
| AI 写的 Python 脚本全部没执行 | 系统用 `bash <cfpy 脚本>` 调 Python；在后台或计划任务里启动时，`bash` 解析到 WindowsApps 里的 WSL 入口（本机没装 Linux 发行版），每次都退出。失败次数：ch4_a18_d1b 3 次，pdh_a18_d1 6 次（全部），nh3dec_a17_r2 7 次（全部），nh3dec_a18_r1 6 次（全部） |
| 脚本里写网址被当成盘符拒掉 | 路径检查的正则 `[A-Za-z]:[\\/]` 会匹配 `https://` 里的 `s:/` |
| A18 的停止条件把审查问题没回答也算成收敛 | 回答审查不改模型，这几轮被算成「没有实质改动」。ch4_a18_d1b 停的时候有 6 个主要审查问题没回答，报告是系统拼的工具输出 |
| 选择性缺失的数据没办法补 | `check_records` 每次都从 extracted/ 重新生成 records.csv，AI 改 records.csv 会被覆盖；产物只有一组的反应没有正式的方法声明 S = 1。这一条是在盲测 nh3dec_a18_r1 里看到的（12 篇里 11 篇因此不可用），用户 11-26 决定按通用规则加入 |

## 改动

1. **run_python 直接调用解释器。** `runner.t_run_python` 用 `sys.executable`（runner 自己的虚拟环境）运行脚本，并设 `PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`，不再依赖 PATH 上的 `bash`。
2. **路径检查。** 盘符前不能紧跟字母：`(?<![A-Za-z])[A-Za-z]:[\\/]`。`C:/`、`..`、`os.chdir` 仍然拒绝。
3. **收敛要先回答审查。** A18 停止条件 (a)（连续 3 次反馈迭代没有实质改动）只在没有未回答的主要审查问题时计数生效；(b)、(c) 不变。
4. **收尾阶段。** 到停止条件时，系统先跑 run_analysis、run_sensitivity（和 run_three_optima）并生成 report.md。如果还有未回答的主要审查问题或空的报告字段，就把上下文换成运行状态和待办项，给 AI 最多 3 USD、12 轮：真错误就修模型并回答「fixed」，不是错误就回答「rejected」并给理由；然后填报告字段、调用 finish。到限额就按当时状态结束；结束时如果输入变过，系统会重跑分析工具。
5. **报告模板。** report.md 由系统按固定章节从工作区文件生成：各篇文献的数据和可用条数、参数表、参考工厂成本和构成、排名对比（含分母）、归因、敏感性、保留的不确定性、检查警告、审查问题和回答。AI 只用 `fill_report` 填 4 个文字字段：answer、papers_excluded、model_choices、interpretation，各有字数上限。A19 下 `write_file` 写 report.md 会被拒绝；空字段是 finish 检查错误。数字全部由系统从文件填，AI 不用重写表格，所以更统一也更省 token。
6. **`declare_selectivity`。** AI 说明理由（至少 40 个字符）后，没有印出选择性或收率的记录取 S = 1，records.csv 里 `S_src` 标为 `stoichiometry`；有印出值的保留原值。声明保存在 selectivity_basis.json，报告里列出。

## 验证

- `tests_v3/validate_a19.py`：7/7 PASS（run_python 在只有 WSL bash 的 PATH 下也能运行；路径检查；停止条件 A19/A18 对照；选择性声明；报告模板和字段；收尾的开始、限额和结束；接线和通用性）。
- V3.6 验收（`tests_v3/run_v36_acceptance.py`，已加入 validate_a19）：17/17 PASS。`validate_a18.py` 的版本断言改为 `>= "A18"`。
- 开发集运行：ch4_a19_d1、pdh_a19_d1，与 A18 开发运行（ch4_a18_d1b、pdh_a18_d1）对比，结果写在下面。

## 开发集对比

（运行结束后填写）
