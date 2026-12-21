# S1 真实 tune 基线证据（2026-12-10）

当前结论：真实tune30采集/Judge/受托复核完成，质量门槛待用户汇总确认，候选及holdout未执行，S1未最终验收。见[基线总结及下一步审核](../../S1_BASELINE_REVIEW_AND_NEXT_GATE.md)。

初始pilot、校准、tune日志及失败恢复保留本目录；原始回答/Judge/追加重试/原始manifest位于忽略目录`backend/data/eval/runs/real-baseline-2026-12-10/`。成功样本未重复回答，Judge原失败未覆盖。

| 证据 | 说明 |
| --- | --- |
| 用户授权材料 | 原始授权记录保留在本地忽略文件中；经确认的额度与约束摘要保留在本说明 |
| `closure-work/before.json`、`before-*.txt`、`before-report.json` | 本轮修正前源码/报告快照；旧报告的规则全通过后来证实不可信，保留为历史 |
| `closure-work/baseline-freeze.json` | 配置、题集、资料、报告和125个原始/追加证据文件的SHA256；不修改原manifest |
| `closure-work/baseline-report.json/md`、`baseline-review-queue.json` | 收口后的基线派生报告；规则27/30，软件30/30，Judge30/30，必复核23/23；30题都有受托AI记录 |
| `closure-work/delegated-answer-audit.json` | 逐题答案、实际证据核对与受托AI审核身份；t03/t18等旧说明追加更正 |
| `closure-work/full-tests.txt`、`full-tests-result.json`、`coverage.json` | 隔离全量512通过/1跳过，覆盖率83.50%；唯一跳过真实Agent opt-in |
| `closure-work/targeted-final*.json/txt` | 全量后仅新增报告/比较反例，55通过；实现未再改变 |
| `closure-work/offline-checks.json`及对应日志 | Ruff、mypy105源文件、133配置契约、validate60/18、replay10通过 |
| `closure-work/usage-reconciliation-plan.json`、`usage-reconciliation-result.json`、`budget-before-reconciliation.public.json`、`budget-after-reconciliation.public.json` | 62笔用量与精确出站请求哈希对应，保留98笔记录，¥3.427110预留降至¥0.313090；非供应商账单 |
| `closure-work/baseline-cleanup.json` | 清理本运行归属隔离数据，前后计数，零残留；未停业务服务 |
| `closure-work/quality-targets-proposal.json` | 九项门槛建议，确认人/时间为空，尚非可执行冻结目标 |
| `closure-work/candidate-preflight-proposal.json`、`candidate-preflight-v2.json` | 单因素8→2组件分析，24/24证据保留、上下文字符约减27.6%；v2反映已对账预算，仍未付费授权 |
| `closure-work/audit-baseline.py`、`prepare-candidate.py`、`reconcile-usage.py` | 本轮可核对离线脚本；后者先精确请求哈希/用量上界校验、保存前快照，再对账，未连接模型 |

本轮实现只改评测评分、Judge兼容解析与报告；未改变生产app、题集、资料、Prompt、REST/SSE、schema或依赖。报价和凭据未输出；候选含凭据profile仅在忽略的本地文件中。

兼容修正范围：精确的type=json_object回显、复制claim的Markdown强调/空白差异；错误字段、改写、数字变化、空claim均拒绝。未知拒答语义不计规则通过。权限/删除提前结束必须有真实访问观测才将检索指标置N/A。

历史失败说明：接手时定向42通过/1失败，暴露非空文字误通过；修正中一次Python条件表达式结合错误由replay反例检出（51通过/2失败），改为显式分支后53通过；最终增加检索前结束和报告反例，全量512通过，再增报告/比较反例定向55通过。一次离线命令包装器未设置子进程UTF-8导致日志读取失败，Ruff/mypy已完成，修复包装后继续配置/validate/replay，未把包装失败冒称成功。

测量范围：内部合成题集，同模型Judge，用户委托AI复核非独立人工；注入经过生产过滤器且样本少，ASGI不测真实网络性能。以上不是硬门禁豁免。最终holdout/同配置60/质量目标/比较/S2交接仍待完成。
