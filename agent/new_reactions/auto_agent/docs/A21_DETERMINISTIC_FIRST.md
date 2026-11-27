# A21：程序优先、文献加权、知识缓存、紧凑输出、开放 DFT 数据库

依据：用户 2026-11-26（「对于文献的来源，可以加入权重……这个事情你自己先做好，不需要 agent 再自己看」「只有发生有意义的事件，才重新调用 LLM」「Deterministic First」「三层处理机制 L0/L1/L2」「Scientific Knowledge Cache」「Output Compression」「原子层接 DFT 数据库，检索请求从 gpt-5.6-sol 换成审查用的 gpt-5.6-luna，不用注册任何东西」）。叠加在 A20 上，只在 `build_version.json` 标 `"amendment": "A21"` 及以后的新建模里生效；A20 及以前照原样回放。不改门控阈值、价格、留出名单、目标或评分；单次上限 80 USD。

## 1 文献来源权重（程序计算，AI 不再自己判断）

`a21.paper_weights`：每篇候选论文一个 [0.2, 1] 的权重。

| 分项 | 权重 | 计算 |
|---|---|---|
| 期刊 | 0.45 | OpenAlex 期刊 2 年平均被引（`2yr_mean_citedness`），log 标度，20 及以上记满分；跨运行缓存在 `_paper_library/venue_stats.json` |
| 被引 | 0.35 | 年均被引，log 标度，50 次/年及以上记满分 |
| 年份 | 0.20 | 5 年内 1.0，10 年内 0.7，更早 0.4 |
| 经典 | 下限 0.85 | 被引 ≥ 300，或发表 ≥ 8 年且年均被引 ≥ 25 |

用途：筛选结果按权重排序（先下载、先抽取高权重论文）；check_records、审查方材料、report 里列出权重；run_analysis 增加 `paper_weights` 和 `weighted_catalysts`（同一催化剂在多篇论文中数值不一致时，取按论文权重的加权中位成本）；提示词要求数值冲突时用高权重论文或说明理由。

## 2 程序优先，三层处理

| 层 | 处理方式 | 任务 |
|---|---|---|
| L0 | 程序 | 单位（pint）、物料和元素守恒、格式、范围（A20 P1–P6）、价格表、物性库、模块接口、设计优化、DFT 数据库查询 |
| L1 | 轻模型 gpt-5.6-luna | 文献筛选、审查清单、把 DFT 检索请求转成化学式 |
| L2 | 主模型 gpt-5.6-sol | 机理判断、模型选择、冲突裁决、写代码 |

只在有意义的事件时再调用 LLM：

- check_model 在新输入上通过，且已进入分析或反馈阶段：同一次调用里接着跑 run_analysis、run_sensitivity、assess_assumptions（原子层再跑 check_atomic、run_three_optima），返回关键结果和下一步，不再为固定的后续步骤多花轮次；
- 输入指纹只看内容：JSON 键顺序和空白、CSV/py 行尾和尾随空格变化不算改动，检查结果保持有效；输入没变时 check_model 直接返回上次结果。

## 3 科学知识缓存

`D:\agent_runs\_knowledge_cache\cache.json`，跨运行共享。键 = hash(物种 CAS, 性质, T, P, 方法, 数据库版本)。

| 情况 | 处理 |
|---|---|
| 精确命中 | 直接返回，标 exact |
| 插值 | 只对随温度变化的性质（Cp、Psat），两侧各 25 K 内已有点时插值（Psat 用 ln P 对 1/T），标 interpolated |
| 外推 | 不静默命中：查数据库重新计算，标 computed |
| 版本变化 | 旧条目作废重算，标 stale |

经验公式估算按 (方法, 输入, correlations.py 版本) 精确缓存；DFT 查询按 (数据源, 化学式, 性质) 缓存。

## 4 工具输出压缩

run_analysis、run_sensitivity、assess_assumptions、check_atomic、run_three_optima、ocr_papers、run_python 的长输出默认返回紧凑结果（状态、关键数字、需要处理的条目、全文位置），全文存 `tool_outputs/`；出错或检查不通过时原样返回全文。敏感性只列最大的 8 项和会改变最便宜催化剂的参数；假设评估列出全部债务条目。下载、抽取、记录检查的逐条列表不压缩（AI 要逐条处理）。

## 5 原子层开放 DFT 数据库（不需注册）

`dft_db.query_dft`：体相生成能（eV/atom）和凸包以上能量，先查 Alexandria（PBE，OPTIMADE），再查 JARVIS-DFT（OptB88vdW，OPTIMADE），每个化学式取最稳定条目。AI 直接给化学式时不经过模型；用文字描述时由 gpt-5.6-luna 转成化学式（实测一次 162/151 token）。结果记入 estimates.json，sources.csv 引用行（type published，source 为条目网址加 `#database:dft/<数据源>/formation_energy_per_atom`）由来源检查核对数值。

Catalysis-Hub（吸附能、反应能）的接口已迁到 `api-catalysis-hub.slac.stanford.edu`，现在要 API key（需注册），所以不接；设置环境变量 `CATHUB_API_KEY` 后可再接入。OQMD 接口 11-26 返回 502。

## 6 开发运行发现的问题和修复（2026-11-27）

ch4_a21_d1、pdh_a21_d1 分别在第 45、36 轮因"留出数据泄露"作废：智能体凭记忆在 web_search 的查询里写出了留出来源的名字，搜索并没有执行。此前 ch4 已有 5 次同样作废（v34_t4、t8，v36_t10、t13、t15）。

| 问题 | 修复 |
|---|---|
| 智能体在工具参数或文字里写出留出来源名，整轮作废 | A21 起：该调用拒绝、不执行，返回"此来源对本次建模不可用，不能搜索、打开、下载、引用，也不能凭记忆使用它的数值"，运行继续；事件记入 ledger.json 的 `holdout_named`。搜索结果碰到留出来源仍整条隐去（A15 不变）；A20 及以前照旧作废 |
| lookup_price 把查询转小写后找不到 `metal_Co` 这类键，再用模糊匹配返回别的条目（metal_Co→metal_Sc，alumina→ammonia，metal_Ga→metal_Ta；A20 pdh 29 次查价错 16 次） | 键不区分大小写；元素名和符号（cobalt、Co）对应 metal_<符号>；近似拼写只提示，不返回数值。核对 A19/A20 四次运行：模型里的金属价格都直接读价格表，0 处不一致，结果不受影响，只多花了轮次 |
| list_modules、describe_module 只在建模阶段可用，但 plan_workflow 每个阶段都可调用、报错时又让智能体去查 list_modules（A20/A21 四次运行共被拒 12 次） | 只读的模块目录和 plan_workflow 一样，每个阶段都能查 |

测试：tests_v3/validate_price_lookup.py 15/15，tests_v3/validate_holdout_named.py（A21 拒绝并继续、A20 照旧作废）通过，V3.6 验收 21/21。

## 7 检修和升级（2026-11-27，第二轮）

逐项检查 A21 代码，修掉以下错误：

| 问题 | 影响 | 修复 |
|---|---|---|
| 期刊取的是开放获取副本所在的位置（OpenAlex `best_oa_location`） | 已缓存的 61 个"期刊"中有 17 个其实是论文仓储（HAL、OSTI、大学机构库、ChemRxiv 等），期刊分接近 0。JACS、ACS Catalysis 的论文只得 0.43–0.51 | 搜索结果的期刊改用发表位置（`primary_location`）。权重按 DOI 批量查 OpenAlex，取发表期刊的 2 年平均被引，按期刊 ID 查，不再按名字搜。只有仓储或预印本副本的论文，期刊分取 0.25，低于未知期刊的 0.5。查询失败的论文标 pending，下次重查。两次 A21 运行的 135 篇论文都解析到期刊，每次约 4 s；JACS、ACS Catalysis 论文权重升到 0.82–0.92 |
| 加权中位数按记录计票 | 同一论文在不同条件下的多条记录，各自按该论文的权重计票，记录多的论文会压过其他论文 | 每篇论文只取它的最优（最低成本）记录，计一票，权重为该论文的权重 |
| estimate_constant 缓存命中时没写进本次运行的 estimates.json | 智能体照返回的 sources_row 引用时，来源检查会拒绝 | 命中时按同一 id 写入本次 estimates.json |
| lookup_property 缓存命中时只返回裸数字 | 没有 id 和 sources_row，也没写日志，没法引用 | 命中时返回的格式和直接查询一样，并写日志。另外，物性库在本机，查询几乎不耗时，所以库里能查到的值一律直接查；插值只在库查不到时使用，并在记录里标明；超出已存温度范围不外推 |
| check_model 在输入未变时直接返回上次结果，但没看 estimates.json、记录卡片和抽取文件 | 智能体补完估算后再调 check_model，拿到的仍是上次的来源检查失败 | 改用单独的键：模型指纹 + estimates.json + 记录卡片 + extracted/*.json。全局指纹不变，所以查物性不会让其他检查过期 |
| 链式调用中某一步失败（输出含 error 或 passed=false），仍记为 ok | 后续步骤基于失败结果继续跑 | 失败即停，失败输出原样返回，next_action 指明是哪一步 |
| check_model 有 900 s 超时，链式调用把 3–5 个步骤放进同一次调用 | 总时长可能超限，并被误报成"模型太慢" | check_model 本身和每个链式步骤各有 900 s 期限，外层期限 6 × 900 s 只作兜底。哪一步超时就报哪一步 |
| 紧凑输出只看顶层的失败标志 | 嵌套在内层的闸门失败会被压缩掉 | 没有专门摘要的输出，向下逐层检查失败标志。敏感性的 infeasible_bounds 属于结果，不算失败。几行很长的文本按行截短，不再首尾重复 |

升级（减少 LLM 轮次，只对 A21 生效）：

- 文献四个阶段（search、screening、download_ocr、extraction）由程序按调用的工具自动记阶段。两次 A21 运行里，set_stage 单独占了 13/45 和 8/36 轮，几乎都在这四个阶段之间切换。离开文献阶段，或从后期阶段回到文献阶段，仍要显式调用 set_stage，因为这类切换会重置上下文、改变可用工具。
- extract_papers 会先完成 OCR（等后台那一轮结束，再补解析缺的文件），不用再单独调 ocr_papers。

用真实输出回放：A20 两次运行的敏感性输出 19–25 KB 压到 1.1–1.3 KB，假设评估 10–14 KB 压到 0.4–0.7 KB，三尺度最优 26 KB 压到 1.7 KB；失败信息保留全文。

测试：validate_a21 8/8，V3.6 验收 21/21。

## 8 独立代码审查后的修复（2026-11-27）

审查只读代码，报告了 13 条问题。逐条核对后全部修复：

| 问题 | 修复 |
|---|---|
| correct_record 或 declare_selectivity 改了记录后，check_model 仍返回旧结果（corrections.json、selectivity_basis.json 和模型自己读的辅助文件都不在判定键里） | 判定键改为纳入工作区根目录下除程序输出以外的全部 .py/.json/.csv，以及链式调用此刻是否该跑 |
| 某个 PDF 解析不了，每次 extract_papers 都会重跑 OCR；OCR 一出错，整次抽取都失败 | OCR 出错时照样抽取已解析的论文；解析失败的 PDF 记下来，不再自动重试 |
| 进入反馈阶段后，自动切换文献阶段会每次都重置上下文 | 进入反馈阶段后不再自动切换 |
| 同一轮内同一个工具调用两次，存下的全文互相覆盖 | 文件名加序号 |
| OpenAlex 一批查询失败后，后面各批都不查了；DOI 里含 `,` 或 `|` 会把整批查询弄坏；同一个 DOI 返回两条时可能误判为"没有期刊" | 每批单独容错；含特殊字符的 DOI 逐条查询；同一 DOI 有多条记录时，优先采用期刊那条 |
| 两次运行共用缓存，Windows 上文件被对方占用时会报错，可能让付费的筛选结果白丢 | 加跨进程锁文件（超过 60 s 视为失效，可接管）；写入失败时重试 5 s，仍失败就跳过这次写入，不报错 |
| 链式调用超时后，下一次 check_model 会被判为"输入未变"，链再也不会跑；超时提示的时限也不对 | 判定键在整次调用完成后才记录；超时提示写实际时限 |
| `lookup_price("CO")` 返回钴的价格 | 元素符号必须大小写一致才算（Co 是钴，CO 不是）；元素名在价格表里没有对应金属时，不再按子串去猜 |
| 智能体能改写 paper_weights.json 和 estimates.json | 两个文件都加入受保护清单，只能由固定工具写入 |
| check_model 输出太长时，链式调用的结果被截断，JSON 也坏掉 | 链式结果放在最前面，其余部分按剩余篇幅压缩 |
| query_dft 只比较了第一页的条目；没有凸包能量的条目被当成 0；超过 12 个化学式时静默丢掉多余的 | 翻页比较全部条目；没有凸包能量的排在最后；回复里列出没查的化学式 |
| 期刊名来源、list_modules 放开两处改动也影响了 A20 及更早的构建 | 都改为只对 A21 生效 |
| A21 的开关判断不统一：有的地方只比较版本号字符串 | 统一用 a21.a21_on：要求 V3.6 以上的混合构建，且 amendment ≥ A21 |

测试：validate_a21 9/9，validate_price_lookup 21/21，V3.6 验收 21/21。

## 验证

validate_a21 7/7；V3.6 验收 19/19。开发运行：ch4、pdh 各一次 A21，和 A20 开发运行（ch4_a20_d1、pdh_a20_d1）比较总花费、反馈阶段 token、轮数、model_check 和审查问题。
