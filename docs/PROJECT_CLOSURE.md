# 项目闭环清单

这份清单用于把项目从“功能已经很多”整理成“可以由别人复现、可以由自己解释、可以拿去面试展示”的个人工程。

## 当前状态（2026-12-05，Asia/Shanghai）

统一当前状态入口；历史文档中的旧数字与空复选框不作为现状依据。
阶段 1 基线 `6b10e9c`、DC-1 `6bfe98e`、先前后端修复 `1f9bffe`、前端修复 `a55d44d` 均为接手前的本地提交。本轮补充修复已提交 `937aa5d`；工作分支 `fix/http-disconnect-lifecycle`。**DC-2 收尾尚未通过验收**：真实 HTTP 与生命周期专项、静态检查和固定回复评测通过，但两次独占后端全量均在既有文档崩溃恢复测试的 30 秒子进程时限失败；该用例单独复跑通过但耗时 29.14 秒。修复后页面复核因浏览器状态捕获连续失败，未执行页面操作。文档/证据尚待独立提交；未 push。

| 项目 | 当前状态与验证边界 |
|---|---|
| 阶段 1 六组正确性/安全修复 | 已完成并于 2026-12-05 在隔离环境复验 |
| 后端全量非 eval | **最近两次独占运行均为 378 passed、1 failed、1 deselected，未跳过；覆盖率 82.00% / 82.28%**。唯一失败是 `test_process_exit_between_commits_is_recovered_without_duplicate_chunks` 的子进程 30 秒超时；隔离单测复跑为 1 passed / 29.14 秒。详见 `dc2/verified-backend-final*` 与 `verified-backend-timeout-recheck` |
| 前端 | 42 passed / 4 文件的既有证据仍适用于当前前端源码：37 个前端文件与 a55d44d manifest 哈希一致；6 条 Hooks 警告和 bundle 提示保留。新代码提交后的隔离页面复核已完成，原 Edge 捕获失败记录仍保留 |
| 静态/配置/固定回复评测 | Ruff、mypy（104 源文件）、132 字段契约通过；Agent 13/13，judge disabled |
| DC 真实 HTTP 断连专项 | 最新 HTTP 12 passed（11 TCP + 1 ASGI）；生命周期 24 passed。修复前对照终态残留 running，修复后为 stopped。专项通过不替代后端全量门禁 |
| 当前页面与真实模型 | `verified-ui-overlap-fixed-final` 在 937aa5d 上复验 Chat/Agent 停止、停止后再发送、Agent 导航返回和 Chat 历史回看；确定性上游与数据库检查结果保留。未测真实模型质量或性能 |
| 工程路线 A / B–E | A 已完成；B–E 各有基础机制，均未完成对应整体验收 |
| RAG/Agent 后续工作包 | 统一评测、权限矩阵、实际模型归因、OTel、业务压测与转人工闭环仍待分项推进 |

证据：[DC-2 收尾记录](evidence/dc-2026-12-05/dc2/README.md)、[DC 历史归档](evidence/dc-2026-12-05/README.md)、[阶段 1 历史报告](STAGE1_CORRECTNESS_SECURITY.md)。旧 `verified-release` 是 1f9bffe/a55d44d 阶段的有效记录，不能代表 937aa5d 的最终全量；当前失败与单项复跑均保留。交接的 10 failed / 77.27% 是另一项已查明的测试启动配置问题，不能与本轮子进程超时混为一谈。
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
