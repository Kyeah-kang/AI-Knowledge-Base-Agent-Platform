# 架构设计文档 — 企业级 AI 知识库 Agent 平台

> 配套文档：[差距审计](GAP_ANALYSIS.md) · [企业级复核](ENTERPRISE_GAP_REVIEW.md) · [根 README](../README.md) · [学习课程](CURRICULUM.md) · [面试题库](INTERVIEW.md)
> 2026-12-05 当前增量：DC-2 的真实 HTTP、生命周期、页面复核和后端全量已完成；最终全量为 379 passed、1 deselected、0 skipped，覆盖率 81.87%。验收入口自动执行双库迁移并检查隔离 schema；修复参考代码 `937aa5d`。统一状态见 [PROJECT_CLOSURE](PROJECT_CLOSURE.md)，不代表路线 B–E 整体验收完成。以下有日期的架构快照保留为历史。
> **⚠️ 状态声明（2026-12-01，以 `backend/app/` 代码为准核验）**：本文是 2026-10-28 前的架构快照。此后经 B1–B6 批次 + Agent P0/P1/P2 三轮专项，原 35 个 GAP 已全部关闭，并新增租户与 ACL、操作审计、HITL 审批、LangGraph 检查点加密持久化、后台任务 Worker、混合检索（RRF + CrossEncoder 重排 + 父子切片）、引用编号与校验、软删除恢复、结构化日志/指标/真实探活、双库 Alembic 迁移等能力。**当前状态统一以 [PROJECT_CLOSURE.md](PROJECT_CLOSURE.md) 为准；README 提供功能与运行入口**；本文 §4/§5/§6/§7/§10/§12/§14 中"已知偏差/问题/GAP/API 数量"等表述多数已过时，相关条目已在下方就地标注【已修复】或改写为当前状态。

---

## 1. 文档目的

回答四个问题：

1. 系统由哪些部分组成，部署在哪里，依赖谁？
2. 后端为什么分这几层，每层能做什么、不能做什么？
3. 一条请求从浏览器到数据库/大模型，中间经过了谁？
4. 关键设计为什么这么选，代价是什么，下一步怎么演进？

适用读者：项目作者（学习/面试）、接手维护的工程师、做代码 Review 的面试官。

---

## 2. 系统上下文

```
┌─────────────┐        HTTPS/SSE        ┌──────────────────────────────┐
│  浏览器      │ ◄─────────────────────► │  React SPA（Vite + AntD）     │
│  用户/管理员 │                         │  :3000 / :5173（开发）        │
└─────────────┘                         └──────────────┬───────────────┘
                                                       │ REST + SSE
                                                       ▼
                                        ┌──────────────────────────────┐
                                        │  FastAPI 应用（uvicorn）      │
                                        │  :8000 /api/v1                │
                                        └───┬──────────┬──────────┬────┘
                                            │          │          │
                          ┌─────────────────┘          │          └─────────────────┐
                          ▼                            ▼                            ▼
                 ┌────────────────┐          ┌──────────────────┐          ┌────────────────┐
                 │ MySQL 8.2      │          │ PostgreSQL 16    │          │ Redis 7        │
                 │ 业务数据        │          │ + pgvector 0.8.3 │          │ 缓存/限流       │
                 └────────────────┘          └──────────────────┘          └────────────────┘
                          │                            │
                          └──────────────┬─────────────┘
                                         ▼
                          ┌────────────────────────────────┐
                          │ 外部 AI 服务                    │
                          │ DeepSeek（chat, OpenAI 兼容）   │
                          │ SiliconFlow（bge-m3, 1024 维）  │
                          └────────────────────────────────┘
```

**边界说明**

- 浏览器只访问前端（nginx）；本地开发走 Vite `:3000`。生产由 `frontend`(nginx) 作为唯一对外端口 `:80`，同源反代 `/api` → backend，因此**生产不需要 CORS**。
- 后端同时连两个数据库：MySQL 存业务，PG 存切片与向量；Redis 做缓存/限流/refresh 令牌/登录锁定。
- LLM 与 Embedding 都是 OpenAI 兼容 HTTP API，通过 `AsyncOpenAI` 调用；**reranker 为本地 CrossEncoder**（sentence-transformers），不走外部 API。
- 后台任务用**进程内租约 Worker**（`services/agent_task_worker.py`，随应用 lifespan 启动），无独立消息队列；无对象存储；向量库用 pgvector，不引独立向量服务。

---

## 3. 运行时拓扑（当前真实形态）

两种形态，行为一致：

| 组件 | 本地开发 | docker-compose（一键起全栈） |
|---|---|---|
| 前端 | Vite `:5173`（`npm run dev`） | `frontend`(nginx) 对外 `:80`，同源反代 `/api` |
| 后端 | `uvicorn app.main:app` `:8000` | `backend` 容器（uvicorn），仅内网 |
| MySQL | 本机服务 `:3306` | `mysql:8.2` 容器 |
| PostgreSQL | 本机/容器 `:5432`（pgvector 0.8.3） | `pgvector/pgvector:pg16` 容器 |
| Redis | 本机/容器 `:6379` | `redis:7-alpine` 容器 |
| LLM | 公网 DeepSeek（`deepseek-flash`） | 同左，或私有化端点 |
| Embedding | 公网 SiliconFlow（`bge-m3`，1024 维） | 同左，或私有化端点 |

> 向量链路现状（2026-12-01）：ORM `embedding` 为 `Vector(1024)`，启动探测 DB 列维度；存量切片可用 `scripts/backfill_embeddings.py` 回填。GAP-001/002 已关闭。

---

## 4. 后端分层与依赖规则

```
┌──────────────────────────────────────────────────────────────┐
│ routers/        HTTP 入口：解析参数、鉴权、调用 service、包装响应 │
├──────────────────────────────────────────────────────────────┤
│ services/       业务编排：事务边界、权限、RAG/Agent/LLM 调用      │
├──────────────────────────────────────────────────────────────┤
│ repositories/   数据访问：SQL/ORM、分页、过滤、向量查询           │
├──────────────────────────────────────────────────────────────┤
│ models/         ORM 表映射（MySQLBase / PostgreSQLBase）        │
└──────────────────────────────────────────────────────────────┘
      ▲ 依赖方向单向：routers → services → repositories → models
      │
core/        配置、异常、安全、限流、缓存、依赖注入（横切）
database/    引擎、会话工厂、pgvector 注册
schemas/     Pydantic 请求/响应契约
rag/         解析、切片、embedding、向量存储、检索
agent/       LangGraph 状态/图/工具
utils/       时间等小工具
```

**规则**

1. `routers` 不直接写 SQL，不直接 `commit`；只做 HTTP 语义。
2. `services` 不依赖 FastAPI 的 `Request`；通过构造参数拿 `AsyncSession`。
3. `repositories` 不抛业务异常（`AppException` 由 service 抛）。
4. `models` 不写业务逻辑；关系只做 ORM 映射。
5. `schemas` 不依赖 ORM；用 `from_attributes=True` 从 ORM 转换。
6. `core` 可被任意层依赖，但不能反向依赖 `services`。
7. `rag`/`agent` 是领域组件，可被 service 组合，不直接依赖 router。

**当前已知偏差（2026-12-01 以代码核验，非历史 GAP）**

- `agent/tools.py` 直接 `import settings` 和 `Retriever`，属于领域组件跨层引用（可接受但需注意循环依赖）。
- `agent/graph.py:44` 反向 `from app.services.llm_service import LLMService`，违反本规则第 7 条（rag/agent 不直接依赖上层 service）。属可接受的技术债，但需记录。
- `agent_service.py` 非流式路径已改调 `run_agent()`；**流式路径保留一份手写循环**（SSE 需逐 token `yield`，与 LangGraph 内部循环无法直接共用），`_run_manual_loop` 留作 LangGraph 不可用兜底。三者职责不同，属有意保留而非重复实现。

---

## 5. 模块清单

### 5.1 入口与基础设施

| 文件 | 职责 |
|---|---|
| `backend/app/main.py` | FastAPI 实例、lifespan（启动 Worker + 审批清扫）、CORS、限流中间件、请求上下文中间件、异常注册、路由注册、`/health` 真实探活、`/metrics` |
| `backend/app/core/config.py` | `pydantic-settings` 单例，绝对路径 `backend/.env`；DB/JWT/LLM/Embedding/检索/限流/成本/Agent/连接池 |
| `backend/app/core/exceptions.py` | `AppException` + 4 类全局处理器 + `RetrievalError` |
| `backend/app/core/security.py` | bcrypt 哈希、JWT 签发/校验（access/refresh、`type` 防混用、两类 token 均带 `jti`） |
| `backend/app/core/token_store.py` | Redis 保存 access 吊销状态、refresh `jti` 轮换与吊销；access 检查 fail-closed、refresh 沿用 fail-open |
| `backend/app/core/deps.py` | `get_db` / `get_vector_db` 统一出口；PG 不可用时下游显式报错而非静默 |
| `backend/app/core/rate_limiter.py` | Redis **双窗口加权滑窗** + 中间件（全局/IP）+ 用户级检查 |
| `backend/app/core/cache.py` | LLM 响应缓存、文档切片缓存、通用 `@cached` |
| `backend/app/core/redis_client.py` | 懒加载连接、心跳、常用操作、不可用降级 + 重连冷却 |
| `backend/app/core/retry.py` | LLM/Embedding/Rerank/Tool 统一超时重试（仅超时/429/5xx） |
| `backend/app/core/logging.py` | 结构化日志（Text/JSON）、request_id 注入、轮转、SQL 脱敏 |
| `backend/app/core/metrics.py` | 进程内计数/耗时 + 派生失败率 + `prometheus_text()` |
| `backend/app/core/health.py` | MySQL/PG/Redis 并行探活，硬/软依赖分级 |
| `backend/app/core/middleware.py` | 纯 ASGI：`X-Request-ID` 透传/回写、访问日志 |
| `backend/app/core/request_context.py` | `ContextVar` 存 request_id / client_ip |
| `backend/app/database/base.py` | `MySQLBase` / `PostgreSQLBase` 两个 DeclarativeBase |
| `backend/app/database/session.py` | 两个 async engine + sessionmaker + 依赖生成器；pgvector 依赖检查（不注册 asyncpg codec） |

### 5.2 数据模型

| 模型 | 库 | 关键字段/关系 |
|---|---|---|
| `User` | MySQL | `username` 唯一、`hashed_password`、`is_active`、`is_admin`；1-N KB/会话/租户成员 |
| `Tenant` / `TenantMembership` | MySQL | 租户与成员关系；`role`、`is_active`；唯一约束 (tenant_id, user_id) |
| `KnowledgeBase` | MySQL | `name`、`description`、`category`、`owner_id`、`tenant_id`、`access_scope`、`deleted_at`（软删除） |
| `Document` | MySQL | `knowledge_base_id` FK、`filename`、`file_type`、`file_size`、`file_path`、`status`、`chunk_count`、`file_hash`、`error_message`、`parse_error_code`、`parse_warnings`、`parser_version`、`tenant_id`、`access_scope`、`document_version`、`deleted_at` |
| `DocumentChunk` | PostgreSQL | `document_id`（无 FK）、`chunk_index`、`content`、`embedding(Vector 1024)`、`content_tsv`、`extra_meta`、`parent_id`、`chunk_level`、`token_count`、`tenant_id`、`knowledge_base_id`、`page_no`、`section_path`、`chunk_type`、`access_scope`、`document_version`、`is_active`；HNSW + GIN(tsv) + GIN(trgm) 索引 |
| `ChatSession` | MySQL | `user_id` FK、`title`、`model_name`、`updated_at`；1-N 消息，cascade |
| `ChatMessage` | MySQL | `session_id` FK cascade、`role`、`content`、`extra_meta`（含 citations） |
| `AgentTool` | MySQL | `name` 唯一、`display_name`、`description`、`params_schema`、`enabled`、`version`、`executor_name`、`risk_level`、`timeout_ms`、`max_output_chars`、`requires_confirmation`、`allowed_roles`、`allowed_scopes`、`idempotent`、`retry_policy`、`schema_history`、`schema_version`、`disabled_at` |
| `AgentRun` | MySQL | `run_id`、`tenant_id`、`user_id`、`session_id`、`request_id`、`status`、`task_type`、`task_payload`（加密）、`resume_payload`（加密）、`lease_owner`、`lease_version`、`lease_expires_at`、`cancel_requested_at`、`prompt_tokens`、`completion_tokens`、`tool_result_chars`、`estimated_cost`、`failure_type`、`metadata_json`、`expires_at` |
| `AgentCheckpoint` / `AgentCheckpointWrite` | MySQL | LangGraph 检查点与 pending writes（Fernet 加密） |
| `AgentToolCall` / `AgentApproval` | MySQL | 工具调用审计轨迹；审批（`status`/`expires_at`/`continuation` 加密/`arguments_hash`/`approver_id`） |
| `AuditLog` | MySQL | `action`、`user_id`、`resource_type`、`resource_id`、`detail`、`ip`、`request_id` |
| `Feedback` | MySQL | 用户对回答的赞/踩/纠错，关联消息 |

**双库边界**：`Document` 在 MySQL，`DocumentChunk` 在 PG；跨库无法建 FK，一致性靠应用层（删除时**先软删 PG 再软删 MySQL**，PG 不可用则拒绝删除；孤儿由 `scripts/cleanup_orphan_chunks.py` 清扫）。GAP-015 已关闭。

### 5.3 业务服务

| 文件 | 职责 | 关键方法 |
|---|---|---|
| `services/auth_service.py` | 注册/登录/刷新/登出；密码哈希；签发 token；登录锁定 | `register`、`login`、`refresh_token`、`logout` |
| `services/user_service.py` | 个人资料、用户列表、启用/禁用 | `get_profile`、`update_profile`、`get_user_list`、`toggle_user_status` |
| `services/knowledge_base_service.py` | KB CRUD + 文档数（批量统计） | `create`、`list_by_user`、`get_detail`、`update`、`delete` |
| `services/document_service.py` | 上传→解析→切片→PG→embedding→状态机；去重；软删除 | `upload`、`list_by_knowledge_base`、`get_detail`、`delete` |
| `services/chat_service.py` | 会话 CRUD、消息、RAG 注入、引用、非流式/SSE | `send_message`、`send_message_stream`、`_retrieve_rag_context` |
| `services/agent_service.py` | 工具同步、Agent 非流式/流式、RAG 融合、审批续跑、任务取消 | `chat`、`chat_stream`、`list_tools`、`toggle_tool`、`resume_run` |
| `services/agent_run_service.py` | run 生命周期、审批（TTL/续跑）、脱敏、工具调用审计、成本统计 | `start_run`、`require_approval`、`decide_approval`、`finish_run` |
| `services/agent_task_worker.py` | 进程内租约 Worker：领取/续约/超时/并发 | `run`、`claim`、`renew` |
| `services/document_task_worker.py` | 文档异步处理 Worker：领取 pending/回收过期/调 `_process_document` | `run`、`_worker`、`_execute` |
| `services/agent_lock_service.py` | 同会话并发 Agent 锁（冲突返回 409） | `acquire`、`release` |
| `services/audit_service.py` | 审计日志写入（SAVEPOINT，失败不拖垮业务） | `record` |
| `services/feedback_service.py` | 反馈提交/查询/汇总 | `create`、`list_mine`、`summary` |
| `services/stats_service.py` | Dashboard 聚合统计 | `overview` |
| `services/message_context.py` | chat/agent 共用上下文装配 + token 预算裁剪 | `load_history` |
| `services/llm_service.py` | OpenAI 兼容调用、主备切换、token 估算、真流式工具调用 | `chat`、`chat_with_tools`、`chat_with_tools_stream`、`build_messages` |

### 5.4 RAG 组件

| 文件 | 职责 | 关键点（2026-12-01 代码状态） |
|---|---|---|
| `rag/document_parser.py` | PDF/DOCX/MD/TXT/HTML → 结构化块 | 注册表模式；PDF 页码/章节写入 metadata 不再混入正文；支持 OCR 与表格转 Markdown；**HTML 仍按纯文本读、未去标签**（`document_parser.py:328`，已知小缺陷） |
| `rag/text_splitter.py` | 递归/父子切片 | 优先 `from langchain_text_splitters import RecursiveCharacterTextSplitter`，旧路径仅兜底；新增 token 预算切片与 `split_parent_child_blocks()` 父子切片 |
| `rag/embeddings.py` | 单条/批量 embedding | 未配置 key 时不可用；按 `EMBEDDING_BATCH_SIZE`(默认 32) 分批+逐批重试+原位回填；**写库前 `_check_dimension()` 校验维度** |
| `rag/vector_store.py` | 向量写入/相似度/关键词/父块封装 | 除 `similarity_search`/`store_embeddings` 外，新增 `keyword_search`、`score_candidates`、`get_chunks_by_ids`（父块回溯） |
| `rag/retriever.py` | embed→检索→融合→重排→裁决 | `retrieve_contract()` 支持 dense/keyword/**hybrid** 三模式；阈值 0.55 + 最小证据/分数间隔裁决；失败抛 `RetrievalError`，只有"成功但无证据"才返回 `""` |
| `rag/rrf.py` | RRF 融合 | dense 与 keyword 排名融合（`RRF_K=60`） |
| `rag/reranker.py` | CrossEncoder 重排 | 本地 `BAAI/bge-reranker-v2-m3`（sentence-transformers），懒加载 + **进程级单例**（`get_reranker()`，避免每请求重载 2.2GB 权重）；不依赖外部 API；加载失败进入 300s 冷却并降级 RRF |
| `rag/citations.py` | 引用编号与校验 | `number_citations` / `validate_citations` / `citations_for_prompt`，配合 `CITATION_MAX_RETRIES` |
| `rag/contracts.py` | 检索结果契约 | `RetrievalResult`（has_evidence / rejection_reason / phase_ms 等） |

### 5.5 Agent 组件

| 文件 | 职责 | 关键点（2026-12-01 代码状态） |
|---|---|---|
| `agent/state.py` | `AgentState` TypedDict | 自定义 reducer `merge_messages`/`merge_tool_results`（支持审批续跑替换同 tool_call_id）；新增 tenant_id/document_ids/budget/tool_policies/citations 等字段 |
| `agent/graph.py` | LangGraph 图节点/条件边/编译/兜底 | 默认图（无 runtime/checkpointer）**缓存复用**，不再每请求 compile；带 runtime 的持久任务图仍每次构建（频率低）；降级丢消息已修（`_merge_state` 追加语义 + `_close_pending_tool_calls` 补齐悬空调用） |
| `agent/tools.py` | 内建工具 + 工具治理 | 3 个内建工具；另有执行器白名单、无 executor 的动态工具不暴露给 LLM、JSON Schema 自校验、风险/角色/scope/审批门控、超时+重试+输出截断、只读工具并行、`<untrusted_tool_result>` 防注入、调用指纹去重、web_search SSRF 防护（域名/内网地址拦截） |
| `agent/checkpoint.py` | LangGraph 检查点持久化 | `MySQLCheckpointSaver`：Fernet/MultiFernet 加密、全量实现 `aget_tuple/aput/aput_writes/alist/adelete_thread`、每步校验租约 `_assert_lease`、工具步幂等缓存 `execute_step` |

### 5.6 前端

| 文件/目录 | 职责 |
|---|---|
| `src/App.tsx` | 路由表、公开/受保护/管理员路由 |
| `src/components/Layout.tsx` | 侧边菜单、Header、用户下拉 |
| `src/components/ProtectedRoute.tsx` / `AdminRoute.tsx` | 登录/管理员守卫 |
| `src/api/client.ts` | Axios 实例、Bearer 注入、401 自动 refresh |
| `src/hooks/useSSE.ts` | `fetch` + `ReadableStream` 解析 SSE 事件 |
| `src/store/authStore.ts` | 登录态、用户信息、localStorage 恢复 |
| `src/store/chatStore.ts` | 会话/消息/流式状态 |
| `src/pages/*.tsx` | 登录、注册、仪表盘、聊天、Agent、知识库、文档、个人中心、管理端 |

---

## 6. 核心调用链

### 6.1 认证：注册/登录/刷新

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as auth router
    participant S as AuthService
    participant U as UserRepository
    participant D as MySQL
    B->>R: POST /api/v1/auth/login {username,password}
    R->>S: login(request)
    S->>U: get_by_username()
    U->>D: SELECT users
    D-->>U: User
    S->>S: verify_password(bcrypt)
    S->>S: create_access_token / create_refresh_token
    S-->>R: TokenResponse(access, refresh, user)
    R-->>B: {code:200,data:{...}}
```

要点：

- 密码只存 bcrypt 哈希；登录失败统一提示“用户名或密码错误”。
- Access 30 分钟、Refresh 7 天；payload 含 `sub` 与 `type`，校验时防混用。
- 前端 `Authorization: Bearer <access>`；普通 Axios 请求的同页并发 401 共用刷新 Promise，保存新 access 与 refresh，最多重放一次；登录状态变化会丢弃旧刷新及旧请求重放。
- 已实现：access jti 登出吊销及受保护请求检查、refresh jti 轮换 + 登出吊销（`core/token_store.py`）、登录失败锁定（5 次/15 分钟）。
- Redis 正常时通过 `GETDEL` 原子消费 refresh jti；空值/格式错误视为无效。Redis 故障沿用放行策略，此时无法保证单次消费。流式 POST 的 401 不自动刷新重发。

### 6.2 普通聊天（非流式 / SSE）

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as chat router
    participant S as ChatService
    participant Repo as Repositories
    participant RAG as Retriever
    participant L as LLMService
    participant D as MySQL/PG
    B->>R: POST /chat/sessions/{id}/messages/stream (body: content, kb_ids)
    R->>S: send_message_stream(...)
    S->>Repo: verify_owner(session,user)
    S->>RAG: retrieve_contract(query, kb_ids→document_ids)
    RAG->>D: dense + keyword → RRF → parent → rerank → 阈值裁决
    RAG-->>S: context + citations（无证据则拒答；链路故障抛 RetrievalError）
    S->>Repo: create(user message)
    S->>Repo: load_history(exclude_id, token 预算)
    S->>L: chat_stream(messages)
    L-->>S: token...
    S-->>B: event: rag(citations) / token / done
    S->>Repo: create(assistant message, extra_meta.citations)
```

**历史问题与当前状态**（2026-12-01 核验，5 项均已修复）：

1. ~~重复注入（GAP-005）~~ → 已收敛为 `services/message_context.load_history(current_message_id=...)` 单一入口，SQL 层排除当前消息。
2. ~~历史固定 20 条无 token 预算（GAP-017）~~ → 已加 `CONTEXT_MAX_TOKENS=3000`：从新到旧累加、超预算从最旧丢弃，至少保留一条。
3. ~~检索失败返回空串（GAP-003）~~ → 链路故障抛 `RetrievalError`/503；只有"检索成功但无证据"返回明确拒答文案（`rejection_reason`）。
4. ~~未使用阈值（GAP-012）~~ → 主链路走 `retrieve_contract()`，阈值 0.55 + 最小证据/分数间隔裁决已生效。
5. ~~SSE 用 GET 传消息（GAP-020）~~ → 已改 **POST + JSON body**（`routers/v1/chat.py:181`）；新增 `event: rag`（带 citations）与 `event: refusal`。

### 6.3 上传 → 解析 → 切片 → 向量

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as document router
    participant S as DocumentService
    participant M as MySQL
    participant W as DocumentTaskWorker
    participant PG as PostgreSQL
    B->>R: POST /knowledge-bases/{id}/documents (multipart) → 202
    R->>S: upload(kb_id,user_id,file)
    S->>M: verify_access(kb)
    S->>S: 校验扩展名/大小 + 净化文件名
    S->>S: 流式落盘 + 边写边算 sha256
    S->>M: get_by_hash() 去重（命中则删文件返回 409）
    S->>M: create Document(status=pending, queued_at=now) + commit
    S-->>B: 202 {document(status=pending), message:"后台处理中"}
    Note over S,M: 请求到此结束；以下由 DocumentTaskWorker 异步完成
    W->>M: claim_pending_document(FOR UPDATE SKIP LOCKED) 加租约
    W->>PG: 解析（线程池）→ 父子切片
    W->>PG: 写切片 + embedding（分批 + 维度校验）
    Note over W,PG: 失败 → status=failed + error_message；成功 → completed + chunk_count
    W->>M: 提交（先 PG 后 MySQL）+ 释放租约
```

**历史问题与当前状态**（2026-12-01 核验）：

- ~~请求内同步阻塞事件循环（GAP-014）~~ → 阻塞 IO 已下线程池（`asyncio.to_thread`）；默认已改为 202 + 持久化租约 Worker；解析/切片/Embedding 准备不持有业务事务，前端轮询状态；仅关闭 Worker 时同步回退。
- ~~embedding 失败仍 completed（GAP-003）~~ → 失败落 `failed` 并写 `error_message`。
- ~~维度/客户端缺失导致向量写入失败（GAP-001/002）~~ → ORM `Vector(1024)` + 写前维度校验 + 启动探测 DB 列维度；向量库缺失直接 503。
- ~~删除 KB 不清 PG（GAP-015）~~ → 先 PG 置 `is_active=false` 再软删 MySQL，PG 不可用时拒绝删除。
- ~~无去重（GAP-014）~~ → 内容 sha256 去重，命中返回 409。

### 6.4 RAG 检索

```mermaid
sequenceDiagram
    participant S as Chat/Agent Service
    participant R as Retriever
    participant E as EmbeddingService
    participant VS as VectorStore
    participant PG as PostgreSQL
    participant RR as RRF / Reranker
    S->>R: retrieve_contract(query, document_ids, tenant_id)
    R->>E: embed(query)
    E-->>R: vector[1024]
    R->>VS: similarity_search(dense)
    R->>VS: keyword_search(tsvector/trgm)
    VS->>PG: ORDER BY embedding <=> q / content_tsv @@ q
    PG-->>VS: rows + similarity / keyword score
    VS-->>R: dense[] + keyword[]
    R->>RR: RRF 融合 → 父块扩展 → CrossEncoder 重排
    RR-->>R: 排序后的上下文
    R->>R: 阈值 0.55 + evidence/margin 裁决
    R-->>S: RetrievalResult(has_evidence, context, citations, rejection_reason)
```

**关键设计**：切片是检索单位；`document_ids` 用于限定知识库范围；相似度 = `1 - cosine_distance`。

**历史问题与当前状态**（2026-12-01 核验）：

- ~~`embedding` 运行时是 `TEXT`（GAP-001）~~ → ORM `Vector(1024)`，`cosine_distance` 正常。
- ~~无 ANN 索引（GAP-004）~~ → 已建 HNSW `ix_document_chunks_embedding_hnsw`，查询前 `SET LOCAL hnsw.ef_search`。
- ~~无阈值过滤（GAP-012）~~ → `VECTOR_SIMILARITY_THRESHOLD=0.55`（实测 sweep 得出）+ evidence/margin 裁决。
- ~~无引用编号（GAP-034）~~ → `rag/citations.py` 编号+校验，chat/agent 均生成引用卡片。
- **当前检索已是 hybrid**：dense + tsvector/trigram 关键词 → RRF 融合 → 父块扩展 → CrossEncoder 重排（`RETRIEVAL_MODE="hybrid"`）。

### 6.5 Agent 工具循环

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as agent router
    participant S as AgentService
    participant L as LLMService
    participant T as execute_tool
    participant RAG as Retriever
    participant D as MySQL/PG
    B->>R: POST /agent/chat {content,session_id,kb_ids}
    R->>S: chat(...)
    S->>S: 同步 DB 工具注册表
    S->>D: verify/create session, save user msg
    S->>RAG: 检索上下文（注入 system prompt）
    loop 直到无 tool_calls 或达上限
        S->>L: chat_with_tools(messages, tools)
        alt LLM 返回 tool_calls
            S->>T: execute_tool(tc, context)
            T-->>S: result 文本
            S->>S: append assistant(tool_calls) + tool(result)
        else 直接回答
            S->>S: 结束循环
        end
    end
    S->>D: save assistant msg
    S-->>B: reply + tool_calls + iterations
```

> 上图是同步对话主链路；持久任务（LangGraph checkpoint）与人工审批续跑见 §12.5 与 `services/agent_run_service.py`，不在图中展开。

**历史问题与当前状态**（2026-12-01 核验）：

- ~~选中的 KB 未下推（GAP-006）~~ → KB 先展开为 `document_ids` 下推，缺范围时拒绝检索而非全库搜。
- ~~达上限可能空回答（GAP-007）~~ → `summarize_without_tools()` 强制一次总结 + 非空兜底文案。
- ~~LangGraph 降级循环丢消息（GAP-013）~~ → `_merge_state` 追加语义 + 自定义 reducer + `_close_pending_tool_calls` 补齐悬空调用。
- ~~流式为伪流式（GAP-018）~~ → `LLMService.chat_with_tools_stream()` 一次调用同时产出 token 与 tool_calls 分片。
- 工具结果截断 200 字符仅用于 SSE 展示、不影响模型（可接受，保留）。

---

## 7. 数据模型与双库一致性

```mermaid
erDiagram
    USERS ||--o{ KNOWLEDGE_BASES : owns
    USERS ||--o{ CHAT_SESSIONS : owns
    USERS ||--o{ TENANT_MEMBERSHIPS : belongs
    TENANTS ||--o{ TENANT_MEMBERSHIPS : has
    TENANTS ||--o{ KNOWLEDGE_BASES : contains
    KNOWLEDGE_BASES ||--o{ DOCUMENTS : contains
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
    CHAT_MESSAGES ||--o{ FEEDBACKS : receives
    USERS ||--o{ AGENT_RUNS : runs
    AGENT_RUNS ||--o{ AGENT_CHECKPOINTS : checkpoints
    AGENT_RUNS ||--o{ AGENT_TOOL_CALLS : traces
    AGENT_RUNS ||--o{ AGENT_APPROVALS : approvals
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : "logical (cross-db, no FK)"

    USERS {
      int id PK
      string username UK
      bool is_active
      bool is_admin
    }
    TENANTS {
      int id PK
      string slug UK
    }
    TENANT_MEMBERSHIPS {
      int id PK
      int tenant_id FK
      int user_id FK
      string role
      bool is_active
    }
    KNOWLEDGE_BASES {
      int id PK
      int owner_id FK
      int tenant_id FK
      string name
      string access_scope
      datetime deleted_at
    }
    DOCUMENTS {
      int id PK
      int knowledge_base_id FK
      string filename
      string status
      int chunk_count
      string file_hash
      datetime deleted_at
    }
    DOCUMENT_CHUNKS {
      int id PK
      int document_id "no FK"
      int parent_id
      text content
      vector embedding
      bool is_active
    }
    CHAT_SESSIONS {
      int id PK
      int user_id FK
      string title
      string model_name
    }
    CHAT_MESSAGES {
      int id PK
      int session_id FK
      string role
      text content
      json extra_meta
    }
    AGENT_TOOLS {
      int id PK
      string name UK
      string risk_level
      string executor_name
      bool enabled
    }
    AGENT_RUNS {
      string run_id PK
      int user_id FK
      int session_id FK
      string status
      float estimated_cost
    }
    AGENT_CHECKPOINTS {
      int id PK
      string thread_id
      string checkpoint_id
      bytes checkpoint_data
    }
    AGENT_TOOL_CALLS {
      int id PK
      string run_id FK
      string tool_name
      string status
    }
    AGENT_APPROVALS {
      string approval_id PK
      string run_id FK
      string status
      datetime expires_at
    }
    AUDIT_LOGS {
      int id PK
      string action
      int user_id
      string resource_type
      string request_id
    }
    FEEDBACKS {
      int id PK
      int message_id FK
      int user_id
      string rating
    }
```

**一致性策略（当前，2026-12-01 核验）**

- MySQL 内部：FK + ORM cascade（删会话删消息、删 KB 删文档）。
- 跨库：无 FK。删除 KB/文档时**先**把 PG 切片置 `is_active=false`（软删除、可恢复），**再**软删 MySQL；PG 会话不可用时**拒绝删除**而不是制造孤儿。
- 上传：先写 PG（切片+向量）再提交 MySQL，避免假成功；embedding 失败落 `failed` + `error_message`。
- 迁移：双库 Alembic（`alembic/versions_mysql/` 8 版 + `alembic/versions_pg/` 8 版），含 baseline/HNSW/tsvector/trgm/软删除/agent 治理等。
- 孤儿清理：`scripts/cleanup_orphan_chunks.py`；软删除恢复接口在管理端 `/admin/.../restore`。

> 上一版"删除 KB 不清 PG→孤儿""上传先 MySQL 后 PG"等描述已被上列实现取代。

---

## 8. 状态机

### 8.1 文档处理状态

```mermaid
stateDiagram-v2
    [*] --> pending: 上传落盘 + 建记录
    pending --> processing: 开始解析
    processing --> completed: 切片完成且向量写入成功
    processing --> failed: 解析/切片异常
    pending --> failed: 校验/落盘异常
    completed --> [*]
    failed --> [*]
```

现状：`embedding` 失败已进 `failed` 并写 `error_message`（`document_service.py`），不再假成功。

### 8.2 Agent 循环状态

```mermaid
stateDiagram-v2
    [*] --> CallingLLM
    CallingLLM --> ExecutingTool: 返回 tool_calls 且未超上限
    ExecutingTool --> CallingLLM: 工具结果写回
    CallingLLM --> Done: 直接回答
    CallingLLM --> Done: 达到 max_iterations（强制总结兜底，保证非空）
    CallingLLM --> WaitingApproval: 工具需人工审批
    WaitingApproval --> CallingLLM: 审批通过后续跑
    CallingLLM --> Failed: 超预算/超时/上游错误
    Done --> [*]
    Failed --> [*]
```

### 8.3 Token 生命周期

```mermaid
stateDiagram-v2
    [*] --> AccessValid: 登录/刷新
    AccessValid --> AccessExpired: 30 分钟
    AccessExpired --> Refreshing: 401 + refresh
    Refreshing --> AccessValid: 新 access
    Refreshing --> LoggedOut: refresh 失效
    AccessValid --> LoggedOut: 前端清除
```

已具备：access token 登出吊销、refresh 旋转及吊销、失败锁定。Access 撤销状态无法从 Redis 确认时受保护请求返回 503；refresh 轮换的现有 fail-open 策略不变。

---

## 9. 前端架构

### 9.1 路由

| 路径 | 页面 | 守卫 |
|---|---|---|
| `/login`、`/register` | 登录/注册 | 公开 |
| `/dashboard` | 仪表盘 | 登录 |
| `/chat` | 智能对话（SSE） | 登录 |
| `/agent` | Agent 对话（工具可视化） | 登录 |
| `/knowledge-bases` | 知识库管理 | 登录 |
| `/knowledge-bases/:kbId/documents` | 文档管理/上传/预览 | 登录 |
| `/profile` | 个人中心 | 登录 |
| `/admin/users`、`/admin/tools` | 用户/工具管理 | 管理员 |

### 9.2 数据流

```
页面组件 → api/*.ts（Axios） → client.ts（Bearer + 401 refresh） → 后端
页面组件 → useSSE（fetch + ReadableStream） → 后端 StreamingResponse
页面组件 → zustand store（auth/chat/app） → localStorage（token/user）
```

### 9.3 SSE 协议

普通聊天（POST body）：

```
event: rag         data: {"citations":[{"citation_id":1,"document_name":"...","page_no":3}]}
event: token       data: {"token":"你","done":false}
event: token       data: {"token":"好","done":false}
event: token       data: {"token":"","done":true}
event: refusal     data: {"reason":"below_similarity_threshold"}
event: error       data: {"message":"...","code":503}
```

Agent（POST body）：

```
event: run         data: {"run_id":"..."}
event: rag         data: {"context_length":500,"citations":[...]}
event: tool_call   data: {"name":"calculator","arguments":"...","tool_call_id":"call_1"}
event: tool_result data: {"name":"calculator","result":"...","tool_call_id":"call_1","status":"completed","error_type":null}
event: approval_required data: {"approval_id":"...","name":"calculator","tool_call_id":"call_1","run_id":"..."}
event: token       data: {"token":"..."}
event: refusal     data: {"message":"资料不足，无法回答。","reason":"..."}
event: done        data: {"iterations":2,"tool_calls_count":1,"model":"...","status":"completed","run_id":"..."}
event: error       data: {"message":"..."}
```

2026-12-06 S0：工具结果预览仍最多 200 字符，`status/error_type` 从完整结果提取；
前端按 `tool_call_id` 区分同名调用，展示拒答、运行编号和待审批，历史从已有 `extra_meta`
恢复工具状态。计算器使用有资源上限的 AST 数值求值；错误信封和具体终止原因贯穿状态与审计。
详见 [S0 基线与基础修复](S0_BASELINE_AND_FIXES.md)。

前端 `sseParser` 按空行分帧并支持多行 `data:`。POST 不自动重发，缺少结束信号视为连接中断；GET 仅在显式配置时重试。`useSSE` 对完成、错误、主动停止只调用一次终止回调，保留部分内容；仍无事件 ID/断点续传。审批状态另有端点 `/agent/runs/{id}/approvals/{id}/events`。

2026-12-05 SSE 的路由/service/响应体拥有显式异步关闭链；LLM SDK 流在正常读完、异常及提前关闭时释放。响应持有原生 asyncio 任务，断连只投递一次取消并等待异步清理，避免 AnyIO level cancellation 再次打断驱动失效连接的处理；Chat/Agent 中断事务在依赖退出前 shield rollback，依赖正常提交与 close 也受 shield 保护。限流采用纯 ASGI 转发。前端 Hook 卸载时 abort，Chat 重置加载状态，Agent 停止前取出部分回复和工具状态。生命周期 24 项、HTTP 12 项、页面复核和后端全量通过；后端全量为 379 passed、1 deselected、0 skipped，覆盖率 81.87%。历史单条无 request_id 告警仍无法精确归因。

2026-12-04 文档处理改为短事务领取、独立 Session 续租、无业务事务准备、事务发布。每次领取使用独立 `lease_owner`；每 30 秒由独立任务扫描过期租约。发布先取 PostgreSQL 文档事务锁，再锁 MySQL 文档行验证租约及删除状态；PG 单事务替换父子切片，PG 提交后再提交 MySQL 终态。两库间仍有崩溃窗口，由租约恢复与替换发布收敛，不提供跨库原子性。详见 [阶段 1 报告](STAGE1_CORRECTNESS_SECURITY.md)。

---

## 10. 横切关注点

| 关注点 | 实现 | 位置 | 状态（2026-12-01 核验） |
|---|---|---|---|
| 配置 | `pydantic-settings` 单例，绝对路径 `.env` | `core/config.py` | 已改为 `Path(__file__).resolve().parents[2]/".env"`，与 CWD 无关；维度默认 1024 |
| 异常 | `AppException` + 全局处理器 | `core/exceptions.py` | 未显式传时 `http_status_code` 取 `code`；新增 `RetrievalError`；流式异常在 service 层翻译成 `event: error` |
| 响应 | `Response[T]` / `PaginationResponse[T]` | `schemas/common.py` | 统一错误码表见 `docs/API_ERRORS.md`，`main.py` 挂到所有路由 |
| 认证 | OAuth2PasswordBearer + JWT | `core/security.py`、`core/token_store.py` | 非 DEBUG 默认 secret 拒绝启动；access/refresh jti；登出吊销两类 token；受保护请求检查 access 撤销状态，Redis 故障 fail-closed；refresh 轮换仍 fail-open |
| 限流 | Redis 双窗口加权滑窗 + 中间件 + 依赖 | `core/rate_limiter.py` | 注释与实现一致（双窗口加权）；fail-open 保留；中间件做全局/IP，`get_current_user` 做用户级（分层非重复） |
| 缓存 | LLM 响应、文档切片、通用装饰器 | `core/cache.py` | 键设计/失效策略仍需按业务复核 |
| 数据库 | 双 engine + sessionmaker + yield commit/rollback | `database/session.py` | `get_vector_db` 拿不到会话仍 yield None，但下游统一显式报错（不再吞异常） |
| 日志 | 结构化日志 + request_id + 轮转 | `core/logging.py`、`core/middleware.py` | Text/JSON 双格式、request_id 贯穿、10MB×5 轮转、SQL 日志脱敏；emoji 已清除 |
| 健康检查 | `/health` 真实探活 | `core/health.py`、`main.py` | 并行探 MySQL/PG/Redis，硬依赖 down→503、Redis down→degraded |

---

## 11. 关键设计决策与权衡

| # | 决策 | 理由 | 代价 | 演进 |
|---|---|---|---|---|
| D1 | 模块化单体（非微服务） | 团队小、部署简单、事务边界清晰 | 单点伸缩有限 | 量上来后按 RAG/Agent 拆 |
| D2 | MySQL 业务 + PG 向量 | MySQL 生态成熟；pgvector 与业务同事务边界较近、少一个组件 | 双库一致性复杂、无跨库 FK | 加补偿/孤儿清扫；或统一 PG |
| D3 | pgvector 而非 Milvus/Qdrant | 数据量中等、少运维、SQL 过滤方便 | 超大规模/高并发不如专用库 | 数据 > 千万级再评估 |
| D4 | SSE 而非 WebSocket | 单向流、HTTP 友好、易穿透代理 | 不能双向、浏览器连接数限制 | 需要双向时换 WS |
| D5 | LangGraph（而非纯 while） | 状态/节点/边/checkpoint 可扩展、可视化 | 版本演进快、学习成本 | 固定版本 + checkpointer；默认图缓存复用 |
| D6 | JWT 双 token | 无状态、跨端友好 | 吊销难、需 refresh 轮换 | 加 jti/黑名单/短 access |
| D7 | Redis 降级 fail-open | 缓存/限流不是核心链路，宁可放行 | 故障时限流失效 | 核心检索 fail-fast，缓存 fail-open |
| D8 | 异步文档租约 Worker | 复用现有 MySQL 任务与状态 | 恢复可能重复 Embedding、双库有提交窗口 | 独立续租与过期扫描；关闭 Worker 可同步回退 |
| D9 | 统一响应包装 | 前端解析简单、错误格式一致 | 与标准 REST 略有偏差 | 保持，补错误码 |
| D10 | 双库无 FK 由应用保证 | 跨库无法建 FK | 孤儿风险 | 删除编排 + 清扫任务 |
| D11 | 工具注册表（DB + 内置） | 可运营、可开关 | 动态工具无 executor | 执行器白名单/插件化 |
| D12 | 前端 Zustand 而非 Redux | 轻量、样板少 | 大型应用需规范 | 保持 |

> 面试时不要只背“我用了什么”，要讲“为什么不用另一个、代价是什么、什么条件下会换”。

---

## 12. 历史偏差（全部已关闭，2026-12-01 核验）

> 下表是 2026-10-28 的问题清单，现已全部修复；旧行号已失配，仅供演进复盘。

| 历史偏差 | 当时的证据 | 当前状态（代码） |
|---|---|---|
| ~~README/架构文档缺失~~ | 根目录只有 `.gitignore` | 已有 README + docs 20+ 篇 |
| ~~向量列与模型维度不一致~~ | `vector(1536)` vs 1024 | ORM `Vector(1024)`，启动探测 DB 列维度 |
| ~~切片未用 LangChain 1.x~~ | 旧 `langchain.text_splitter` import | 已优先 `langchain_text_splitters`，旧路径仅兜底 |
| ~~限流注释与实现不一致~~ | 注释称滑动、实现是固定窗口 | 已改为双窗口加权滑窗，注释与实现一致 |
| ~~迁移目录为空~~ | `alembic/versions/` | 实际用 `versions_mysql/`(8) + `versions_pg/`(8) |
| ~~动态工具无执行器~~ | `tools.py:153-161` | `_TOOL_EXECUTORS` 白名单，无 executor 不暴露给 LLM |
| ~~Agent 流式非真流式~~ | `agent_service.py:371-377` | `chat_with_tools_stream()` 真流式 |
| ~~删除 KB 不清 PG~~ | `knowledge_base_service.py:81-88` | 先 PG 软删再 MySQL 软删，PG 不可用拒绝删除 |

完整清单见 [GAP_ANALYSIS.md](GAP_ANALYSIS.md)。

---

## 12.5 企业级能力索引（代码已具备，2026-12-01 核验）

> 以下能力均已落地，旧版本文档未记录；按此索引可直接定位代码。

| 能力 | 核心实现 |
|---|---|
| 多租户与 ACL | `models/tenant.py`；`tenant_id/access_scope` 贯穿 KB/Document/Chunk/AgentRun；PG 检索强制带 tenant_id |
| 操作审计 | `models/audit_log.py` + `services/audit_service.py`（SAVEPOINT，失败不拖垮业务）；`/admin/audit-logs` |
| HITL 人工审批 | `services/agent_run_service.py`（TTL/continuation 加密/RBAC/arguments_hash/幂等）；`/agent/runs/*` 审批端点 |
| LangGraph 检查点 | `agent/checkpoint.py`（Fernet 加密、租约校验、工具步幂等缓存） |
| 后台任务 Worker | `services/agent_task_worker.py`（租约领取/续约/超时/并发）；`/agent/tasks*` |
| 文档异步处理 Worker | `services/document_task_worker.py`（租约领取/回收/释放）；上传返回 202 + 前端轮询 |
| 混合检索全链路 | dense + tsvector/trigram → RRF → 父块扩展 → CrossEncoder 重排 → 阈值/margin 裁决 |
| 父子切片 | `rag/text_splitter.split_parent_child_blocks()`；child 命中回填 parent 正文 |
| 引用编号与校验 | `rag/citations.py`；chat/agent 生成引用卡片 + 重试 |
| 软删除与恢复 | `deleted_at`(KB/Doc) + `is_active`(Chunk)；`/admin/.../restore` |
| refresh 轮换/吊销 + 登录锁定 | `core/token_store.py`、`auth_service.py` |
| 结构化日志/指标/真实探活 | `core/logging.py`、`core/metrics.py`、`core/health.py`、`core/middleware.py` |
| LLM 主备切换 + 重试 | `llm_service._call_with_model_fallback`、`core/retry.py`、`/chat/models` |
| Prompt 注册表 + 注入防护 | `prompts/registry.py`、`prompts/guard.py`（scan/wrap_context/scrub_output） |
| 工具治理与安全 | 执行器白名单、Schema 自校验、风险/scope/审批门控、SSRF 拦截、防注入包裹、指纹去重 |
| 反馈闭环 | `models/feedback.py` + `/feedback*` + `/admin/feedbacks*` |
| Dashboard 统计 | `/stats/overview` |
| 评测体系 | `scripts/evaluate_rag.py`(--sweep) / `evaluate_generation.py` / `evaluate_agent.py` / `evaluate_retrieval_comparison.py` |
| 双库迁移 | `alembic/versions_mysql/`(8) + `alembic/versions_pg/`(8) |
| MCP（契约层） | `mcp/contracts.py` + `mcp/mock_adapter.py`（**仅测试使用，未接入生产链路**） |
| 会话并发锁 | `services/agent_lock_service.py`（同会话并发 Agent 返回 409） |

## 13. 代码阅读路线（学习用）

按“从外到内、从主到次”：

1. `main.py`：应用怎么装配（lifespan/CORS/限流/异常/路由）。
2. `core/config.py`：配置从哪来、默认值是什么。
3. `database/session.py`：双引擎、依赖注入、pgvector 注册。
4. `models/*`：表结构、关系、双库边界。
5. `routers/v1/auth.py` → `services/auth_service.py` → `core/security.py`：认证链路。
6. `routers/v1/chat.py` → `services/chat_service.py` → `llm_service.py`：聊天/SSE。
7. `routers/v1/document.py` → `services/document_service.py` → `rag/*`：上传/RAG。
8. `repositories/document_repo.py`：向量 SQL。
9. `routers/v1/agent.py` → `agent_service.py` → `agent/graph.py` → `agent/tools.py`：Agent。
10. `core/rate_limiter.py`、`cache.py`、`exceptions.py`：横切。
11. `frontend/src/App.tsx` → `api/client.ts` → `hooks/useSSE.ts` → 页面。
12. `scripts/init_db.py`、`seed_data.py`、`make_admin.py`：初始化与运维。

每读完一段，回答三个问题：输入是什么？输出是什么？失败会怎样？

---

## 14. 附录：API 一览（52+ 条业务路由，2026-12-01 核验）

| 模块 | 方法/路径 | 说明 |
|---|---|---|
| 认证 | `POST /auth/register` | 注册并返回 token |
| | `POST /auth/login` | 登录 |
| | `POST /auth/refresh` | 刷新 access |
| 用户 | `GET /users/me` | 当前用户 |
| | `PUT /users/me` | 改昵称/头像 |
| | `GET /users` | 管理员用户列表 |
| | `PUT /users/{id}/status` | 管理员启用/禁用 |
| 知识库 | `POST /knowledge-bases` | 创建 |
| | `GET /knowledge-bases` | 列表（分页） |
| | `GET /knowledge-bases/{id}` | 详情 |
| | `PUT /knowledge-bases/{id}` | 更新 |
| | `DELETE /knowledge-bases/{id}` | 删除 |
| 文档 | `POST /knowledge-bases/{kb_id}/documents` | 上传 |
| | `GET /knowledge-bases/{kb_id}/documents` | 列表 |
| | `GET /documents/{id}` | 详情 + 切片 |
| | `DELETE /documents/{id}` | 删除 |
| 聊天 | `POST /chat/sessions` | 建会话 |
| | `GET /chat/sessions` | 会话列表 |
| | `GET /chat/sessions/{id}` | 会话详情 + 消息 |
| | `PUT /chat/sessions/{id}` | 改标题 |
| | `DELETE /chat/sessions/{id}` | 删会话 |
| | `DELETE /chat/sessions/{id}/messages/{message_id}` | 删除用户消息及之后的对话 |
| | `POST /chat/sessions/{id}/messages` | 非流式消息 |
| | `POST /chat/sessions/{id}/messages/stream` | SSE 流式（POST body） |
| | `POST /chat/sessions/{id}/messages/{message_id}/edit/stream` | 编辑用户消息并 SSE 重答 |
| Agent | `POST /agent/chat` | 非流式 Agent |
| | `POST /agent/chat/stream` | SSE Agent（POST body） |
| | `GET /agent/tools` | 工具列表 |
| | `POST /agent/tools` | 建工具（管理员） |
| | `PUT /agent/tools/{id}/toggle` | 启停工具（管理员） |
| 其他 | `GET /` | 根健康信息 |
| | `GET /health` | 健康检查 |

> 完整端点以 `app/routers/v1/` 为准，共 52+ 条业务路由（auth 4 / user 4 / kb 5 / document 4 / chat 8 / agent 19 / feedback 2 / admin_feedback 2 / admin 3 / stats 1 + 根/健康）。未列出的包括 `/chat/models`、`/auth/logout`、`/agent/tasks*`、`/agent/runs/*`、`/agent/tools/{id}/schema`、`/feedback*`、`/admin/audit-logs`、两个 restore、`/stats/overview`。

---

## 15. 演进路线（W1–W8 已完成，2026-12-01 核验）

| 阶段 | 架构变化 | 状态 |
|---|---|---|
| W1 | 依赖锁定、pgvector 客户端、1024 维、切片现代化、prove_rag | 已完成 |
| W2 | HNSW、阈值/引用、评测脚本、混合检索/rerank | 已完成 |
| W3 | Agent 状态/工具执行/真流式、KB 范围下推 | 已完成 |
| W4 | Alembic 双库、双库一致性、CORS/配置、前端修复 | 已完成 |
| W5 | 日志/指标、超时重试、测试体系；上传当前默认 202 + 后台租约 Worker，关闭 Worker 才同步回退 | 历史批次基本完成；当前验收见 PROJECT_CLOSURE |
| W6 | 安全/性能/质量门禁、API 契约 | 已完成 |
| W7 | Docker Compose、Nginx、CI/CD、备份恢复 | 已完成 |
| W8 | 文档定稿、面试叙事、证据链 | 已完成 |

后续增量（本阶段已完成）：租户与 ACL、审计、HITL 审批、LangGraph 检查点、后台 Worker、MCP 契约层、`/metrics`、成本单价配置、知识库列表 N+1 修复。每一步的验收与面试题见 [CURRICULUM.md](CURRICULUM.md) 与 [INTERVIEW.md](INTERVIEW.md)。
