# Agent Phase 0 验收记录

日期为 2026-11-23。日程要求完成只读基线、接口核对和内部结构设计。计划末尾的执行顺序另要求启动 P0-1，前一轮已在工作树中加入初版。

## Agent 调用链和状态图

```mermaid
flowchart LR
    R[FastAPI Agent 路由] --> S[AgentService 校验会话并准备历史和检索范围]
    S --> G[非流式 LangGraph 或内置循环]
    S --> F[SSE 流式循环]
    G --> L[LLM 生成正文或工具调用]
    F --> L
    L -->|工具调用| T[execute_tool 校验参数并分发]
    T -->|附加同 ID 的 tool 消息| L
    L -->|正文或达到轮数上限| E[收尾并保存回复]
```

1. 路由从鉴权依赖取得用户。服务校验会话归属，保存用户消息，加载历史并排除当前消息以避免重复。指定知识库时，后端先校验访问权限并解析租户和文档范围，再检索资料、构造引用和版本化提示词。资料不足时可提前拒答。
2. 非流式进入 `run_agent`。LangGraph 使用 `call_llm_node → should_continue → execute_tool_node → call_llm_node`。图不可用或执行报错时走内置循环。模型返回的 assistant 工具调用由带对应 `tool_call_id` 的 tool 消息应答。
3. SSE 由 `AgentService._stream_events` 独立编排。LLM 层逐片转发正文，并按索引拼接工具调用的参数片段。服务收齐后执行工具，发送结果并继续调用模型。
4. 向量检索工具使用服务端解析的文档范围。缺少范围时返回不可用提示。会话及回复复用现有聊天表。失败分支的原有行为见下文。

`AgentState` 当前字段为 `messages`、`tool_calls`、`tool_results`、`iteration`、`max_iterations`、`session_id`、`user_id`、`knowledge_base_ids`、`document_ids`、`tenant_id`、`pg_db`。LangGraph 对 `messages` 和 `tool_results` 使用追加 reducer。内置循环的合并函数只显式追加 `messages`，多轮工具结果计数存在路径差异。状态来自内存，无 checkpointer。

## REST 契约

| 接口 | 鉴权和响应 |
| --- | --- |
| `POST /api/v1/agent/chat` | 登录。请求包含 `content`，可传 `session_id`、`system_prompt`、`knowledge_base_ids`、`model_name`。成功信封为 `code`、`message`、`data`。`data` 含 `reply`、`tool_calls`、`iterations`、`citations` |
| `POST /api/v1/agent/chat/stream` | 登录。同一请求结构，通过 `text/event-stream` 输出 |
| `GET /api/v1/agent/tools` | 登录。`enabled_only` 默认 true。信封内为工具数组 |
| `POST /api/v1/agent/tools` | 管理员。信封内为创建的工具 |
| `PUT /api/v1/agent/tools/{tool_id}/toggle` | 管理员。信封内为切换后的工具 |

非流式 `ToolCallInfo` 有 `name`、`arguments`、`result`、`tool_call_id`，当前服务将后两项填为空字符串。工具管理响应包含 `id`、`name`、`display_name`、`description`、`params_schema`、`enabled` 和 `created_at`。

## SSE 契约

| 事件 | JSON 数据与触发条件 |
| --- | --- |
| `session` | `session_id`，新建会话时 |
| `rag` | `context_length`、`citations`，检索得到上下文时 |
| `refusal` | `message`、`reason`，证据不足时 |
| `tool_call` | `name`、`arguments`，参数为 JSON 字符串 |
| `tool_result` | `name`、`result`，结果预览最多 200 字符 |
| `token` | `token`，文本片段或收尾总结 |
| `done` | `iterations`、`tool_calls_count`，常规收尾另带 `model`，错误或拒答的辅助收尾计数为零 |
| `error` | 一般含 `message`、`code`。无权访问或不存在的会话分支只发 `message` 并直接结束 |

收到 `done` 只能确认流已收尾。后续实现内部运行状态时，兼容既有事件名、字段和类型，客户端仍可依据前序事件区分失败和拒答。

## 动态工具与持久化

MySQL 的 `agent_tools` 保存名称、描述、参数 schema 和启用标记。服务读取已启用行并同步到进程内注册表。系统定义优先，数据库里的同名行无法覆盖系统 schema，禁用同名行也无法禁用内建工具。其他名字必须有代码注册的 executor 才能暴露给模型。当前生产注册表只有三个内建 executor，管理员新建行只增加管理侧元数据。启用结果为空或同步失败时，当前实现可能保留旧的动态注册表。已有审计服务用 SAVEPOINT 隔离业务审计失败，当前工具路径尚未接入逐次审计。

## 失败、重试和边界

- LLM 客户端默认超时 60 秒，项目重试层默认额外尝试两次，对连接异常和指定瞬时 HTTP 状态进行退避。符合条件且配置备用模型时可切换。SSE 仅在建立上游流时重试或切换，消费流时的异常由服务转成错误事件。
- 缺少最终回答时会尝试一次不带工具的总结，失败时使用兜底文案。非流式在最终规划轮跳过待办工具，SSE 仍可执行最后一轮的工具调用。引用不合格时，非流式可按配置重跑，SSE 发送错误并结束。
- 图失败可从初始状态重跑。外层非流式异常可能作为普通回答返回。SSE 可能在已发片段后失败，当前尚无统一终态或停止状态持久化。
- P0-1 初版在公共 `execute_tool` 解析 JSON 后，按系统或动态 schema 子集检查对象、必填字段、类型、未知字段、长度和范围。现有文本返回由两条路径继续消费，参数失败使用带 `error_type=invalid_arguments` 的 JSON 文本。页大小为 1 到 20，计算表达式最长 1000 字符。动态 schema 方言、非法 schema、更多类型边界和调用路径覆盖留待 11 月 24 日验收。
- 后续风险与工作入口包括工具超时和输出限制、外部搜索请求约束、预算与重复调用、工具结果信任边界、状态收敛、权限与工具审计。同一会话并发和中断恢复属于后续计划。

## 内部结构设计

| 类型 | 职责 |
| --- | --- |
| `ToolExecutionResult` | `status`、`tool_name`、`tool_call_id`、`result`、`error_type`、`error_message`、`retryable`、`duration_ms`、`truncated` |
| `AgentRunStatus` | `pending`、`running`、`waiting_approval`、`completed`、`failed`、`stopped`、`cancelled` |
| `AgentRunResult` | 终态、回答、工具结果列表、迭代次数、耗时和 token／成本 |
| `ToolErrorType` | 工具错误分类，区分参数错误、策略拦截、超时、上游、权限及执行错误 |
| `ToolCallTrace` | 运行与调用 ID、工具名、参数哈希、状态、耗时及扩展元数据 |
| `BudgetState` | 累计模型与工具调用、耗时、token、工具结果字符数及成本 |

类型定义在 `app/agent/contracts.py`。本日成果是接口设计。实际状态字段、审计和持久化接入由相应阶段实现。调用层迁移到结构化结果时，需要在外部边界保留既有 REST 和 SSE 形状。

## 交付文件与验证

使用项目 `.venv` 中的 Python 3.13.5、pytest 9.2.0、ruff 0.17.4 和 mypy 2.4.1，从 `backend` 运行。改动前基线在临时副本重建，仅撤去上一轮新增的契约、工具校验和四个测试，保留当时已存在的租户透传及其他工作树修改。

| 命令 | 改动前重建基线 | 当前工作树 |
| --- | --- | --- |
| `ruff check .` | 通过 | 通过 |
| `python -m mypy app` | 通过，91 个源文件 | 通过，92 个源文件 |
| `python -m pytest --cov=app` | 232 通过，覆盖率 72.98% | 236 通过，覆盖率 73.60% |

两次测试均无失败或跳过，覆盖率提高 0.62 个百分点，超过仓库 65% 门槛。当前新增用例覆盖 JSON 顶层非对象、未知字段、必填缺失、超过页大小上限和正常计算。上一轮使用默认 Anaconda 环境时的工具结果保留为环境诊断，最终验收以项目虚拟环境为准。

- Phase 0 复核记录为本文件。上一轮包括 `backend/app/agent/contracts.py`、包导出 `backend/app/agent/__init__.py`，以及 P0-1 初版 `backend/app/agent/tools.py`、`backend/tests/test_agent_tool_validation.py`。
- 本日数据库表、Alembic migration 和 AgentState 字段变更数量均为零。调用链变更位于前一轮启动的校验入口，LangGraph 和 SSE 编排本身沿用现状。
- Agent 任务级评测安排在后续阶段。本次验证使用代码检查、测试和语句覆盖率，暂无 Agent 任务成功率等评测结果。

## 岗位知识与面试

- Function Calling 是模型与应用之间的消息协议。模型提出工具名和参数，应用执行并用调用 ID 回填结果。面试中可以从“谁决定调用、谁执行、如何匹配结果”三步回答。
- SSE 是服务端持续推送事件的协议。面试问“收到 `done` 能否判定成功”时，可以用当前错误分支的 `error → done` 解释传输结束和业务状态的区别。
- 质量基线用同一工具链比较变更前后的测试与覆盖率。面试问“新增测试够不够”时，可以区分语句覆盖率、边界断言以及真实上游质量评测。

## 下一阶段入口

11 月 24 日验收 P0-1 的参数校验与结构化错误，优先补全类型、边界和动态定义的失败行为，并用同一工具链重跑门禁。11 月 25 日才进入工具超时、外部搜索约束和结果大小限制。
