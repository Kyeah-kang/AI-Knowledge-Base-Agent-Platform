# DC-2 最终验收证据

日期：2026-12-05（Asia/Shanghai）。源码修复提交为 `937aa5d`；`1f9bffe` 与 `a55d44d` 是接手前提交。旧 `source-manifest.json` 保留为历史记录；`source-manifest-937aa5d.json` 对照最终代码提交的 Git blob 与文件 SHA256。测试环境 JSON 中的 HEAD 记录测试启动时的工作树状态，不能单独替代最终源码映射。

当前结论：**DC-2 收尾未完成**。生命周期、HTTP、静态检查、固定回复评测和页面复核通过；两次独占后端全量均有同一个既有测试超时失败。统一现状见 [PROJECT_CLOSURE](../../../PROJECT_CLOSURE.md)。历史阶段 1、DC-0、DC-1 原始目录保持不变；所有新提交仅在本地，未 push。路线 B–E 未因此完成。

## 有效的最终证据

| 检查 | 实际结果 | 文件 |
|---|---|---|
| 后端全量非 eval | 两次独占运行均为 **378 passed、1 failed、1 deselected、0 skipped**；覆盖率 **82.00% / 82.28%**。唯一失败是 `test_process_exit_between_commits_is_recovered_without_duplicate_chunks` 的子进程 30 秒超时；单独复跑 1 passed / 29.14 秒 | `verified-backend-final/backend.txt`、`verified-backend-final-rerun/backend.txt`、`verified-backend-timeout-recheck/test.txt` |
| 真实 TCP/Uvicorn 专项 | **12 passed（11 TCP + 1 ASGI）**，包含查询中取消、首 token 前/部分输出/done、工具中断、50 次断连、10 路混合并发、后续成功；池借出归零 | `verified-http-final/http.txt`、`verified-lifecycle-final/` |
| 生命周期回归 | 最终 **24 passed**；修复前对照仍保留终态 `running` 的失败记录 | `verified-lifecycle-final/`、`verified-overlap-final-before/`、`verified-overlap-final-after/` |
| 固定回复 Agent eval | **13/13，judge disabled，exit 0** | `verified-release/agent-eval.txt`、`agent-eval.json` |
| Ruff / mypy / 配置契约 | 全部 exit 0；**104 个源文件 / 132 个字段** | `verified-release/ruff.txt`、`mypy.txt`、`config.txt` |
| 前端测试 / lint / build | **42 passed（4 文件）**；均 exit 0 | `verified-final/frontend-*.txt`、`frontend-exit-codes.json`；此后前端源码未变 |
| 真实页面 smoke | 最新代码上 Chat/Agent 部分输出停止、停止后再发送完成、Agent 生成中导航后返回、Chat 历史回看通过；首次诊断 Chat 请求有一次重试，结果与清理状态均留存 | `verified-ui-overlap-fixed-final/browser-observations.json`、`database-after.json`、`verified-ui-overlap-fixed/app/app.log` |
| 上游 / 数据库 / 锁 | 最新页面复核的 Agent/Chat 成功提示均 closed；首次 Chat 诊断提示累计 2 次且均 closed；Agent stopped/completed 正确，无会话锁、MySQL 活跃事务或 PG idle-in-transaction | `verified-ui-overlap-fixed-final/upstream-after.json`、`database-after.json` |

唯一 deselected 为既有 eval 测试，固定回复脚本另行执行。没有跳过、xfail、过滤集成测试或警告、调整测试超时、覆盖率配置或门槛。仓库默认门槛仍为 65%，本专项额外要求不低于 DC-0 的 80.73%，实测达到。固定回复评测不能证明真实模型质量、性能或费用。

## 环境与失败诊断

使用根目录 `.venv/Scripts/python.exe`：Python 3.13.5、FastAPI 0.136.3、Starlette 1.2.1，与 DC-0 版本一致。旧 UI 运行于 `backend/.venv`（Python 3.13.9、FastAPI 0.137.0、Starlette 1.3.1），不能混用其结论。未升级任何依赖。

仅连接 `kb-dc-20261205-mysql/pg/redis`，端口分别为 54891/54892/54893，MySQL/PG 库名均 `stage1_test`。服务身份及启动设置见各 `*-environment.json`。测试模型地址默认本机拒绝连接端口；HTTP 测试启动随机本机端口替身；页面使用本机 8766 确定性上游。未调用付费模型或业务数据库。

交接的 `backend-final.txt` 为 **10 failed、360 passed、1 deselected，77.27%**，不是通过证据。`verified-ui-config/ui-config.txt` 在同样两项配置（`AGENT_TASK_WORKER_ENABLED=false`、`LLM_MAX_RETRIES=0`）下重现同样 10 项失败（另 16 passed）；改为长任务启用、重试 2 次，`verified-diagnosis/diagnosis.txt` **26 passed**。说明这 10 项失败源于测试启动配置，无须修改产品重试或长任务逻辑。

最终全量由 `run_checks.py` 在子进程导入应用前显式注入隔离设置，不继承 UI 的测试开关。旧日志保留原名，不将文件名中的 `final` 视为成功标记。

## 修复证据与归因边界

1. 旧 `ui-logs/app.log` 的 11:39:59、12:27:51 包含 BaseHTTPMiddleware 取消路径下的 COMMIT/连接收尾错误。`rate-limit-pre-fix.txt`、`rate-limit-post-fix.txt` 均通过，不能独立证明该中间件修复前失败。纯 ASGI 改造消除了额外请求任务，限流头/拒绝行为由原回归及新增测试覆盖；没有证据将所有错误单独归因于限流中间件。
2. `ui-logs/after-rate-limit-fix/app.log` 在 12:47、12:50、12:51 仍有错误，不能整目录标记修复后通过。首次接手后的 `verified-ui/app/app.log` 在 13:29:29（request_id `3f2fde0801494a61`）又复现首 token 前导航时的驱动取消错误；当时纯 ASGI 与提交 shield 已存在，说明仅这两项不足。
3. 新真实查询中断用例 `verified-query-before/http.txt` 为 **2 failed、9 passed**；SQLAlchemy/aiomysql 的连接失效清理被 AnyIO level cancellation 再次打断。响应持有原生任务、仅取消一次并汇合，Chat/Agent 中断事务在依赖正常退出前 shield rollback 后，`verified-query-after/http.txt` **11 passed**。`verified-response-before/lifecycle.txt` 在 DC-1 提交上 **4 failed、19 passed**，验证异步清理与提交 shield 的缺口。
4. `verified-ui-overlap-fixed-final` 在 937aa5d 上使用隔离应用内浏览器复核。Chat 的部分输出停止、停止后再发送完成、Agent 的部分输出停止、停止后再发送完成、Agent 导航返回和 Chat 历史回看均有 DOM 记录。首次 Chat 诊断因等待路径产生一次额外请求，最终上游状态为该提示 2 次且均 closed；其余最终提示各 1 次且 closed。`database-after.json` 显示无 MySQL 活跃事务、PG idle-in-transaction 或会话锁，AgentRun 为 stopped/completed。未获取 HAR/Network 导出；页面提示保留。
5. **2026-12-04 历史告警缺少 request_id，仍不能确定与本次受控缺陷为同一触发点。**最终受控回归通过不改变该历史归因限制。

`verified-final/backend.txt`（374 passed、81.69%）虽然通过，但发生在最后一次源码修复前，不作为最终代码全量证据。`verified-before`、`verified-after`、`verified-query-*`、`verified-response-before` 保留定位过程。数据库检查首版误把检查脚本自己的读事务计入活跃事务，原结果保存为 `database-inspection-self-transaction.json`；最终检查使用 autocommit，`database-after.json` 为有效结果。

## 页面复核步骤与边界

`browser-observations.json` 保存实际 CUA DOM 输出的消息、输入框和按钮摘录，并明确标注为摘录；操作用户为隔离测试账号。Chat 会话 #1133，Agent 会话 #1113（停止→同会话继续→导航）及 #1132（返回后新会话完成）。空输入时发送按钮禁用属于正常行为；Chat 返回后需要选择会话，选中历史会话后可继续输入。

停止只保留当前页面已收到的内容；未新增服务端部分回复持久化策略。Chat 被取消的未提交事务回滚，已完成并提交的回复能回看；Agent 已发布的运行/用户消息保留。传输断连终态仍为 stopped，显式取消仍为 cancelled；完成或 waiting_approval 不被迟到断连覆盖；done 后立即关闭 reader 的成功结果及审批订阅断开仅结束订阅由最终全量中的 DC-1 原有回归继续验证。

前端现存提示：**6 条 Hooks 依赖警告**（Profile、App、DocumentList 两条、Chat 两条）、build 大于 500KB chunk 提示；页面 Ant Design List 弃用提示。未为消除这些提示而修改依赖或放宽检查。

## 复现与清理

先按父目录 `environment.json` 新建、迁移专用隔离三库；以下命令不创建或迁移服务，执行前会检查容器身份、端口和运行状态。每次输出目录必须新建，日志采用独占创建。

```powershell
.\.venv\Scripts\python.exe docs/evidence/dc-2026-12-05/dc2/run_checks.py backend --output <新目录>
.\.venv\Scripts\python.exe docs/evidence/dc-2026-12-05/dc2/run_checks.py static --output <新目录>
.\.venv\Scripts\python.exe docs/evidence/dc-2026-12-05/dc2/run_checks.py eval --output <新目录>
.\.venv\Scripts\python.exe docs/evidence/dc-2026-12-05/dc2/run_checks.py frontend --output <新目录>
```

`ui_verified.py` 是隔离页面服务入口，`inspect_ui_state.py` 只读检查隔离状态。旧 `ui_smoke_*.ps1` 为历史启动配置，**不能拿来跑最终 pytest**。旧上游入口仅为提交钩子规范化 import，原字节另存 `ui_upstream.original.txt`；所有原始日志未改写。`evidence-index.json` 提供逐文件 SHA256、大小和结果行索引。

`cleanup.json`、`cleanup-final-before.json` 和 `cleanup-final-after.json` 记录清理前后 PID、端口与专用容器标签；目标进程、8000/3000/8766 监听端口和三个容器均已清理，其他容器未动。证据和历史目录保留。提交钩子首次因宿主注入的空 `GIT_CONFIG_VALUE_0` 在子进程丢失而失败，已从 pre-commit 原补丁完整恢复前端改动；仅在本地提交命令内设 `GIT_CONFIG_COUNT=0` 后正常运行全部适用钩子，未使用 `--no-verify` 或 SKIP。
