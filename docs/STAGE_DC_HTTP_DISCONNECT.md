# DC：真实 HTTP 断连与资源释放

## 当前状态

- DC-0 阶段 1 基线已提交：`6b10e9c`。
- DC-1 `6bfe98e`、后端修复 `1f9bffe`、前端修复 `a55d44d` 为接手前提交；本轮重复取消修复已提交 `937aa5d`。
- **DC-2 收尾未通过验收**：最新 HTTP 12 passed（11 TCP + 1 ASGI）、生命周期 24 passed；Ruff/mypy/配置契约/固定回复 eval 通过。两次独占后端全量都在既有文档崩溃恢复用例的 30 秒子进程超时失败；页面复核后来在隔离应用内浏览器完成，Edge 捕获失败记录仍保留。
- 当前代码参考 `937aa5d`；统一状态见 [PROJECT_CLOSURE](PROJECT_CLOSURE.md)，证据见 [DC-2 记录](evidence/dc-2026-12-05/dc2/README.md)。路线 B–E 未整体完成。
- 每个工作包单独提交到本地分支 `fix/http-disconnect-lifecycle`，不 push。

## DC-1 结论

修改前断连单测 15 failed / 2 passed，发现 suspended SSE body iterator、依赖及 Service 内层生成器和 OpenAI SDK stream 缺少显式关闭；取消期间 rollback、终态写入和锁释放也可能被继续取消。实施显式响应/生成器/上游流关闭，并在 DB/Agent cleanup 内 shield。未修改 API/SSE wire shape、数据库 schema、依赖或 Agent 循环。

修改后：生命周期单测/历史资源退出回归 18 passed；真实 TCP/Uvicorn、本机 OpenAI-compatible SSE、真实认证及隔离 MySQL/PG/Redis HTTP 8 passed。覆盖首 token 前、部分 token、done 附近、工具执行中断；做了 50 次断连及 10 路并发正常/断连混合。MySQL/PG 借出连接回到零，Agent `stopped` 状态及 Redis 会话锁释放通过，后续正常流成功。Ruff、mypy 104 源文件、配置契约均通过。

完整环境和逐条原始日志见 [DC-0/DC-1 证据](evidence/dc-2026-12-05/README.md)。

## DC-2 补充缺陷与最终验收

交接全量的 10 个失败来自 UI 配置进入 pytest：禁用长任务、LLM 重试为 0。相同两项配置重现相同 10 fail；正确配置下相关 26 项通过。原 `backend-final.txt` 360 passed / 10 failed / 77.27% 仍只作失败记录。本轮没有把这些历史失败和当前后端全量结果混淆。

页面受控复验显示，旧 BaseHTTPMiddleware 取消堆栈、纯 ASGI 改造后仍发生的查询取消错误不能混为一次修复结论。新发现的重复取消缺陷在固定 HTTP 时序下对照 a55d44d 复现终态 running；937aa5d 修复后同用例通过并写为 stopped。最新 `verified-http-final/http.txt` 为 12 passed（11 TCP + 1 ASGI），生命周期为 24 passed。断连不自动重发；Chat/Agent 事务回滚和终态清理边界保持。

Ruff、mypy 104 文件、132 字段配置契约及固定回复 Agent 13/13（judge disabled）通过。两次 937aa5d 独占后端全量分别为 378 passed / 1 failed / 1 deselected / 82.00% 与 378 passed / 1 failed / 1 deselected / 82.28%；唯一失败均为 `test_process_exit_between_commits_is_recovered_without_duplicate_chunks` 的子进程 30 秒超时。单独复跑该测试通过，29.14 秒，接近既有时限。未增大超时、过滤测试或降低覆盖门槛。前端历史 42 项测试、lint/build exit 0，37 个源码哈希未变；保留 6 条 Hooks 警告与 bundle 提示。

先前 `verified-ui-final` 的页面证据覆盖 Chat/Agent 停止、导航、再发送和历史回看，8 个模型请求各一次且关闭；它早于 937aa5d。最新代码的 `verified-ui-overlap-fixed-final` 通过隔离应用内浏览器复核了 Chat 部分输出停止、停止后再发送完成、Agent 部分输出停止、Agent 导航后返回和 Chat 历史回看；首次诊断提示的 Chat 请求有一次重试，最终上游与数据库状态均保留。Edge 状态捕获两次失败的 `ui-attempt.json` 与首次页面尝试日志保留；本轮未获取 HAR/Network 导出。

## 保留边界

断连不自动重发，不增加服务端部分回复持久化策略；已提交操作保留，中断的未提交事务回滚。传输断连仍为 stopped，显式取消仍为 cancelled；迟到断连不能覆盖 completed/waiting_approval；成功结束帧后立即关闭 reader 的结果仍保留；审批订阅断开不替用户处理审批。相关既有回归均在最终全量执行。

历史 2026-12-04 页面告警未附 request_id，仍不能断言与此次受控缺陷来自同一触发点。由于后端全量门禁未通过，当前不能宣称 DC-2 专项验收完成；页面复核已完成但不替代全量门禁。路线 B–E、真实模型质量、生产部署与业务性能仍不在本次验收结论内。
