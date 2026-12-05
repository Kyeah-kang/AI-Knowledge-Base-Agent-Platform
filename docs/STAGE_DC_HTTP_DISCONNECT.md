# DC：真实 HTTP 断连与资源释放

## 当前状态

- DC-0 阶段 1 基线已提交：`6b10e9c`。
- DC-1 专项实现与真实 HTTP 复现回归已通过；提交前全量验收和页面验证仍待 DC-2。
- 每个工作包单独提交到本地分支 `fix/http-disconnect-lifecycle`，不 push。

## DC-1 结论

修改前断连单测 15 failed / 2 passed，发现 suspended SSE body iterator、依赖及 Service 内层生成器和 OpenAI SDK stream 缺少显式关闭；取消期间 rollback、终态写入和锁释放也可能被继续取消。实施显式响应/生成器/上游流关闭，并在 DB/Agent cleanup 内 shield。未修改 API/SSE wire shape、数据库 schema、依赖或 Agent 循环。

修改后：生命周期单测/历史资源退出回归 18 passed；真实 TCP/Uvicorn、本机 OpenAI-compatible SSE、真实认证及隔离 MySQL/PG/Redis HTTP 8 passed。覆盖首 token 前、部分 token、done 附近、工具执行中断；做了 50 次断连及 10 路并发正常/断连混合。MySQL/PG 借出连接回到零，Agent `stopped` 状态及 Redis 会话锁释放通过，后续正常流成功。Ruff、mypy 104 源文件、配置契约均通过。

完整环境和逐条原始日志见 [DC-0/DC-1 证据](evidence/dc-2026-12-05/README.md)。

## 归因边界与下一步

历史 2026-12-04 页面告警未附 request_id。DC-1 已证明原 HTTP/SSE 生命周期确有可复现关闭缺口，并在隔离实测中修复；日志不再出现告警。但缺少历史请求关联，不能断言历史那条具体告警必由该缺口产生。DC-2 需再跑隔离后端全量/固定 Agent eval/前端全部门禁，执行页面停止、导航、停止后再发送和正常历史记录 smoke，核对 README、TRACKER、架构及当前状态，随后单独本地提交。
