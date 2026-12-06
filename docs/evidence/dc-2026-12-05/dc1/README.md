# DC-1：断连资源释放复现与回归

日期：2026-12-05（Asia/Shanghai）。代码基线：`6b10e9c`。专用 MySQL/PG/Redis 实例及版本见父级 `environment.json`。

## 定位

- 修改前 `before-unit.txt`：17 个单元场景中 15 fail、2 pass。暂停中的响应 body iterator 未在 ASGI 2.3 disconnect 或 ASGI 2.4 send `OSError` 后关闭；两种 LLM 上游流在正常结束、异常、取消和提前关闭时都缺少显式 close。
- `get_db()` 用异步 for 转发 `get_mysql_db()`，外层生成器被关闭时不关闭仍悬挂的子生成器。
- Agent 正在取消 scope 下执行 rollback、终态 commit 和 Redis 会话锁释放时，清理 await 可能被同一个取消再次打断。
- 测试所构造的 50 次断连一度全部复用同一用户，命中真实的每用户 30 次/分钟认证限流。压测改为在 10 个隔离用户间轮换，不改变产品限流策略。

## 修复

1. `get_db` 保留原 public dependency 名称，直接指向 MySQL yield dependency，移除 async-generator 转发。
2. 新的 `ClosingStreamingResponse` 在发送成功、disconnect 和发送异常时关闭响应迭代器；Chat/Agent 路由和 ChatService 再以 `aclosing` 明确关闭各自持有的下一层流。
3. `LLMService` 对 OpenAI `AsyncStream` 使用其异步上下文管理器；兼容的异步流替身也显式 close。
4. MySQL、PG 依赖在异常/取消后 shield rollback 与 close；Agent 收尾、watcher 汇合和会话锁释放在 shield 区域完成，并保留 stopped/cancelled/failed 语义。
5. 审批事件流使用同一响应关闭封装；订阅断开不会改变审批决定。

未新增 API、业务表、迁移、依赖或 Agent 循环；上游和 DB 都是测试控制的真实网络/隔离服务。

## DC-1 实测

- `before-unit.txt`：修改前证据，15 fail / 2 pass。
- `after-unit.txt`、`unit.txt`、`lifecycle-unit.txt`：18 passed；包含 DB 正常、业务异常、取消、aclose、ASGI 2.3/2.4 send failure、两个 LLM stream 的 normal/error/cancel/close、Agent 清理取消以及审批订阅断开。
- `http.txt`：真实 Uvicorn TCP + 实际认证/数据库 + 本机 OpenAI-compatible SSE 上游，**8 passed**；包含 Chat/Agent 首 token 前断开、部分输出断开、完成帧关闭、工具执行中断、连续 50 次断连、10 路并发正常/断连混合，以及后续成功请求。
- 每个网络用例均在 `gc.collect()` 或引擎 dispose 前检查 MySQL/PG 连接池借出数回到零；Agent 断连检查 `stopped` 终态及 Redis 会话锁释放。捕获日志未见 non-checked-in、未取回任务异常。
- Ruff、mypy（104 source files）、配置契约检查通过。完整 suite 与页面 smoke 属 DC-2，当前尚未执行。

连续断连的脚本命令（从 `backend/` 执行，所有 `*_HOST/PORT/DATABASE` 必须指向本目录专用隔离实例）：

```powershell
..\.venv\Scripts\python.exe -m pytest tests/test_dc_http.py -m integration -q --tb=short
```

测试明确使用随机绑定的本机 HTTP 端口及短生命周期 SSE 替身服务，不调用付费模型。`before-unit.txt` 中的故意失败是修改前证据；第一次压力构造的 429 因用户限流导致，用户池化修正后最终 HTTP 证据全绿。

## 边界

历史 2026-12-04 UI 告警没有 request_id；本次从真实 HTTP 到数据库与模型流成功复现并修复了资源所有权缺口，受控断连下未再次出现告警，但仍不能证明那一条历史告警由相同链路触发。DC-2 仍要全量回归、页面停止/导航/历史记录 smoke 并同步最终状态。
