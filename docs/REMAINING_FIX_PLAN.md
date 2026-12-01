# 剩余修复计划（A1 上传异步化 + A3/A4 Agent 循环统一）

> 状态（2026-12-01 更新）：**A1 已完成、A3 已完成、A4 经评估后不做**（理由见 §3.5）。
> 本文保留为决策记录与验收清单，不再是待办。所有结论以 `backend/app/` 代码为准。

## 执行结果速览

| 项 | 状态 | 落点 | 验证 |
|---|---|---|---|
| A1 上传异步化 | ✅ 已完成 | `service`(202+pending) / `document_task_worker.py` / 迁移 `i3c4d5e6f7a8` / 前端轮询 | 租约回收等 4 用例 + 上传异步用例；浏览器实测 pending→completed |
| A3 默认图单例 | ✅ 已完成 | `agent/graph.py`（`_build_agent_graph` + 缓存包装，删 `_agent_app`） | `tests/test_agent_graph_cache.py` 2 用例；Agent 相关 56 用例 |
| A4 循环统一 | ⏭️ 不做（有意保留） | 见 §3.5 | 三处循环职责不同，合并会引入生成器嵌套与回归风险 |

> 本期额外完成（不在本文原计划内）：reranker 加载失败降级 RRF、reranker 进程级单例
> （修掉每请求重载 2.2GB 权重）、compose 内置模型挂载、引用正则兼容 `[文档片段 N]`。

> 背景：架构审查后剩余 P1 优先级的两组改造。A1 独立，A3/A4 强相关建议连做。


## 一、目标与约束

- **目标**：A1 把上传从"请求内同步"改为"落盘即返回 + 后台处理"；A3 把 LangGraph 图改为模块级单例编译、删死代码；A4 收敛 Agent 循环的重复实现。
- **约束**：不引新中间件（无 Celery/RQ）；不动已通过评测的 Agent 行为契约（13 场景 + 流式事件格式）；dev/prod 行为一致。
- **不做**：不改 Agent 功能边界（不新增工具、不改审批语义），只动"循环在哪跑、图何时编译"。

---

## 二、A1 上传异步化

### 方案对比

| 方案 | 优点 | 缺点 | 采纳 |
|---|---|---|---|
| **复用租约 Worker 模式**（新建 `document_task_worker`） | 零新依赖；与 `agent_task_worker` 同构；有租约/超时回收 | 单实例 Worker | **推荐** |
| FastAPI `BackgroundTasks` | 最简单 | 无持久化、无进度、进程崩则丢 | 否 |
| Celery/RQ | 可分布式 | 多一个 broker 组件，运维成本高 | 否 |

### 改造步骤

1. **数据层**：`documents` 表新增 `lease_owner`、`lease_expires_at`、`queued_at`（MySQL 迁移）。
2. **upload 瘦身**：做到建 `pending` 记录即返回 `202 + {document_id, status:"pending"}`，不再调 `_process_document`。
3. **新建 `services/document_task_worker.py`**：租约领取 `status=pending` → 调 `_process_document` → 推进状态机；启动时回收过期 `processing`。
4. **lifespan 注册**：`main.py` 启动/停止 `DocumentTaskWorker`。
5. **状态查询**：复用 `GET /documents/{id}`（已返回 status/error_message）。前端轮询直到无 pending/processing。
6. **超时回收**：`status=processing` 且 `lease_expires_at < now` → 重置 `pending`（重试）或 `failed`（超次数）。

### 风险与坑

- Worker 崩溃卡 `processing` → 必须启动时回收过期租约。
- `_process_document` 内"先 PG 后 MySQL 提交"顺序不能变；Worker 用独立 session。
- 去重仍在请求内（要立即给 409）。
- 大文件落盘仍在请求内（流式 `to_thread`，1-2s 可接受）。

### 验证

- 50MB PDF：接口 2s 内返回 202；状态 `pending→processing→completed`。
- 杀 Worker 重启：卡住的文档被回收续跑或标 failed。
- `evaluate_rag.py` 不回归。

---

## 三、A3/A4 Agent 循环统一与单例编译

### 当前三处循环

| 位置 | 作用 | 关系 |
|---|---|---|
| `graph.create_agent_graph` + LangGraph 图 | 非流式 + 持久任务 | 每请求 compile（runtime 闭包） |
| `graph._run_manual_loop` | LangGraph 不可用兜底 | 与编译图逻辑重复 |
| `agent_service` 流式循环（897-999） | SSE + 审批 + checkpoint | 复用 `execute_tool_node`，LLM 调用自写 |

### 方案

- **A3**：`create_agent_graph` 改模块级单例；runtime 从编译期闭包移到 `RunnableConfig.configurable`；删 `_agent_app` 死代码。
- **A4（保守）**：抽取 `graph._advance_one_turn` 共享"超时/预算/消息组装/工具回写"；`_run_manual_loop` 与流式循环共用；流式架构不动（避免回归）。

### 风险与坑

- 回归面大：动 `call_llm_node`/`execute_tool_node`/`run_agent`，改前改后都要跑 `evaluate_agent.py`。
- LangGraph 1.2 `RunnableConfig` 语义要核对官方文档，不凭记忆。
- 审批续跑路径（`approved_call`）不能漏。
- 流式事件格式不能变（前端 `useSSE` 依赖）。

### 验证

- `agent_graph_compile_total` 压测 100 次应只为 1。
- `evaluate_agent.py --baseline data/eval/agent_baseline_v1.json` 通过率 100%。
- 流式事件序列与改前一致；审批续跑正常。

### 3.5 A4 为什么不做（2026-12-01 评估结论）

| 三处循环 | 职责 | 能否合并 |
|---|---|---|
| LangGraph 编译图 | 主路径（非流式 + 持久任务） | — |
| `_run_manual_loop` | LangGraph 不可用兜底 | 已是薄循环（只调 `call_llm_node`/`execute_tool_node`/`_merge_state`） |
| `agent_service` 流式循环 | SSE 逐 token `yield` | **不能**：生成器 `yield` 无法塞进普通共享函数 |

结论：重复度实际不高，强行抽象会引入生成器嵌套与核心链路回归风险；收益只是少几十行代码。
**有意保留，并在 `ARCHITECTURE.md §4/§5.5/§11` 标注为"职责不同、非缺陷"。**

---

## 四、执行顺序与工作量（已执行完毕）

| 顺序 | 项 | 依赖 | 状态 |
|---|---|---|---|
| 1 | A1 上传异步化 | 无 | ✅ 已完成 |
| 2 | A3 单例编译 | 无 | ✅ 已完成 |
| 3 | A4 循环去重 | A3 | ⏭️ 评估后不做（见 §3.5） |

先做 A1（独立、风险隔离），再连做 A3+A4。

## 五、dev / prod 差异

- **上传 Worker**：dev 用 `DOCUMENT_TASK_WORKER_CONCURRENCY=1`（便于观察），prod 用 2–4；
  `DOCUMENT_TASK_WORKER_ENABLED=false` 可退回"请求内同步处理"（仅用于排障/小流量）。
- **图编译**：没有 `AGENT_GRAPH_COMPILE_CACHE` 开关。实现是——**无 runtime 的默认图永远走进程级缓存**；
  带 runtime/checkpointer 的持久任务图每次构建（runtime 绑定了 per-request 对象，不能复用）。
- **多副本**：每个副本各起一个 Worker，靠 `FOR UPDATE SKIP LOCKED` 防重复领取；容器重启会回收过期租约。
