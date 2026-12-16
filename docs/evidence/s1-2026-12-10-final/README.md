# S1最终验收证据

真实运行与测试：2026-12-10；归档与交接完成：2026-12-12，Asia/Shanghai。最终用户验收pending，技术状态eligible_for_final_acceptance。结论见[最终报告](../../S1_FINAL_ACCEPTANCE_REPORT.md)，交接见[S2说明](../../S2_HANDOFF.md)。

## 主要入口

| 证据 | 内容 |
| --- | --- |
| [final-results.json](final-results.json) | 60题、指标、40项必复核、费用、清理与评测器核对结果 |
| [final60/report.md](final60/report.md) / [report.json](final60/report.json) | 同配置最终60题；原Judge59条有效＋h16显式裁决，语义完整60条 |
| [final60/](final60/) | 全部回答、原Judge、追加尝试和60题复核记录，含原h16失败；原始运行清单仅在本地保留 |
| 用户授权材料 / [quality-targets.json](quality-targets.json) | 原始授权记录含对话原文，保留在本地忽略文件；公开仓库仅保留授权结果和冻结的九项目标 |
| [experiment-freeze.json](experiment-freeze.json) / [candidate-selection.json](candidate-selection.json) | 配置、采集Git指纹、基线哈希及holdout前选择依据 |
| [baseline-candidate-final-evaluator-compare.json](baseline-candidate-final-evaluator-compare.json) | 严格检索参数比较；确定性通过，无语义指标下降；语义复核结论另见选择及逐题记录 |
| [baseline-with-final-evaluator/](baseline-with-final-evaluator/) | 原真实基线用最终评测器离线生成，公开清单已脱敏；原基线报告保持原哈希 |
| [final60/manifest.public.json](final60/manifest.public.json)、[tune清单](real-candidate-tune-2026-12-10/manifest.public.json)、[holdout清单](real-candidate-holdout-2026-12-10/manifest.public.json) | 脱敏运行元数据；原始授权摘录仍保留在本地 |
| [tune-decisions.json](tune-decisions.json) / [holdout-decisions.json](holdout-decisions.json) | 实际逐题受托AI判读，不是独立人工；h16含完整裁决及分歧理由 |
| [h16-schema-diagnosis.json](h16-schema-diagnosis.json) | 非逐字复制的schema错误定位，严格解析器未放宽 |
| [final-evaluator-source/](final-evaluator-source/) | 最终CLI与评测模块源码快照 |
| [delivery-manifest.json](delivery-manifest.json) / [verify-delivery.py](verify-delivery.py) | 交付文件/源码哈希及可重复离线核查；无需付费或数据库 |

## 费用、执行与清理

供应商账户余额响应属于本地私有证据，不随提交发布。按保守token核算新增费用0.403420元，历史累计0.716510元；不将余额变化当作逐请求发票。

- [额度修订前](budget-before-revision.public.json)、[修订后](budget-after-revision.public.json)、[最终账本](budget-final.public.json)：98笔原记录保留，最终275笔，274结算、1笔零价Embedding未知预留0元。
- [tune用量对账](tune-usage/usage-reconciliation-result.json)、[holdout用量对账](holdout-usage/usage-reconciliation-result.json)：原请求哈希与真实token逐笔匹配；可公开预算快照见各目录的 `budget-*.public.json`。
- tune 与 holdout 的原始控制台日志因记录哈希无法核对而留在本地；对应结果文件保留，初次退出2表示待复核/待Judge，最终离线验收通过，未改写初次退出码。
- `holdout-judge-retry1`为参数错误、零出站；`retry2`/`retry3`为h16两次付费追加Judge，原始响应和账本均保留，没有重跑回答。
- [tune清理](real-candidate-tune-2026-12-10/cleanup-01.json)、[holdout清理](real-candidate-holdout-2026-12-10/cleanup-01.json)：随机前缀归属数据清理后全零；未停止业务容器或删除历史运行。

## 测试与评测器修正

最终有效全量结果：[日志](evaluator-correction/full-tests-final.txt)、[命令/退出码](evaluator-correction/full-tests-final-result.json)、[覆盖率](evaluator-correction/coverage-final.json)：**523 passed / 1 skipped，83.64%≥65%**。唯一跳过是既有真实Agent opt-in评测。[Ruff](evaluator-correction/ruff.txt)、[mypy](evaluator-correction/mypy.txt)105源文件、[配置](evaluator-correction/config.txt)133项通过。[validate](validate.txt)60题/18资料、[replay](replay.txt)10条通过。没有远端CI成功结论。

报告v2.2区分原Judge与显式语义裁决；有原始响应的schema/parse错误才可由严格完整裁决补全。缺少裁决、过期哈希、伪造答案片段、无依据、超时或未运行仍不完整。基线和候选派生报告使用同一评测器，原采集manifest及质量目标保持不变。

`evaluator-correction/before-cli.py.txt`和`before-judge.py.txt`保存报告修正前源码；原始修正前清单因含授权原文留在本地；[旧选择报告重建](evaluator-correction/selected-report-reconstruction.json)核实原v2.1报告与holdout前选择哈希一致，重建的是派生报告，未改原始结果。最初预算修改全量522通过记录在根目录full-tests；报告修正后曾有1项既有TCP时序断言失败，详见[分析](evaluator-correction/network-assertion-analysis.json)、[失败日志](evaluator-correction/full-tests.txt)。采用有界等待实际Redis锁释放后最终全量通过，仍会阻断持久残留。单独网络组[复验](evaluator-correction/network-regression-recheck.txt)12通过。失败日志一枚临时测试JWT已[脱敏留痕](evaluator-correction/failed-log-redaction.json)。

原始运行位于忽略目录`backend/data/eval/runs/`，本目录提供完整最终60题和基线副本供离线复算。资料、题集和标注审核包位于原版本化目录，未重复建设。`verify-and-archive.py`是12月10日一次性归档脚本，拒绝覆盖；后续只读核查使用`verify-delivery.py`。
