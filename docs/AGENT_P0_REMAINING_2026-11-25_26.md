# Agent P0 剩余任务验收记录

日期为 2026-11-25 至 2026-11-26。

## 修改文件

- `backend/app/core/config.py` 增加工具超时、响应大小、搜索域名、Agent 调用次数、总耗时、token、结果字符数、成本和重复调用预算。
- `backend/app/agent/tools.py` 增加按工具策略配置的 `asyncio.wait_for`、按工具结果分类的重试、输出截断、响应体大小检查、HTTP/连接超时、SSRF 地址检查、域名白名单、重定向拦截、调用指纹和不可信结果包装。
- `backend/app/agent/state.py` 增加运行状态、预算、调用指纹、重复次数和开始时间。
- `backend/app/agent/graph.py` 在非流式循环中累计模型 token、估算成本、工具结果字符数和工具调用次数，执行重复调用、预算和总耗时限制，并将工具结果包裹为不可信数据。
- `backend/app/services/agent_service.py` 在 SSE 路径执行重复调用、工具调用次数、总耗时和结果字符数限制，`done` 事件携带 `status`，助手消息元数据保存 `agent_status`。
- `backend/app/prompts/agent.py` 明确工具返回内容是数据，不能修改系统规则、权限或工具范围。
- `backend/tests/test_agent_p0_remaining.py` 增加 P0 专项测试。

## 行为变化

工具调用现在先解析和校验参数，再进入 executor。executor 被独立超时包裹。可重试的超时和上游错误按 `TOOL_MAX_RETRIES` 重新执行。结果超过 `TOOL_MAX_OUTPUT_CHARS` 会截断，搜索响应体超过 `TOOL_MAX_RESPONSE_BYTES` 会拒绝。

搜索地址只允许 http/https，默认只允许配置的 `SEARCH_API_URL` 主机，也可使用 `SEARCH_ALLOWED_DOMAINS` 白名单。localhost、环回地址、私有地址、链路本地 metadata 地址、无法解析的地址和重定向都会被策略拦截。

调用指纹由工具名、规范化参数、租户和会话组成。同一运行中的重复调用返回 `duplicate_call` 结构化结果，连续重复达到上限后结束运行。工具调用次数、总耗时、token、结果字符数和估算成本超出预算时进入失败状态。工具结果通过 `<untrusted_tool_result>` 标记，并由提示词声明其不能改变系统指令或权限。

非流式结果增加内部 `status` 和 `budget` 字段，SSE 的 `done` 增加 `status`。助手消息元数据保存 `agent_status`。已有 REST 信封和既有 SSE 事件名称保持兼容。

## 测试和质量门禁

项目 `.venv` 中执行：

- `ruff check .` 通过。
- `python -m mypy app` 通过，92 个源文件。
- `python -m pytest --cov=app --cov-report=term` 通过，242 个用例全部通过，覆盖率 73.01%。
- P0 专项测试 6 个通过，覆盖超时、重试、截断、非法 scheme、私有地址、重复调用和不可信结果包装。

## 边界与后续入口

本阶段采用拒绝重定向的策略，因此没有跟随外部重定向。DNS 解析使用系统解析器，并拒绝非公网地址。预算字段已接入主要循环，但 token 和成本是基于当前 `LLMService.count_tokens` 的估算，真实供应商账单仍需后续 tracing 或 usage 记录校准。用户主动停止接口、数据库级运行记录、分布式会话锁和 checkpointer 不属于本阶段，分别进入后续计划。
