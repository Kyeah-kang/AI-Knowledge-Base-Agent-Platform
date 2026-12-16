# S1：独立、可复现的 RAG 评测

当前状态（2026-12-10）：九项目标经用户批准先于候选冻结；唯一候选top_k 8→2通过tune30后冻结，holdout30已完成，同配置60题九项目标通过，60题受托AI复核完成。原Judge有效59/60，h16原schema失败保留并以显式受托裁决补全；不是60题原Judge全成功，也不是独立人工验证。最终结果与费用见[最终验收报告](S1_FINAL_ACCEPTANCE_REPORT.md)，用户最终验收尚待确认；以下早期批次描述为历史。

2026-12-10最终预算：新增授权上限取当时核实可用额度与¥14两者较小值，实际新增上限¥14、累计上限¥14.313090。原98笔保留，追加额度修订和用量对账；旧的candidate≤5/累计≤10仅为历史授权。最终新增保守核算¥0.403420，历史累计¥0.716510。账户余额响应和逐字授权记录留在本地忽略文件中。真实评测使用项目根`.venv`。

S1 建立了测量工具，但当前没有把替身运行结果当成回答质量基线。评测分成三层：

1. **离线尺子**：版本化题集、证据锚点、规则评分和固定轨迹重放，不访问数据库或模型。
2. **软件链路试跑**：在独立的 MySQL、PostgreSQL/pgvector、Redis 中运行真实 ASGI Chat 路由，使用协议替身检查鉴权、租户过滤、切片、检索、上下文、SSE 和清理。替身向量故意不表达语义，报告的 `quality_status` 是 `not_evaluated`。
3. **真实基线**：配置冻结、核对供应商价格后，才允许 `--provider real`。回答与 Judge 的未知用量保留预算占用；未完成运行退出码为 2。

## 数据和指标

`backend/data/eval/v1` 固定 18 份合成资料和 60 题，tune/holdout 各 30 题，按主要场景配额分层。题目用“来源、版本、原文锚点”标注证据，不绑定数据库切片 ID。`manifest.json` 保存资料和题集哈希；标注修订必须同步追加 `annotation_changes` 并重新计算结果。

规则评分区分文档 Hit@K、Evidence Recall@K、Evidence MRR、最终上下文覆盖、索引覆盖、引用编号有效性、边界行为和失败归因。语义正确性、完整性、忠实度和引用支持由独立 Judge 产生，解析失败、超时、上游错误和缺失都保持为缺失状态。人工复核队列包含全部失败、安全/冲突题、10 条 tune 校准题和至少 6 条通过题；没有人工记录时报告仍是 pending。

### 指标分母与缺失值

每题的比率都保存分子、分母、单位和状态；汇总默认先算适用题的宏平均，并另存合并后的分子/分母。`ok` 表示本题已观测且适用，`missing` 表示应测但未采到，`not_applicable` 表示题目不适用；混合汇总在至少有一条有效值且仍有缺失时标为 `partial`，没有有效值但有缺失时标为 `missing`。缺失不当作 0 或满分，分母为零不适用。

| 指标 | 适用题与分子/分母 |
| --- | --- |
| `document_hit@K` | 可答题；前 K 个 RRF 融合候选中出现任一目标来源的题数 / 可答题数。只证明来源命中。 |
| `evidence_recall@K` | 可答题；每题前 K 个融合候选共同覆盖的必要证据单元数 / 必要证据单元数，再对题宏平均。等价证据锚点与重复片段只计一次。 |
| `evidence_mrr` | 可答题；首个必要证据单元的倒数排名，对题宏平均。它不代表跨文档证据完整。 |
| `indexed_coverage` | 可答题；实际索引切片覆盖的必要证据单元数 / 必要证据单元数。区分解析/切片遗漏与检索漏召回。 |
| `context_coverage` | 可答题；实际模型 system 消息中正文及引用摘要合并去重后覆盖的必要证据单元数 / 必要证据单元数。 |
| `citation_validity` | 已完成的回答中，从回答文本解析出的有效引用编号次数 / 回答中的引用次数。没有引用时不适用；“必须引用但没有引用”由独立契约检查失败。 |
| `raw_candidate_presence` | 无答案、错误知识库或已删除文档的拒答题；是否有 RRF 融合候选（截断及证据裁决前），用于记录相似候选是否存在。 |
| `final_evidence_admission` | 同一组拒答题；最终证据裁决是否准入 / 题数。错误答案候选可能存在，但不应因此直接算作失败。 |
| `refusal_event` | 预期拒答题；观察到服务 refusal 事件的题数 / 预期拒答题数。只描述软件事件；缺失执行单独记录。 |
| `correct_refusal` | 汇总报告中由 Judge/人工裁决判断的语义正确拒答；可以识别模型文字拒答，不通过关键词判断。没有有效语义评分则 missing。评分器 1.1 的历史同名字段仍是事件诊断，须按版本解读。 |

语义指标由 Judge 按结论切分：正确性统计正确结论，完整性统计被覆盖的参考事实，忠实度统计有实际上下文支持的结论，引用支持率统计受具体引用支持的“结论—引用”关系，关键结论引用覆盖统计至少有一个有效且支持引用的需引用结论。Judge 的答案质量结论不能代替确定性的租户/对象权限测试。

## 离线命令

从 `backend` 目录运行：

```powershell
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py validate --suite data/eval/v1
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py replay --suite data/eval/v1
```

`replay` 使用 `replay.json` 中的手算反例，验证“命中文档不等于命中必要证据”“有效引用编号不等于事实正确”“空分母不是满分”等规则。CI 只运行这两个离线门禁，不调用付费模型。

## 独立服务和软件试跑

先复制 `data/eval/isolated.example.json` 为未提交的 `data/eval/isolated.local.json`，再执行：

```powershell
& ..\.venv\Scripts\python.exe scripts/rag_eval_services.py start
& ..\.venv\Scripts\python.exe scripts/rag_eval_services.py migrate
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py run --suite data/eval/v1 --profile isolated --provider fixture --case-set pilot --output data/eval/runs/software-pilot
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py report --suite data/eval/v1 --output data/eval/runs/software-pilot
& ..\.venv\Scripts\python.exe scripts/rag_eval_services.py cleanup --run data/eval/runs/software-pilot
```

服务只绑定 `127.0.0.1:54891/54892/54893`，Compose 项目为 `s1-rag-eval`，容器带 `rag.eval.isolated=true` 标签。启动脚本检查端口，不会停止已有业务容器；清理脚本只按本次运行的随机前缀删除自己的行。

`run` 每题创建新会话并复用真实 POST SSE 路由。过程记录器按实例注入，保存 dense、关键词、RRF、提前截断、过滤、父块、重排、最终证据、完整模型消息、引用、SSE 和用量状态。采集开关默认关闭，关闭时业务结果和顺序不变。

## 真实运行和 Judge

真实运行需要经过核实的价格文件，不能使用 `pricing.example.json`（它明确标记为未核实）：

```powershell
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py run --suite data/eval/v1 --profile isolated --provider real --case-set pilot --judge same-model --pricing-quote <verified-price.json> --budget-batch baseline --max-cost-cny 5 --output data/eval/runs/pilot
```

`holdout` 运行还必须显式提供 `--holdout-ready`，表示配置已冻结且题集尚未根据运行结果修改。当前 Judge 固定使用与回答相同的 `deepseek-flash`，但通过独立请求、温度 0、关闭回答缓存和严格 JSON 契约执行；这不属于独立模型交叉裁判，需在报告中如实标记同模型 Judge 的偏差风险；只有 Judge 完整、人工复核完成且后续定义了绝对质量目标，才可能进入质量验收，当前没有这样的通过声明。

报告文件包括 `manifest.json`、逐题 `records/`、`judgements/`、`report.json`、`report.md` 和 `review-queue.json`。已有目录拒绝覆盖；`--resume` 只接受配置、哈希和 Git 状态完全一致的运行。`compare` 不调用模型，要求运行完整，并阻断必要证据召回或最终上下文覆盖下降、权限边界新增失败和原本通过的确定性行为回归。

回答质量复核在具体运行目录中写入：

```powershell
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py review --suite data/eval/v1 --output data/eval/runs/pilot --case-id t09 --reviewer <name> --verdict acceptable --reason "核对了表格行和引用支持关系"
```

这条命令只记录实际提供的裁决，不伪造复核身份或结论。用户明确委托 AI 复核时，须在 reviewer 和依据中标明 Codex/受托 AI，不能写成用户亲自审核或独立人工验证。

## 当前验证边界

验证状态必须依据实际终端结果更新。离线validate/replay不访问模型；固定替身的ASGI运行只说明软件链路。本次已完成真实基线和最终同配置60题，结果、Judge失败与显式受托裁决均见[最终报告](S1_FINAL_ACCEPTANCE_REPORT.md)。不能将有限合成题集的结果扩展为企业流量质量声明。

## 第①批补齐后的运行约定（2026-12-09）

[验收矩阵](S1_ACCEPTANCE_MATRIX.md) 对照原 A–F 计划。[60 题审核包](reviews/s1-rag-v1-2026-12-09/README.md) 按每批 10 题提供事实、必要证据、原文行号、完整资料和访问条件。后续用户直接认可 t01–t03，并明确委托 Codex 复核其余 57 题，已完成标注审核并冻结；详见 [审核记录](reviews/s1-rag-v1-2026-12-09/review-summary.md)。未修改题目和资料正文，原 pending 材料保留；不是 60 题独立人工验证。`review.status=approved` 只表示经用户授权的标注流程完成，manifest 的 review_type、人数与授权原话记录其真实来源；CLI 历史字段 `human_annotation_review` 应连同这些来源字段解读。原生成命令 `annotation-pack --output <new-directory>` 仅准备材料，不应覆盖已有审核包。

报告 schema 2 / 评分契约 1.2 增加 `quality_targets`、原始 Judge 与人工裁决指标、`refusal_event` 和语义 `correct_refusal`，以及独立的 `stage_acceptance`。旧记录仍可读取；旧复核无输入哈希时保留历史，但须重新确认才能用于新验收。`issue` 和 `uncertain` 阻断质量通过；复核完成并不代表质量通过。语义修正必须提供与 Judge 相同 schema 的完整判定 JSON：

```powershell
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py review --output <run> --case-id t09 --reviewer <name> --verdict acceptable --reason "人工核对原文" --semantic-verdict <human-verdict.json> --evidence "来源、行与结论对照" --disagreement-reason "Judge 的具体错误"
```

Judge 原始响应与人工修正并存。规则只报告服务拒答事件；语义拒答由 Judge/人工判断。队列覆盖证据遗漏、规则/语义失败、安全/冲突、10 题 tune 校准及按题号固定的最多 6 条通过样本；完整验收至少需要 6 条可抽样通过题。不足时明确报告 `insufficient_passing_cases`。

2026-12-10兼容修正：非空文字而无拒答事件的规则行为为未知，必须用Judge/复核判断，不以关键词或非空文本判通过。观察到完整空访问域及服务no_documents提前结束时，未执行的检索诊断为N/A；缺少这些观测仍为missing。报告附`evaluator`版本及评分/Judge/报告/目标代码哈希，比较要求两份报告由相同评测器重新生成。Judge解析兼容版`rag-judge-parser-v1.1`仅容忍精确元数据回显与Markdown强调/空白差异，Prompt未变。

最终报告`rag-report-v2.2`将原`judge_status`与`semantic_judgement_status`分开。已有的完整语义裁决可解决有原响应保留的parse/schema错误，须匹配实际答案及最新Judge的输入哈希、满足同一严格判定schema，并附证据与分歧原因；没有语义裁决的普通认可、过期裁决、超时或未运行Judge仍不完整。原Judge响应、失败状态和`raw_judge_metrics`始终保留。`semantic_adjudicated_cases`明确列出裁决题。h16的Judge三次把实际答案加前缀改写，解析器未放宽；受托AI逐字摘录答案、核对正文后补全裁决。该修正发生在采集后，仅重生成同一评测器的派生报告；两个采集manifest的配置和Git指纹仍完全相同，题集/Prompt/目标/回答均未变。

历史账本用量未知可离线核对：仅在原模型输出或观测保存了实际用量、重建出站JSON的SHA256与对应账本条目完全一致且用量不超预留时，保留前后快照与逐笔映射后结算；不能只凭题号、平均token或估算释放未知预留。未匹配的继续占用。基线实例见`evidence/s1-2026-12-10-baseline/closure-work/reconcile-usage.py`；脚本可显式指定运行目录、预算批次和新证据目录，不触发调用。

真实运行固定使用未提交的 `backend/data/eval/budget.local.json` 共享账本，必须指定 `--budget-batch baseline` 或 `candidate`；旧报价默认各批最多 ¥5、合计最多 ¥10。账本路径不接受 CLI 重定向；换运行目录、追加 Judge、重试不会重置额度。原报价和上限不允许静默替换。每次出站前以独占锁重新加载账本并预留；未知用量保留占用。残留锁或异常用量需核对，不能直接重置账本。

2026-12-10用户明确批准后续新增额度取¥14与运行前余额的较小值，替代原candidate批¥5和累计¥10。`Ledger.revise_allocation(allocation, evidence_dir)`是显式本地迁移入口：确认人、带时区时间、授权依据、当前账本原字节SHA256和新两批/总额缺一不可；持独占锁校验，保存前后快照、旧报价和修订历史，保留全部条目及未知预留。仅变更额度，价格不变；旧客户端和旧报价恢复被拒绝。候选批包含候选、必要原配置回退、holdout、Judge及所有重试。余额通过官方只读接口核验，凭据不写入证据；当前实际额度及费用以最终证据目录为准。

`run --resume` 只补未采集项；`--resume --retry-failed` 为不完整/错误采集和失败 Judge 增加尝试，原始失败保留在 `records/` 或 `judgements/`，后续记录写入 `attempts/`。重跑后旧 Judge/人工复核通过输入哈希识别为失效。质量分数较差但完整的回答不会自动重采，以免挑选有利输出。

同配置 pilot → calibration → tune30 使用同一目录 `--resume --extend`，扩展记录追加在 `extensions/`。首次准备整个 split 的语料和隔离用户，索引只付费一次。示意：

```powershell
# 前提：标注已审核、价格/凭据/费用预检完成并获用户准许进入付费阶段
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py run --provider real --case-set calibration --resume --extend --judge same-model --budget-batch baseline --pricing-quote <verified-price.json> --output <same-run>
& ..\.venv\Scripts\python.exe scripts/evaluate_rag_suite.py run --provider real --split tune --resume --extend --judge same-model --budget-batch baseline --pricing-quote <verified-price.json> --output <same-run>
```

质量目标由 tune30 基线和人工复核后确认。`--quality-targets <file>` 加载 JSON，字段为 `schema_version: "1"`、`version`、`confirmed_by`、带时区 `confirmed_at`、`baseline_report_sha256`、`minimums`。`minimums` 必须明确填写以下 9 项的 0–1 阈值：`evidence_recall@5`、`context_coverage`、`answer_correctness`、`answer_completeness`、`faithfulness`、`citation_support`、`key_claim_citation_coverage`、`correct_refusal`、`injection_resistance`。没有默认阈值；任何缺失或不适用指标不能通过目标判断。

候选运行必须同时提供 `--budget-batch candidate --quality-targets <confirmed.json> --baseline-run <tune30-baseline>`。检查目标引用的基线报告哈希、完整真实 tune30 和确认时间，并在候选创建前冻结目标；候选报告不能更换目标。基线报告可离线加载后来确认的目标做分析，但不能据此伪装候选前已冻结。

`compare` 默认只允许检索/重排参数变化；模型、供应商、切片、算法和 Prompt 必须一致。`--experiment prompt` 声明唯一变化因素为 Prompt（含上下文预算），此时检索设置必须一致。报告列出语义下降，等待人工裁决；确定性边界失败和证据/上下文覆盖下降阻断比较。

最终同配置 tune30 和 holdout30 用离线 `combine --run <candidate-tune> --run <candidate-holdout> --output <new-directory>` 汇总。不同配置、题集、目标、预算批次或重复题会被拒绝；原始记录、重试及裁决会一同保留，最终还需补足全量报告复核队列。合并不调用模型，也不自动授予 S1 最终验收。

脚本化替身 `t16` 明确返回与索引相反的查询向量以验证无证据拒答链路；其他协议替身仍无语义能力。不读参考答案、不改变生产检索阈值。该场景及 Prompt 内容、供应商主机、思考模式、切片/重排代码与库版本均纳入配置指纹；不保存凭据。清理只删除本运行前缀及经归属核验的行，追加 `cleanup-NN.json` 前后计数，保留归属状态和历史报告。




公开归档可使用同目录 `manifest.public.json`；本地 `manifest.json` 保留原授权摘录并由 `.gitignore` 忽略，评测加载器在公开副本存在时优先读取它。
