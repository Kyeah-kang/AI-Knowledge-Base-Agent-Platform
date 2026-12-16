# 项目闭环清单

这份清单用于把项目从“功能已经很多”整理成“可以由别人复现、可以由自己解释、可以拿去面试展示”的个人工程。

## S1 当前进度（2026-12-12，最终交付待审核）

**S1必要实施已完成，技术验收条件满足，建议用户汇总审核后进入S2。** 九项目标先于候选冻结，唯一top_k 8→2候选tune30通过后完成holdout30，同配置最终60题和40项必复核队列齐全，实际60题均由受托AI复核。原Judge有效59/60，h16连续schema失败保留并由完整显式裁决补全语义；不声称独立人工或60题原Judge全成功。

最终隔离后端523 passed / 1 skipped，覆盖率83.64%；Ruff、mypy105源文件、133配置契约、validate60题/18资料、replay10及报告/比较/合并核对通过。唯一跳过为既有真实Agent opt-in，尚待S2。无权限泄漏，运行归属数据已清理为零。新增token保守核算¥0.403420，历史累计¥0.716510，低于调整后批准额度；1笔零价Embedding未知预留保留。

用户最终验收仍为pending，未代签、未自动启动S2。查看[最终验收报告](S1_FINAL_ACCEPTANCE_REPORT.md)、[当前矩阵](S1_ACCEPTANCE_MATRIX.md)、[证据索引](evidence/s1-2026-12-10-final/README.md)及[S2交接](S2_HANDOFF.md)。S1采集时业务默认与部署未变；本次提交将代码默认模型设为`deepseek-flash`，对应评测profile使用的回答模型，不代表已部署。继续future保留修改；未推送、创建PR或部署。

## S1 基线收口（2026-12-10，历史快照）

真实tune30回答和软件契约30/30，Judge最新有效结果30/30；23项必复核完成，全部30题进一步由受托AI核对，保留真实身份及旧说明更正，不声称独立人工验收。非空文字误判正确拒答的问题已修正，规则27/30与语义判断分别呈现，未知不算通过。

隔离后端全量512 passed/1 skipped，覆盖率83.50%；随后仅新增报告/比较反例，定向55通过，Ruff/mypy/133配置契约/validate60/18与replay10通过。按原请求哈希对账62笔用量，98条账本记录保留，当前占用¥0.313090（非供应商账单），总限额¥10、candidate≤¥5；baseline隔离归属数据清理后零残留。

**S1仍未最终验收或进入S2。** 当前已准备九项质量门槛和唯一候选RERANK_FINAL_TOP_K 8→2，待用户汇总确认门槛与第二批付费范围；之后仍需候选tune30、holdout30、同配置60题、完整复核/比较/最终归档及S2交接。见[汇总审核报告](S1_BASELINE_REVIEW_AND_NEXT_GATE.md)、[当前矩阵](S1_ACCEPTANCE_MATRIX.md)、[本轮证据](evidence/s1-2026-12-10-baseline/README.md)。未拉取/合并main、提交、推送、PR或部署。

## S0 补充验收（2026-12-06，Asia/Shanghai）

`future` / 本地基准 `204ba0e` 上完成计算器资源限制、工具错误及终止原因一致性、
Agent SSE 状态消费和历史展示。最终隔离后端全量 **435 passed / 1 skipped，语句覆盖率 82.69%**；
前端 **53 passed / 6 文件**。Ruff、mypy、132 项配置契约和前端 lint / 构建通过。
唯一跳过为现有 opt-in Agent eval，未进行真实模型质量验收；六条既有前端 Hooks 警告和 bundle 提示保留。

未新增依赖、schema、迁移或配置，未操作业务数据库；没有推送、部署或远端 CI 成功结论。
远端 fetch 因代理故障失败，本次使用明确记录的本地基准。详情见
[S0 报告](S0_BASELINE_AND_FIXES.md) 和 [原始证据](evidence/s0-2026-12-06/README.md)。
下一阶段固定为 **S1 独立 RAG 评测体系**，之后再推进 Agent 可靠性和 MCP。

## S1 第②批标注审核与冻结（2026-12-09，Asia/Shanghai）

用户直接认可 t01–t03，随后明确委托 Codex 接替逐题标注复核。沿用现有审核包完成其余 57 题对照原文与权限夹具的审核，保留真实身份、逐题依据和原 pending 状态；不是 60 题独立人工审核。题目、参考事实、证据锚点和 18 份资料正文均未修改，已冻结，更新后 validate 通过（60 题/18 资料）。见[审核记录](reviews/s1-rag-v1-2026-12-09/review-summary.md)及[预检状态](evidence/s1-2026-12-09-review-preflight/README.md)。

真实隔离模型凭据及服务地址仍缺失，价格与费用上界待核实；无付费调用、无真实基线、无 Judge 校准或质量验收。两批各 ¥5、总计 ¥10 上限保留，付费前仍须用户确认。不重复第①批已完成的工程建设或无变化的测试，S1 总体仍未验收。

## S1 第①批工程收尾与第②批材料（2026-12-09，Asia/Shanghai，历史记录）

已补齐评测质量目标加载、原 Judge 与人工语义裁决、事件/语义拒答区分、跨运行共享两批预算、追加重试、同配置扩展、严格对照及最终同配置合并。替身 pilot 本次 5/5 软件契约及规则诊断通过；恢复复用和扩展到 10 题通过，仍为 `not_evaluated`。60 题审核包已按每批 10 题准备，全部 pending。

本次后端全量 **498 passed / 1 skipped，覆盖率 83.57%**；Ruff、现有 mypy（105 源文件）、133 项配置契约、60 题校验和 10 条重放通过。唯一跳过为 opt-in 真实 Agent eval。失败尝试及修正结果见[工程证据](evidence/s1-2026-12-09-engineering/README.md)；[验收矩阵](S1_ACCEPTANCE_MATRIX.md) 对照原 A–F。S1 总体尚未验收，真实模型、人工审核、质量门槛和最终 60 题仍是后续阻断项；不进入 S2。本轮无付费调用，未提交或发布，未同步 main。

## S1 工程历史交付（2026-12-08，Asia/Shanghai）

S1 的 A–E 工程能力已加入当前 `future` 工作区：版本化 60 题/18 份资料、证据锚点与哈希、分层规则评分、真实链路 observer、严格 Judge 契约、预算账本、独立三服务 Compose、统一 `evaluate_rag_suite.py` CLI、固定轨迹回放和 CI 离线门禁。后端当前重新验证为 **478 passed、1 skipped**；Ruff、mypy 和配置契约通过。隔离 ASGI 权限专项通过。

这不是真实回答质量通过：资料仍标记为待人工审核，软件试跑使用不表达语义的协议替身，真实模型、供应商价格核对、Judge、人工复核和 60 题质量基线尚未执行。详见 [S1 评测运行说明](S1_RAG_EVALUATION.md)。

## 历史状态（2026-12-05，Asia/Shanghai）

统一当前状态入口；历史文档中的旧数字与空复选框不作为现状依据。
阶段 1 基线 `6b10e9c`、DC-1 `6bfe98e`、先前后端修复 `1f9bffe`、前端修复 `a55d44d` 均为接手前的本地提交。本轮补充修复已提交 `937aa5d`；工作分支 `fix/http-disconnect-lifecycle`。**DC-2 收尾验收已通过**：真实 HTTP、生命周期、后端全量、静态检查、固定回复评测和页面复核均通过。后端全量为 `379 passed、1 deselected、0 skipped`，覆盖率 `81.87%`；文档崩溃恢复测试改用专用短文档后在 `8.27s` 内通过。未 push。

| 项目 | 当前状态与验证边界 |
|---|---|
| 阶段 1 六组正确性/安全修复 | 已完成并于 2026-12-05 在隔离环境复验 |
| 后端全量非 eval | **379 passed、1 deselected、0 skipped；覆盖率 81.87%**。`test_process_exit_between_commits_is_recovered_without_duplicate_chunks` 在专用短文档下通过，单项 8.27 秒；验收入口先迁移两库并检查 schema。详见 `dc2/verified-backend-after-fix` |
| 前端 | 42 passed / 4 文件的既有证据仍适用于当前前端源码：37 个前端文件与 a55d44d manifest 哈希一致；6 条 Hooks 警告和 bundle 提示保留。新代码提交后的隔离页面复核已完成，原 Edge 捕获失败记录仍保留 |
| 静态/配置/固定回复评测 | Ruff、mypy（104 源文件）、132 字段契约通过；Agent 13/13，judge disabled |
| DC 真实 HTTP 断连专项 | 最新 HTTP 12 passed（11 TCP + 1 ASGI）；生命周期 24 passed。修复前对照终态残留 running，修复后为 stopped。专项通过不替代后端全量门禁 |
| 当前页面与真实模型 | `verified-ui-overlap-fixed-final` 在 937aa5d 上复验 Chat/Agent 停止、停止后再发送、Agent 导航返回和 Chat 历史回看；确定性上游与数据库检查结果保留。未测真实模型质量或性能 |
| 工程路线 A / B–E | A 已完成；B–E 各有基础机制，均未完成对应整体验收 |
| RAG/Agent 后续工作包 | 统一评测、权限矩阵、实际模型归因、OTel、业务压测与转人工闭环仍待分项推进 |

证据：[DC-2 收尾记录](evidence/dc-2026-12-05/dc2/README.md)、[DC 历史归档](evidence/dc-2026-12-05/README.md)、[阶段 1 历史报告](STAGE1_CORRECTNESS_SECURITY.md)。旧失败日志保留为历史诊断；交接的 10 failed / 77.27% 是测试启动配置问题，空库运行的表不存在错误是环境准备问题，均不代表最终代码失败。
测试只操作带专项标签的 MySQL/PG/Redis 实例，没有迁移、清理或故障操作业务服务。
本轮专项进程与三个测试容器已按命令行、端口、容器标签核对后清理；新增 [cleanup-final-before.json](evidence/dc-2026-12-05/dc2/cleanup-final-before.json) 与 [cleanup-final-after.json](evidence/dc-2026-12-05/dc2/cleanup-final-after.json)，不覆盖历史 `cleanup.json`。首次清理脚本误匹配宿主 PowerShell 后改用固定 PID，未误停非专项容器。
现有健康容器不等于已部署工作区源码。
DC-1 实现和复现证据见 [专项报告](STAGE_DC_HTTP_DISCONNECT.md) 与 [DC-1 原始日志](evidence/dc-2026-12-05/dc1/README.md)。

归因限制：2026-12-04 页面告警缺少 request_id，不能确定与本次受控缺陷为同一触发点。DC-2 复现查询中取消时驱动清理被重复取消的问题，`937aa5d` 以真实 TCP 前后失败/通过日志证明修复。纯 ASGI 限流与提交 shield 单独不足，旧重叠取消记录均按实际结果保留。旧页面证据有停止、导航、再发送和历史回看，但不是 937aa5d 的页面复核；本轮没有取得 HAR/Network 导出。保留前端 6 条 Hooks 警告、bundle 提示及页面 Ant Design List 弃用提示。Redis 刷新故障放行、跨标签刷新、请求幂等、
解析线程不可强杀、Embedding 重复调用和跨库提交窗口等边界仍保留。
扫描现状：pip-audit/Trivy 只报告、不阻断；Trivy 当前仅扫后端。
CI 无输入的生成 Judge 会 skipped，退出 0 不代表回答质量通过。

## 四个闭环验收门

历史阶段 2（2026-11-19）已完成应用/测试退出清理：应用关闭时释放 Redis/MySQL/PostgreSQL；公共测试夹具在每个测试的事件循环结束前清理同样的资源，HTTP 测试客户端也显式关闭。新增 8 个回归用例，包含真实连接池退出验证。详见 [阶段 2 记录与练习](STAGE2_RESOURCE_LIFECYCLE.md)。这不代表已经完成干净环境 Docker 部署或真实模型问答验收。

### 1. 可复现

- [ ] 从新目录复制 `.env.example` 为 `.env`，生成随机 `JWT_SECRET_KEY`。
- [ ] 执行 `docker compose up -d --build`。
- [ ] 等待 MySQL、PostgreSQL、Redis 和后端健康检查通过。
- [ ] 新注册用户，创建知识库，上传一份文档。

### 2. 功能正确

- [ ] 文档状态经历 `pending → processing → completed`，失败时进入 `failed` 并显示原因。
- [ ] 问答回答包含引用片段，且只能命中所选知识库。
- [ ] Agent 计算器能返回结果，工具卡片和最终答案都能保留。
- [ ] 停止、重试、刷新页面和连续追问行为正常。
- [ ] 删除知识库后，PostgreSQL 中对应切片不再参与检索。

### 3. 效果可证明

- [ ] 用 `backend/scripts/evaluate_rag.py` 跑评测集，记录 recall@k、MRR、无答案误召回率和延迟。
- [ ] 每次修改切片、阈值或 Prompt 后保存 before/after 结果。
- [ ] 不编造访问量和准确率；没有真实流量时，报告评测集和测试数据的范围。

### 4. 能被面试官理解

- [ ] README 说明业务问题、架构、技术取舍和运行方式。
- [ ] 准备一张系统架构图、一张上传时序图、一张 RAG 问答链路图。
- [ ] 准备 3 分钟演示：登录 → 建库 → 上传 → 问答 → 引用 → Agent 工具。
- [ ] 能解释双库一致性、RAG 评测、SSE、权限隔离、失败可见、成本控制和部署方式。
- [ ] 简历只写真实指标，并能指向代码和测试证据。

## 当前仍需主动说明的生产限制

- 上传处理已拆为后台租约 Worker（`services/document_task_worker.py`）：接口返回 202 + pending，解析/切片/embedding 异步完成，Worker 崩溃按租约超时回收；前端轮询状态。
- access token 仍保存在浏览器端存储中，生产环境应配合 HttpOnly Cookie、CSRF 防护和更严格的令牌策略。
- 动态工具目前只有可执行注册表中的工具能运行，管理端新增 schema 不会自动生成执行器。
- 备份目前适合本地演练，生产还需要异地、加密、保留周期和恢复演练。
- 当前 Compose 是单实例本地复现方案，生产部署还需要 HTTPS、镜像 digest、独立迁移任务、指标采集和告警。

## 建议的收尾顺序

1. 用根目录 `.env.example` 在干净环境完成一次 Compose 冒烟，并保存终端日志和关键截图。
2. 修正或删除历史文档中的过期数字和“未实现”描述，只保留当前状态与历史复盘的明确标记。
3. 录制一个不超过三分钟的演示视频，展示真实错误路径：无效密钥、检索失败、权限越界和恢复后的正常问答。
4. 找一个真实的小组织或校园场景试用，记录 20—50 个问题，补充评测集和用户反馈。
5. 最后再做外观优化、更多 Agent 工具和模型扩展；这些工作不能替代可复现、可评测和可解释的交付证据。
