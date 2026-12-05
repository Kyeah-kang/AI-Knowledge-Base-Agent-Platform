# 阶段 1：正确性与安全基线修复

历史阶段日期：2026-12-04（Asia/Shanghai）。实施参考 `a72aa3c`，当时开始时工作区干净、尚未提交；后于 DC-0 提交为 `6b10e9c`。以下保留阶段 1 原始结果与观察，不作为当前数字。

当前状态（2026-12-05）：DC-1 `6bfe98e`、补充后端修复 `1f9bffe`、前端修复 `a55d44d` 和重复取消修复 `937aa5d` 均为本地提交，未 push。DC-2 的生命周期 24 项、HTTP 12 项（11 TCP + 1 ASGI）、静态检查和页面复核通过；两次独占后端全量均为 378 passed、1 failed、1 deselected、0 skipped，唯一失败是既有文档崩溃恢复测试的 30 秒子进程超时。详见 [PROJECT_CLOSURE](PROJECT_CLOSURE.md) 与 [DC-2 证据](evidence/dc-2026-12-05/dc2/README.md)。历史告警因缺少 request_id 仍不可精确归因。

六组专项验收及整体回归已通过。后端最终 **343 passed、1 deselected、0 skipped**，覆盖率 **80.73%**；前端 **42 passed**。证据见 [归档目录](evidence/stage1-2026-12-04/README.md)。页面冒烟另观察到一次 MySQL 连接未归还告警，尚未定位，详见遗留问题；不能据单测通过宣称所有取消路径的资源释放都已验证。

## 1. 边界与兼容性

- 保留 FastAPI、LangGraph、React、MySQL、PostgreSQL/pgvector、Redis 及现有组件；无依赖升级、业务表新增或数据库迁移文件变更。
- HTTP 路径、请求/响应形状及 SSE 事件形状保持兼容。反馈新增明确的 404/422 校验结果；内部 Agent 状态增加可选 `model_name`。
- 新增 `DOCUMENT_TASK_LEASE_RENEW_SECONDS=30`，沿用租期 300 秒；启动校验 `0 < 续租间隔 < 租期`。
- 本阶段未接入 OpenTelemetry、语义缓存、人工接管工单、RAG 新评测或性能压测。固定回复、延迟和成本估算不能作为真实模型质量或性能结论。

## 2. 六组修改、验收和限制

| 项目 | 问题与实际修改 | 专项验证 | 保留边界 |
|---|---|---|---|
| S1-1 认证轮换 | Redis 分离 GET/DELETE 改 GETDEL；格式异常按无效令牌处理，连接异常保持放行。前端同时保存 access/refresh，同页共享刷新 Promise，迟到 401 复用新票，排除认证端点且最多重放一次。登录代次阻止登出、切号后的旧刷新和待重放请求 | 真实 Redis 20 个并发消费者恰好一次成功；前端两轮轮换、20 个并发 401、迟到响应、切号/登出竞态、响应格式错误、暂时失败和认证拒绝 | Redis 故障放行时不保证单次消费；跨标签页协调未实现 |
| S1-2 SSE | POST 无论 retries 配置如何均不自动重发；GET 仅显式重试。断流保留内容并提示检查历史/任务状态；401 显示认证失效。首个终止事件后抑制重复帧及回调，释放 reader；Agent 主动停止清理发送状态并标记已停止 | session/tool/token 前后断流及网络失败时 POST 始终一次；结束/错误/停止回调只触发一次；实际页面停止后再次计算成功 | 不撤销服务端已经完成的操作；手动重试是新请求，未新增业务请求幂等存储 |
| S1-3 时间预算 | SSE 初始化 monotonic 起点；工具上下文携带请求本地 deadline，串行调用前更新剩余时间；自身超时与总预算取最小值，重试共用截止时间；耗尽不启动工具，并区分 timeout 与 budget_exceeded | 受控慢工具不再被约 1ms 提前取消；工具超时、运行预算耗尽、重试不重置预算、并发请求隔离；现有 Checkpoint 恢复用例通过 | 不改变 Checkpoint 恢复时重新建立运行时计时的既有规则；外层总超时保留 |
| S1-4 模型一致性 | 新运行按请求→会话→默认解析白名单；图节点、手写循环、SSE、引用重试和兜底总结显式传主模型。长任务冻结 AgentRun.model_name，审批/Checkpoint 续用；旧状态无模型字段时由运行记录传入，撤销模型明确失败 | model-a/model-b 覆盖普通请求、SSE、手写/共享图并发、兜底总结、长任务会话变更、审批续跑、历史 Checkpoint 和撤销模型 | 字段表示解析后的主模型；原备用模型策略保留，实际备用模型归因与费用待后续 |
| S1-5 反馈权限 | Service 层校验可选 session/message 归属及关系；不存在/他人资源统一 404，本人资源错配 422；管理员个人反馈不绕过校验，不限制消息角色 | 单元矩阵覆盖整体反馈、会话、消息、本人/他人/伪造 ID 和错配；真实 ASGI/数据库验证拒绝无新增行、仅消息关联仍成功 | 不扩展为新的 RBAC 体系，不改变原有可选字段语义 |
| S1-6 文档租约 | 短事务领取即 processing，独立领取标识与尝试次数；独立 Session 心跳；无业务事务准备→持锁发布；PG 事务替换父子切片后再提交 MySQL；续租失败取消等待，不允许旧任务清理新租约。独立任务每 30 秒扫描过期租约；同步回退复用同一路径，失败 embedding 保留不参与检索的切片，发布后失效缓存 | 真实双库竞争领取、超过原租期仍续租、旧租约不能续租/释放/发布、父子切片替换、同步回退、解析与写向量失败、重试上限、忙碌时仍扫描；解析线程屏障及双库间强制进程退出后恢复 | 双库提交不是分布式事务；解析线程无法强制杀停，但失去租约后不能发布；重试可能再次调用 Embedding |

关键代码：`core/token_store.py`、`agent/graph.py`、`agent/tools.py`、`services/agent_service.py`、`services/feedback_service.py`、`services/document_preparation.py`、`services/document_service.py`、`services/document_task_worker.py`、`repositories/document_repo.py`；前端 `api/client.ts`、`utils/token.ts`、`lib/sseClient.ts`、`hooks/useSSE.ts` 和 `pages/AgentChat.tsx`。

文档解析、切片、Embedding 仍复用原有组件。已有单测中依赖 `_process_document` 内部顺序的替身调整到准备/发布边界，持久化断言由真实数据库用例承接；没有通过生产代码增加测试专用分支。

## 3. Worker 一致性和故障证据

领取事务设置 processing、唯一 `lease_owner`、到期时间和尝试次数后立即提交。解析/切片线程与 Embedding 不持有 MySQL 行锁，也不修改待提交 ORM 文档。准备期间由独立 Session 验证所有权并续租。

发布顺序为 PostgreSQL 文档级事务锁（命名空间 73101）→ MySQL 文档行锁→验证租约标识/到期/删除状态→PG 单事务删除旧父子切片并写新结果→PG commit→MySQL 终态 commit。删除/恢复的切片状态变更使用同一 PG 锁；管理恢复先取 PG 锁再修改 MySQL，保持锁顺序。

普通解析或 Embedding 错误发布 failed，不自动当作崩溃重试；Embedding 失败的切片保留但 `is_active=false`，正常检索的 MySQL 文档集合同时限制 completed。失去租约的尝试不得写终态或释放后续租约。过期 processing 未达上限重新排队，达到上限 failed。

故障测试采用事件/线程屏障控制关键顺序：

- 解析线程在屏障中停住，续租返回失去所有权，协程取消；恢复后的新任务成功发布后释放旧线程，切片 ID 和终态保持新任务结果。
- 真子进程在 PG 已提交后、MySQL commit 前执行 `os._exit(71)`；父进程确认 PG 已有切片而 MySQL 仍 processing，过期回收后再次发布，父子块数量不增长且终态 completed。
- 心跳测试先准备服务及结果，领取短租约后以事件确认续租跨过原到期时间，再允许发布；避免把昂贵客户端初始化耗时误判为续租失败。

这些证据支持“恢复后通过替换收敛”。它们不证明跨库原子提交、外部费用仅产生一次或生产负载下的一致性上界。

## 4. 实际测试结果

| 检查 | 修改前实际结果 | 最终实际结果 |
|---|---|---|
| `pytest -m "not eval" --cov=app -q --tb=short` | 294 passed，1 deselected；79.34% | **343 passed，1 deselected，0 skipped；80.73%**；仓库门槛 65% |
| 前端 `npm test -- --run` | 19 passed | **42 passed（4 个文件）** |
| Ruff `check .` | 本阶段保留基线测试日志 | 通过 |
| mypy `app` | — | 通过，103 个源文件；保留既有 untyped 函数提示 |
| `scripts/dev/check_env_example.py` | — | 通过，132 个配置字段 |
| 前端 `npm run lint` | — | exit 0；6 条既有 Hooks 依赖警告 |
| 前端 `npm run build` | — | 通过；保留现有大于 500KB bundle 提示 |
| 固定回复 Agent 评测，指定原 baseline | — | **13/13 案例通过**，整体 passed；judge disabled |

唯一 deselected 为现有 `eval` 标记测试，不是集成测试被跳过。现有固定回复执行器评测已通过脚本显式运行。该脚本的 token/estimated_cost 是配置驱动估算；模型和网络工具均为替身，本次无付费模型调用。其延迟受客户端初始化、日志、覆盖率和本机环境影响，不作为性能压测数据。

保留中间失败证据：首次整体回归为 331 passed、1 failed、1 deselected，心跳用例把覆盖率下客户端初始化放进 1 秒租期；修正测试准备顺序与屏障后，文档专项及整体回归通过。Agent 初次评测 13 个任务均通过，但整体因历史 CRLF 数据集 SHA256 与工作区 LF 不同失败；现规范化换行、兼容旧 LF/CRLF 摘要，并新增“真实内容变化仍拒绝”回归。原数据集及历史分数未改，旧报告未覆盖。

## 5. 环境、命令与复现

Windows 11、Python 3.13.5；FastAPI 0.136.3、LangChain 1.3.7、LangGraph 1.2.4、SQLAlchemy 2.0.50、pytest 9.2.0、Redis Python 客户端 8.0.0、pgvector Python 0.4.2。本轮新建三个一次性 Docker 服务，只初始化隔离测试库：

| 服务 | 镜像 | 仅本机端口 | 数据库 |
|---|---|---|---|
| MySQL | mysql:8.2 | 51244 | stage1_test |
| PostgreSQL | ai-kb-postgres-pgvector:16-0.8.3 | 51245 | stage1_test；vector(1024) |
| Redis | redis:7-alpine | 51246 | DB 0，仅测试实例；refresh 用例使用随机 jti |

现有迁移仅应用到上述空测试库；未对业务库执行迁移或清理。LLM/Embedding 使用假凭据和不可达的 localhost API base；测试通过 monkeypatch/fixture 替换调用。默认关闭 Reranker、限流和文档 Worker，专项按需启动；页面冒烟启用文档 Worker。页面服务已在最终全量测试前停止，避免消费测试待处理文档。

复现脚本见证据目录 [reproduce.ps1](evidence/stage1-2026-12-04/reproduce.ps1)。它要求显式提供**已初始化的隔离测试库**端口，不负责创建、迁移或清理服务，固定库名 `stage1_test`，并将模型地址指向不可达端口。新建空测试库时，按仓库现有迁移方式分别执行 `alembic upgrade head` 与 `alembic -n postgres upgrade head`，只针对该隔离环境。

本轮后台实际通过临时 `run.py` 注入隔离环境，从 backend 目录执行以下命令：

```text
python -m pytest -m "not eval" --cov=app -q --tb=short
python -m ruff check .
python -m mypy app
python scripts/dev/check_env_example.py
python scripts/evaluate_agent.py --output <report.json> --baseline data/eval/agent_baseline_v1.json
```

前端目录执行 `npm test -- --run`、`npm run lint`、`npm run build`。证据目录保留最终日志及基线/中间失败日志；重跑无需付费凭据。未执行真实模型质量评估或负载测试。

## 6. 页面冒烟

在实际 FastAPI/React 与隔离数据库上，用临时确定性 LLM/Embedding 替身验证：

| 流程 | 观察结果 |
|---|---|
| 登录与过期刷新 | 故意返回过期 access，两个普通 GET 均 401，只出现一次 refresh 200，随后两个 GET 200，进入仪表盘 |
| Chat 流式回答 | 发送“阶段1流式冒烟”，页面显示固定回复，会话消息数为 2，发送按钮恢复 |
| Agent 工具 | “计算2+3”显示调用了 1 个工具，回复“计算结果为 5。” |
| 主动停止后发送 | 慢速流出现部分内容后停止，保留内容并标记“已停止生成”；随后再次计算成功 |
| 异步上传与查询 | 从文件选择器上传 stage1-smoke.txt，后端 POST 202；页面后续查询显示 completed、1 个切片 |

浏览器未逐帧捕获 pending/processing 中间态；状态转换和租约逻辑由真实数据库测试验证。页面冒烟覆盖的是实际 UI 与执行器行为，不代表真实 LLM/Embedding 的效果。

## 7. 遗留问题与后续阶段

1. Redis 故障放行期间，Refresh Token 无法保证单次消费；前端刷新合并仅限同一页面。
2. 停止/关闭自动重试不撤销已完成的服务端操作。没有服务端请求幂等存储，人工重发仍是新请求。
3. 解析线程不能强制中止；已验证取消后旧结果不能发布。Embedding 可能重复调用，外部费用不是 exactly-once。
4. PG commit→MySQL commit 仍有窗口，恢复依靠租约与替换，不是分布式事务；需后续长期一致性、备份恢复和运维验证。
5. 备用模型归因与真实费用、审批前端闭环、转人工工单、引用支持性、真实模型质量、OpenTelemetry 和压测按后续阶段推进。语义缓存仍只评估，未引入。
6. 页面主动停止及导航后，日志出现一次 `non-checked-in connection` MySQL 连接回收告警。最终 pytest 资源警告门禁通过，但未复现定位该现场原因，已保存原始片段；需补真实 HTTP 断连下的依赖/流生成器取消与连接池回收专项，不将它描述为已修复。
7. 前端保留 6 条原有 Hooks lint 警告及 bundle 大小提示，登录时保留 passlib/bcrypt 版本读取警告；本阶段未为消除提示而升级依赖。

本报告与 TRACKER 追加本轮证据，不覆盖早期阶段记录。下一阶段开始前应先处理或明确接纳第 6 项资源取消观察，再按既定优先级完善评测与可靠性。

## 8. DC-0 接手续验（2026-12-05）

在新建的隔离三库上应用现有迁移，重跑上述检查：343 passed、1 deselected、0 skipped，
覆盖率 80.73%；前端 42 passed；静态、配置、固定回复 Agent 13/13 和前端 lint/build 通过。
本次未重新操作页面。历史 HTTP 断连告警仍待 DC 专项定位。
新日志独立保存于 [DC 归档](evidence/dc-2026-12-05/README.md)，不覆盖本报告原始证据。


## 9. DC-1 后续复现（2026-12-05）

原第 7 项中记录的断连资源风险已在独立单元与真实 TCP/Uvicorn 路径复现；async-for 资源转发、StreamingResponse body iterator、OpenAI SDK 流和 Agent 取消清理均补齐关闭与 shielded cleanup。隔离网络矩阵 8 passed，DB 池借出归零，受控日志无 non-checked-in 警告。实现与修改前/后原始日志见 [DC-1 归档](evidence/dc-2026-12-05/dc1/README.md)。
原始页面告警缺少 request_id，无法证明它与本次受控复现是同一个触发点；故保留归因边界。当时 DC-2 尚待执行，后续结果见下节。

## 10. DC-2 后续验收（2026-12-05）

最终使用与 DC-0 一致的根虚拟环境和专用隔离三库，生命周期 24 项、HTTP 12 项（11 TCP + 1 ASGI）通过；两次完整非 eval 回归均为 378 passed / 1 failed / 1 deselected / 0 skipped，覆盖率 82.00% / 82.28%，唯一失败是既有文档崩溃恢复测试的 30 秒子进程超时。静态、132 字段契约及固定回复 Agent 13/13 通过。前端 42 passed，lint/build 通过；页面 Chat/Agent 停止、导航、再发送和 Chat 历史回看在 `verified-ui-overlap-fixed-final` 复核通过。

DC-2 区分了启动配置造成的 10 项失败，以及首 token 前查询中断时反复取消驱动清理的新缺陷，后者已由 `937aa5d` 修复并通过真实 TCP 前后回归。50 次断连、10 路混合并发随最终代码重新验证；全量门禁的既有 30 秒子进程时限问题仍保留，未增大时限、过滤测试或降低门槛。原阶段 1、DC-0、DC-1 原始证据保持不变；缺少 request_id 的历史告警仍不能确定归因。详情见 [DC 专项报告](STAGE_DC_HTTP_DISCONNECT.md)。
