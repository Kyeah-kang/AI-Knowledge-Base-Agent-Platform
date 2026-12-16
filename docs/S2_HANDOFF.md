# S2交接：Agent可靠性与评测

2026-12-12，Asia/Shanghai。S1必要实施已完成，见[S1最终报告](S1_FINAL_ACCEPTANCE_REPORT.md)。最终60题技术门禁通过，用户汇总验收仍待确认；本文件准备交接，不表示S2实施或新付费运行已启动。

## 可直接复用的基础

| 资产 | 用途及边界 |
| --- | --- |
| [rag-v1题集](../backend/data/eval/v1/manifest.json) | 60题/18资料，事实、锚点、权限/删除/注入场景齐备；标注真实审核身份保留。holdout v1已接触。 |
| [最终60题记录](evidence/s1-2026-12-10-final/final60/report.json) | 当前冻结配置的检索、上下文、回答、引用和访问观测回归依据；不是Agent工具完成率基线。 |
| [原tune基线](evidence/s1-2026-12-10-final/baseline-with-final-evaluator/report.json) | 原top_k=8真实表现，同一最终评测器的派生报告；原v2.1基线和哈希另外保留。 |
| [冻结配置](evidence/s1-2026-12-10-final/experiment-freeze.json) | 最终top_k=2、DeepSeek官方deepseek-flash、思考关闭、SiliconFlow.cn免费bge-m3、本地重排；配置无凭据。S1采集期间业务默认未随评测更改；本次提交将默认模型设置为deepseek-flash，未部署。 |
| [质量目标](evidence/s1-2026-12-10-final/quality-targets.json) | 九项RAG门槛；Agent还需建立任务、工具和状态指标，不能仅套用RAG分数。 |
| [评测CLI](../backend/scripts/evaluate_rag_suite.py) | 离线validate/replay/report/compare/combine；在线执行、追加重试和裁决。旧记录兼容；无新REST/SSE契约。 |
| [Observer与运行模块](../backend/scripts/rag_eval/runner.py) | 实际输入、引用、阶段观测与隔离ASGI采集；扩展Agent时继续区分运行完整性、契约、诊断、语义和最终验收。 |
| [共享费用账本快照](evidence/s1-2026-12-10-final/budget-final.json) | 出站前预留、追加尝试、未知用量保留、显式授权修订；不能换目录重置余额。快照不含凭据。 |

## 复现与使用约定

从项目根目录执行离线检查，不触发模型或数据库：

```powershell
& .\.venv\Scripts\python.exe backend/scripts/evaluate_rag_suite.py validate --suite backend/data/eval/v1
& .\.venv\Scripts\python.exe backend/scripts/evaluate_rag_suite.py replay --suite backend/data/eval/v1
& .\.venv\Scripts\python.exe docs/evidence/s1-2026-12-10-final/verify-delivery.py
```

最后一条只核查已归档文件哈希、评测器、题集、运行一致性及必需记录。若当前源码发生变化，校验应报告差异，不能直接覆盖归档来消除差异。完整流程与命令见[运行说明](S1_RAG_EVALUATION.md)。

两次真实评测的数据库夹具已清理，禁止把已清理运行用 `--resume` 当作在线继续；复算报告可以离线进行。新实验建立新目录、验证专用端口与容器标签，使用新取得的付费授权和当前余额/报价；保留历史账本。凭据只在忽略的本地profile或环境变量，不复制进证据。

最终两个采集manifest的Git工作区指纹相同。采集后修正仅涉及报告识别显式裁决，以及既有TCP测试等待清理的断言；生产RAG实现、配置、题集、Prompt和目标未变，原manifest不改。评测器最终源码和差异前证据已归档。新实现比较要重新核对源码/配置，不能忽略Git指纹失败。

## S2需要新增的评测维度

S2首先按原计划核对现有Agent执行与审批能力，再设计任务级样本。优先覆盖工具选择/参数正确性、终止原因、失败与超时、取消后资源释放、审批/恢复、重复执行与副作用，以及RAG答案和工具结果之间的事实归属。成功必须有实际执行证据；模型声称“已完成”、HTTP成功或SSE完成不等于任务达成。

复用S1的追加记录、哈希、配置冻结、费用和失败归因机制。任务成功率、工具结果正确性、安全边界、状态一致性、恢复可靠性分别报告，再建立真实Agent基线；既有opt-in真实Agent评测仍未执行，不能把RAG60题视为其替代。

RAG回归用本次已知60题；如根据已接触holdout细节调整参数或Prompt，新的泛化验收必须创建并审核新的holdout版本。不要再把rag-v1 holdout称为未见样本。企业流量、独立人工审计、新攻击类型和真实性能在相应阶段补充，不倒挂为已完成的S1能力。

## 交接状态

无待修复的S1实施阻断项；等待用户审核[S1最终总结](S1_FINAL_ACCEPTANCE_REPORT.md)。S2不继承“原Judge全成功”的说法：原有效59/60，h16有实际响应、严格裁决和依据，语义记录完整60/60。后续扩展需保留这一区分。
