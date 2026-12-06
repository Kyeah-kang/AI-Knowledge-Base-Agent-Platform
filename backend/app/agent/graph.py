"""
LangGraph Agent 图 — 思考-行动-观察循环

图的节点和流程：

  call_llm（调用 LLM，传入消息 + 工具定义）
      │
      ▼
  should_continue（判断 LLM 返回的是工具调用还是直接回答）
      │
      ├── "continue" → execute_tool（执行工具，将结果追加到消息列表）
      │                      │
      │                      ▼
      │                 call_llm（带着工具结果再次调用 LLM）
      │
      └── "end" → 返回最终回答


调用方式：
    result = await run_agent(
        messages=[...],
        tools=[...],
        retriever=retriever,
        pg_db=pg_db,
    )
    # result = {"result": str, "tool_calls": int, "iterations": int}
"""

import json
import logging
import time
from typing import Any

from app.agent.state import AgentState, get_default_state, merge_messages
from app.agent.tools import (
    can_parallelize,
    execute_tool,
    execute_tools_parallel,
    get_tool_definitions,
    tool_call_fingerprint,
    tool_error_type,
    wrap_tool_result,
)
from app.core.config import settings
from app.services.llm_service import LLMService
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

# ─── 达到迭代上限时的兜底（P0-4） ───

# 强制收尾的指令：明确告诉模型"别再调工具，用已有信息回答"
_FINAL_SUMMARY_INSTRUCTION = (
    "现在不要再调用任何工具。请仅基于上面已经获得的工具结果，"
    "直接给出最终回答；如果信息确实不足，请说明还缺什么信息。"
)

# 连总结调用都失败时的兜底文案（必须非空，否则用户看到的就是空回复）
_NO_ANSWER_TEMPLATE = (
    "我已经连续调用了 {n} 轮工具，但没能整理出最终结论。"
    "建议把问题拆成更小的一步，或补充更具体的条件后重试。"
)


async def summarize_without_tools(
    messages: list[dict], max_iterations: int, model_name: str | None = None
) -> str:
    """
    达到迭代上限时，强制一次**不带工具**的总结调用。

    为什么需要：
      超限时最后一条 assistant 消息是 `content=None` 的 tool_calls，
      `_extract_result` 取不到正文 → 用户收到空回复。
      这里让模型用"已经拿到的工具结果"给出结论；连这步都失败则返回兜底文案，
      保证调用方拿到的永远是非空字符串。

    异常：
        不抛异常。总结失败属于"可降级"，但降级必须给出可读文案。
    """
    try:
        llm = LLMService(model=model_name)
        final_messages = _close_pending_tool_calls(list(messages)) + [
            {"role": "user", "content": _FINAL_SUMMARY_INSTRUCTION}
        ]
        text = (await llm.chat(final_messages, use_cache=False) or "").strip()
        if text:
            logger.info("Agent 达到迭代上限，已通过一次额外总结调用给出回答")
            return text
    except Exception as e:
        logger.warning("Agent 总结调用失败，使用兜底文案: %s", e)

    return _NO_ANSWER_TEMPLATE.format(n=max_iterations)


def _close_pending_tool_calls(messages: list[dict]) -> list[dict]:
    """
    补齐"悬空的 tool_calls"。

    场景：达到迭代上限时，最后一轮 LLM 刚返回 tool_calls，但循环已经结束、
    工具还没来得及执行。此时消息序列是「... assistant(tool_calls)」而没有对应的
    tool 回复，上游会直接 400：
      An assistant message with 'tool_calls' must be followed by tool messages
      responding to each 'tool_call_id'
    兜底总结因此永远失败、只能退回模板文案。这里补一条说明性的 tool 消息即可。
    """
    if not messages:
        return list(messages)

    last_index = len(messages) - 1
    while last_index >= 0 and messages[last_index].get("role") == "tool":
        last_index -= 1
    if last_index < 0:
        return list(messages)
    last = messages[last_index]
    if last.get("role") != "assistant" or not last.get("tool_calls"):
        return list(messages)
    answered = {message.get("tool_call_id") for message in messages[last_index + 1 :]}
    pending = [tc["id"] for tc in last["tool_calls"] if tc.get("id") and tc["id"] not in answered]
    if not pending:
        return list(messages)

    patched = list(messages)
    for call_id in pending:
        patched.append(
            {
                "role": "tool",
                "tool_call_id": call_id,
                "content": "（该工具调用未执行：已达到最大工具轮数）",
            }
        )
    return patched


def _merge_state(state: dict, delta: dict | None) -> None:
    """
    把节点返回值合并进状态。

    关键点：`messages` 是**追加**语义（节点返回的只是"新增的那几条"）。
    `AgentState` 上声明了 `operator.add` reducer，但那只在 LangGraph 图内生效；
    早先这里直接用 `dict.update()`，等于用新消息**替换**整个历史，
    于是 tool 消息丢了前置的 assistant tool_calls，上游 LLM 直接 400（P1-8）。
    """
    for key, value in (delta or {}).items():
        if key in {"messages", "tool_results"}:
            state[key] = list(state.get(key) or []) + list(value or [])
        else:
            state[key] = value


async def _ensure_final_answer(state: dict, max_iterations: int) -> dict:
    """
    保证返回值里一定有非空回答：为空则补一次总结调用（P0-4）。
    """
    result = _extract_result(state)
    if state.get("status") in {"waiting_approval", "failed"}:
        result["result"] = (
            "工具调用等待审批" if state["status"] == "waiting_approval" else "Agent 执行已结束"
        )
        return result
    if result["result"]:
        return result

    logger.warning("Agent 未产出回答（已用 %s 轮迭代），触发兜底总结", max_iterations)
    text = await summarize_without_tools(
        state.get("messages") or [], max_iterations, model_name=state.get("model_name")
    )
    state["messages"] = list(state.get("messages") or []) + [{"role": "assistant", "content": text}]
    return _extract_result(state)


# ─── 图节点：调用 LLM ───


def budget_exceeded(budget: dict) -> bool:
    budget["estimated_cost"] = (
        budget.get("prompt_tokens", 0) * settings.AGENT_INPUT_COST_PER_1K_TOKENS
        + budget.get("completion_tokens", 0) * settings.AGENT_OUTPUT_COST_PER_1K_TOKENS
    ) / 1000
    return (
        budget.get("prompt_tokens", 0) + budget.get("completion_tokens", 0)
        > settings.AGENT_MAX_TOKENS
        or budget["estimated_cost"] > settings.AGENT_MAX_ESTIMATED_COST
        or budget.get("tool_result_chars", 0) > settings.AGENT_MAX_RESULT_CHARS
    )


async def call_llm_node(state: AgentState) -> dict:
    """
    调用 LLM，传入当前消息列表和工具定义。

    LLM 可能返回：
      1. 直接回答（content）→ 流程结束
      2. 工具调用（tool_calls）→ 继续执行工具
    """
    approved_call = state.get("approved_call")
    resumed_messages: list[dict] = []
    resumed_tool_results: list[dict] = []
    budget = dict(state.get("budget", {}))
    if state.get("status") == "waiting_approval" and not approved_call:
        return {"status": state["status"]}
    if state.get("status") == "failed":
        return {"status": "failed", "budget": budget}
    messages = list(state["messages"])
    if approved_call:
        call = approved_call["call"]
        context = await _build_tool_context(state)
        context["approved_call"] = tuple(approved_call["approval_grant"])
        context["execution_id"] = f"approval:{approved_call.get('approval_id', '')}"
        result_text = await _execute_with_checkpoint(state, call, context, context["execution_id"])
        error_type = _error_type(result_text)
        call_id = call.get("id", "")
        previous_result = next(
            (item for item in state.get("tool_results", []) if item.get("tool_call_id") == call_id),
            {},
        )
        budget["tool_result_chars"] = max(
            0, budget.get("tool_result_chars", 0) - len(previous_result.get("result", ""))
        ) + len(result_text)
        replacement = {
            "role": "tool",
            "tool_call_id": call_id,
            "content": wrap_tool_result(result_text),
        }
        resumed_messages.append(replacement)
        resumed_tool_results.append(
            {
                "tool_call_id": call_id,
                "result": result_text,
                "error_type": error_type,
            }
        )
        if callback := state.get("trace_callback"):
            await callback(
                "tool_call",
                result_text,
                call=call,
                started_at=utc_now(),
                execution_id=f"approval:{approved_call.get('approval_id', '')}",
            )
        if error_type:
            return {
                "messages": resumed_messages,
                "tool_results": resumed_tool_results,
                "approved_call": None,
                "status": "failed",
                "budget": budget,
                "error_type": error_type,
            }
        messages = _close_pending_tool_calls(merge_messages(messages, [replacement]))
    if state.get("started_at"):
        if time.monotonic() - state["started_at"] >= settings.AGENT_MAX_TOTAL_SECONDS:
            return {"status": "failed", "budget": budget, "error_type": "budget_exceeded"}
    else:
        state["started_at"] = time.monotonic()
    state["status"] = "running"
    budget["elapsed_ms"] = (time.monotonic() - state["started_at"]) * 1000
    llm = LLMService(model=state.get("model_name"))
    budget["llm_calls"] = budget.get("llm_calls", 0) + 1
    if budget["llm_calls"] > settings.AGENT_MAX_ITERATIONS:
        return {"status": "failed", "budget": budget, "error_type": "budget_exceeded"}
    prompt_text = json.dumps(messages, ensure_ascii=False)
    prompt_tokens = LLMService.count_tokens(prompt_text)
    budget["prompt_tokens"] = budget.get("prompt_tokens", 0) + prompt_tokens
    if budget_exceeded(budget):
        return {"status": "failed", "budget": budget, "error_type": "budget_exceeded"}
    tools = get_tool_definitions(state)

    # 转成 OpenAI/DeepSeek 的工具调用格式
    openai_tools = [t for t in tools if t.get("type") == "function"]

    iteration = state.get("iteration", 0) + 1
    logger.info(f"Agent 第 {iteration} 轮调用 LLM（消息数: {len(messages)}）")

    # 调用 LLM（带工具定义）
    response = await llm.chat_with_tools(messages, openai_tools)
    if callback := state.get("trace_callback"):
        await callback("llm_turn", response, tools=openai_tools)
    response_text = str(response.get("content") or response.get("tool_calls") or "")
    budget["completion_tokens"] = budget.get("completion_tokens", 0) + LLMService.count_tokens(
        response_text
    )
    if budget_exceeded(budget):
        return {
            "status": "failed",
            "budget": budget,
            "iteration": iteration,
            "error_type": "budget_exceeded",
        }

    # ── 情况 1：LLM 返回了工具调用 ──
    if response.get("type") == "tool_calls":
        tool_calls = response["tool_calls"]

        # 把 assistant 消息（含 tool_calls）加入消息列表
        assistant_msg: dict = {"role": "assistant", "content": None}
        # 组装 OpenAI 格式的 tool_calls
        openai_tool_calls = []
        for tc in tool_calls:
            openai_tool_calls.append(
                {
                    "id": tc.get("id", f"call_{iteration}_{len(openai_tool_calls)}"),
                    "type": "function",
                    "function": {
                        "name": tc["function"]["name"],
                        "arguments": tc["function"]["arguments"],
                    },
                }
            )
        assistant_msg["tool_calls"] = openai_tool_calls

        return {
            "messages": resumed_messages + [assistant_msg],
            "tool_results": resumed_tool_results,
            "tool_calls": openai_tool_calls,
            "budget": budget,
            "iteration": iteration,
            "approved_call": None,
            "status": "running",
        }

    # ── 情况 2：LLM 直接回答了 ──
    content = response.get("content", "")
    assistant_msg = {"role": "assistant", "content": content}
    logger.info(f"Agent 第 {iteration} 轮结束，LLM 直接回答（长度: {len(content)}）")

    return {
        "messages": resumed_messages + [assistant_msg],
        "tool_results": resumed_tool_results,
        "tool_calls": [],
        "iteration": iteration,
        "budget": budget,
        "approved_call": None,
        "status": "running",
    }


def _error_type(result: str) -> str | None:
    return tool_error_type(result)


async def _execute_with_checkpoint(state, call, context, step_id) -> str:
    saver = state.get("checkpoint_saver")
    if saver is None or not hasattr(saver, "execute_step"):
        return await execute_tool(call, context)
    return await saver.execute_step(step_id, call, context, execute_tool)


async def _build_tool_context(state: AgentState) -> dict:
    started = state.get("started_at") or time.monotonic()
    deadline = started + settings.AGENT_MAX_TOTAL_SECONDS
    context = {
        "tool_policies": state.get("tool_policies", {}),
        "registry_loaded": state.get("registry_loaded", False),
        "user_id": state.get("user_id"),
        "tenant_id": state.get("tenant_id"),
        "session_id": state.get("session_id"),
        "user_role": state.get("user_role", "user"),
        "user_scopes": state.get("user_scopes", []),
        "approval_callback": state.get("approval_callback"),
        "request_id": state.get("request_id"),
        "remaining_seconds": max(0.0, deadline - time.monotonic()),
        "deadline": deadline,
    }
    document_ids = state.get("document_ids") or []
    if state.get("pg_db") is not None and document_ids:
        from app.rag.embeddings import EmbeddingService
        from app.rag.retriever import Retriever
        from app.rag.vector_store import VectorStore

        embedder = EmbeddingService()
        context["retriever"] = Retriever(embedder, VectorStore(state["pg_db"]))
        context["document_ids"] = document_ids
    return context


# ─── 图节点：执行工具 ───


async def execute_tool_node(state: AgentState) -> dict:
    """
    执行当前待办的工具调用，将结果追加到消息列表。

    每个工具调用结果以 "tool" 角色消息加入 messages。
    """
    tool_calls = state.get("tool_calls", [])
    if not tool_calls:
        return {"tool_calls": [], "tool_results": []}

    # 构建 context（传递 RAG 所需信息）
    # P0-3：检索范围必须来自"已解析的 document_ids"。
    # 拿不到范围时宁可不提供 retriever（工具会回答"不可用"），
    # 也绝不能让它去全库检索 —— 那等于跨用户数据泄露。
    context: dict = await _build_tool_context(state)
    if approval_callback := state.get("approval_callback"):

        async def request_approval(call, arguments, policy):
            continuation = {
                "call": call,
                "messages": state["messages"] + tool_messages,
                "knowledge_base_ids": state.get("knowledge_base_ids") or [],
                "document_ids": state.get("document_ids") or [],
                "citations": state.get("citations") or [],
                "budget": budget,
                "fingerprints": fingerprints,
                "iteration": state.get("iteration", 0),
                "model_name": state.get("model_name"),
                "version": policy.get("version", 1),
            }
            return await approval_callback(call, arguments, policy, continuation)

        context["approval_callback"] = request_approval
    context["request_id"] = state.get("request_id")
    context["registry_loaded"] = state.get("registry_loaded", False)
    context["approved_call"] = state.get("approved_call")
    document_ids = state.get("document_ids") or []
    if state.get("pg_db") is not None and document_ids:
        from app.rag.embeddings import EmbeddingService
        from app.rag.retriever import Retriever
        from app.rag.vector_store import VectorStore

        embedder = EmbeddingService()
        vector_store = VectorStore(state["pg_db"])
        retriever = Retriever(embedder, vector_store)
        context["retriever"] = retriever
        context["document_ids"] = document_ids
        context["tenant_id"] = state.get("tenant_id")
    elif state.get("pg_db") is not None:
        logger.info("Agent 没有文档范围（未选知识库），知识库检索工具不可用")

    # 逐一执行工具
    tool_messages = []
    results = []
    started = time.perf_counter()
    fingerprints = state.setdefault("tool_call_fingerprints", {})
    budget = state.setdefault("budget", {})
    prepared = []
    for tc in tool_calls:
        tool_call_id = tc.get("id", f"call_{id(tc)}")
        fingerprint = tool_call_fingerprint(
            tc, tenant_id=state.get("tenant_id"), session_id=state.get("session_id")
        )
        rejection = None
        if fingerprint in fingerprints:
            state["duplicate_call_count"] = state.get("duplicate_call_count", 0) + 1
            rejection = json.dumps({"error_type": "duplicate_call", "message": "工具调用重复"})
            if state["duplicate_call_count"] >= settings.AGENT_MAX_DUPLICATE_CALLS:
                state["status"] = "failed"
                state["error_type"] = "duplicate_call"
        elif budget.get("tool_calls", 0) >= settings.AGENT_MAX_TOOL_CALLS:
            state["status"] = "failed"
            state["error_type"] = "budget_exceeded"
            rejection = json.dumps({"error_type": "budget_exceeded", "message": "工具调用超出预算"})
        else:
            fingerprints[fingerprint] = tool_call_id
            budget["tool_calls"] = budget.get("tool_calls", 0) + 1
            state["duplicate_call_count"] = 0
        prepared.append((tc, tool_call_id, rejection))
        if state.get("status") == "failed":
            break

    candidates = [tc for tc, _, rejection in prepared if rejection is None]
    parallel = (
        not state.get("checkpoint_saver")
        and state.get("status") != "failed"
        and len(candidates) > 1
        and all(can_parallelize(tc, context) for tc in candidates)
    )
    batch_started = utc_now()
    outputs = iter(await execute_tools_parallel(candidates, context)) if parallel else iter(())
    for tc, tool_call_id, rejection in prepared:
        started_at = batch_started if parallel else utc_now()
        if rejection is not None:
            result_text = rejection
        elif parallel:
            result_text = next(outputs)
        elif state.get("status") in {"waiting_approval", "failed"}:
            continue
        else:
            context["remaining_seconds"] = max(0.0, context["deadline"] - time.monotonic())
            result_text = await _execute_with_checkpoint(
                state, tc, context, f"{state.get('iteration', 0)}:{tool_call_id}"
            )
        results.append({"tool_call_id": tool_call_id, "result": result_text})
        result_error_type = tool_error_type(result_text)
        if result_error_type == "approval_required":
            state["status"] = "waiting_approval"
        elif result_error_type == "budget_exceeded":
            state["status"] = "failed"
            state["error_type"] = result_error_type
        results[-1]["error_type"] = result_error_type
        budget["tool_result_chars"] = budget.get("tool_result_chars", 0) + len(result_text)
        if budget["tool_result_chars"] > settings.AGENT_MAX_RESULT_CHARS:
            state["status"] = "failed"
            state["error_type"] = "budget_exceeded"

        # 以 "tool" 角色消息加入对话
        tool_messages.append(
            {
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": wrap_tool_result(result_text),
            }
        )
        if callback := state.get("trace_callback"):
            await callback("tool_call", result_text, call=tc, started_at=started_at)

    budget["elapsed_ms"] = budget.get("elapsed_ms", 0.0) + (time.perf_counter() - started) * 1000
    return {
        "messages": tool_messages,
        "tool_calls": [],  # 清空待办
        "tool_results": results,
        "status": state.get("status", "running"),
        "error_type": state.get("error_type"),
        "budget": budget,
        "duplicate_call_count": state.get("duplicate_call_count", 0),
        "tool_call_fingerprints": fingerprints,
    }


# ─── 条件边：判断是否继续 ───


def should_continue(state: AgentState) -> str:
    """
    判断 Agent 是否继续工具循环。

    返回：
        "continue" → 还有工具要执行
        "end"      → 没有工具调用了，返回最终回答
    """
    tool_calls = state.get("tool_calls", [])
    iteration = state.get("iteration", 0)
    max_iterations = state.get("max_iterations", settings.AGENT_MAX_ITERATIONS)

    if state.get("status") in {"failed", "waiting_approval"}:
        return "end"
    started_at = state.get("started_at", 0.0)
    if started_at and time.monotonic() - started_at >= settings.AGENT_MAX_TOTAL_SECONDS:
        state["status"] = "failed"
        return "end"
    if tool_calls and iteration < max_iterations:
        return "continue"

    if iteration >= max_iterations:
        logger.warning(f"Agent 达到最大迭代次数（{max_iterations}），强制结束")
        # 添加一条提示消息
        return "end"

    return "end"


# ─── 构建并编译图 ───


def _build_agent_graph(checkpointer=None, runtime=None):
    """
    构建并编译 LangGraph StateGraph。

    图结构：
        call_llm ──┬── should_continue == "continue" ──→ execute_tool ──→ call_llm
                   │
                   └── should_continue == "end" ──→ END
    """
    try:
        from langgraph.graph import END, StateGraph

        workflow = StateGraph(AgentState)

        async def plan(state: AgentState) -> dict:
            return await call_llm_node(state | runtime)

        async def act(state: AgentState) -> dict:
            return await execute_tool_node(state | runtime)

        workflow.add_node("call_llm", plan if runtime else call_llm_node)
        workflow.add_node("execute_tool", act if runtime else execute_tool_node)

        # 入口：从 call_llm 开始
        workflow.set_entry_point("call_llm")

        # 条件边：从 call_llm 决定下一步
        workflow.add_conditional_edges(
            "call_llm",
            should_continue,
            {
                "continue": "execute_tool",
                "end": END,
            },
        )

        # 执行完工具后回到 call_llm
        workflow.add_edge("execute_tool", "call_llm")

        return workflow.compile(checkpointer=checkpointer)

    except ImportError as e:
        logger.warning(f"LangGraph 不可用（{e}），使用内置循环模式")
        return None
    except Exception as e:
        logger.warning(f"LangGraph 图构建失败（{e}），使用内置循环模式")
        return None


# 无 runtime / 无 checkpointer 的图结构固定且无状态，可安全复用——
# 避免每次同步对话都重新 compile（A3）。带 runtime 的图闭包绑定了 per-request 对象，
# 不能缓存，仍每次构建（持久任务路径频率低，开销可接受）。
_cached_default_graph = None


def create_agent_graph(checkpointer=None, runtime=None):
    """获取 Agent 图：默认图（无 runtime/checkpointer）缓存复用；其余每次构建。"""
    global _cached_default_graph
    if checkpointer is None and runtime is None:
        if _cached_default_graph is None:
            _cached_default_graph = _build_agent_graph()
        return _cached_default_graph
    return _build_agent_graph(checkpointer=checkpointer, runtime=runtime)


# ─── 高层 API：运行 Agent ───


async def run_agent(
    messages: list[dict],
    retriever=None,
    pg_db=None,
    knowledge_base_ids: list[int] | None = None,
    document_ids: list[int] | None = None,
    tenant_id: int | None = None,
    session_id: int | None = None,
    user_id: int | None = None,
    tool_policies: dict | None = None,
    user_role: str = "user",
    user_scopes: list[str] | None = None,
    approval_callback: Any | None = None,
    request_id: str | None = None,
    trace_callback: Any | None = None,
    continuation: dict | None = None,
    citations: list[dict] | None = None,
    checkpointer=None,
    run_id: str | None = None,
    resume_input: dict | None = None,
    model_name: str | None = None,
) -> dict:
    """
    运行 Agent 循环，返回最终结果。

    优先使用 LangGraph 编译图；如果 LangGraph 不可用，使用内置循环。

    参数：
        messages: 初始消息列表（已包含 system prompt + 历史消息 + 用户消息）
        retriever: Retriever 实例（知识库检索用）
        pg_db: PostgreSQL 会话
        knowledge_base_ids: 用户选中的知识库 ID（仅记录用途）
        document_ids: **已解析的检索范围**。为空时工具不允许检索（P0-3）
        session_id: 当前会话 ID
        user_id: 当前用户 ID

    返回：
        {
            "result": str,            # 最终回答文本（保证非空）
            "tool_calls_count": int,  # 工具调用次数
            "iterations": int,        # LLM 调用次数
            "intermediate_steps": list,  # 中间步骤记录
        }
    """
    # 构建初始状态
    initial_state = get_default_state(
        messages=messages,
        tool_calls=[],
        tool_results=[],
        iteration=0,
        max_iterations=settings.AGENT_MAX_ITERATIONS,
        session_id=session_id,
        user_id=user_id,
        status="running",
        started_at=time.monotonic(),
        model_name=LLMService.resolve_model(model_name),
        tool_policies=tool_policies or {},
        registry_loaded=tool_policies is not None,
        user_role=user_role,
        user_scopes=user_scopes or [],
        approval_callback=approval_callback,
        request_id=request_id,
        trace_callback=trace_callback,
        citations=citations or [],
        knowledge_base_ids=knowledge_base_ids,
        document_ids=document_ids,
        tenant_id=tenant_id,
        pg_db=pg_db,
    )

    if continuation:
        initial_state["budget"] = continuation["budget"]
        initial_state["tool_call_fingerprints"] = continuation["fingerprints"]
        initial_state["iteration"] = continuation["iteration"]

    try:
        if checkpointer is not None:
            if not run_id:
                raise ValueError("run_id is required for checkpointed Agent runs")
            config = {"configurable": {"thread_id": run_id}}
            runtime_keys = (
                "pg_db",
                "trace_callback",
                "approval_callback",
                "request_id",
                "started_at",
            )
            runtime = {key: initial_state.pop(key) for key in runtime_keys}
            approved = (resume_input or {}).get("approved_call")
            if resume_input:
                runtime.update(
                    {key: resume_input[key] for key in runtime_keys if key in resume_input}
                )
            runtime["checkpoint_saver"] = checkpointer
            runtime["model_name"] = initial_state["model_name"]
            graph = create_agent_graph(checkpointer=checkpointer, runtime=runtime)
            if graph is None:
                raise RuntimeError("LangGraph is required for durable Agent tasks")
            saved = await graph.aget_state(config)
            if not saved.values:
                final = await graph.ainvoke(initial_state, config=config, durability="sync")
            else:
                for key in (
                    "tenant_id",
                    "user_id",
                    "session_id",
                    "document_ids",
                    "user_role",
                    "user_scopes",
                    "tool_policies",
                ):
                    if key in saved.values and saved.values[key] != initial_state[key]:
                        raise ValueError(f"Agent task context changed: {key}")
                if saved.values.get("model_name") not in {None, initial_state["model_name"]}:
                    raise ValueError("Agent task context changed: model_name")
                if saved.next:
                    final = await graph.ainvoke(None, config=config, durability="sync")
                elif approved and saved.values.get("status") == "waiting_approval":
                    final = await graph.ainvoke(
                        {"approved_call": approved},
                        config=config,
                        durability="sync",
                    )
                else:
                    final = saved.values
            result = _extract_result(final)
        else:
            graph = create_agent_graph()
            result = (
                await _run_langgraph(graph, initial_state)
                if graph is not None
                else await _run_manual_loop(initial_state)
            )
        prior_status = result.get("status", "running")
        if prior_status == "failed":
            result["error_type"] = result.get("error_type") or "state_error"
        final_status = (
            prior_status
            if prior_status in {"failed", "waiting_approval", "cancelled", "stopped"}
            else ("completed" if result.get("result") else "failed")
        )
        initial_state["status"] = final_status
        result["status"] = initial_state["status"]
        budget = result.get("budget", initial_state["budget"])
        budget["elapsed_ms"] = (
            time.monotonic()
            - (runtime["started_at"] if checkpointer is not None else initial_state["started_at"])
        ) * 1000
        result["budget"] = budget
        return result
    except Exception as e:
        if checkpointer is not None:
            raise
        logger.warning("Agent 执行出错 error=%s", type(e).__name__)
        return {
            "status": "failed",
            "result": "Agent 执行出错",
            "error_type": "upstream_error" if getattr(e, "code", 0) == 502 else "state_error",
            "tool_calls_count": 0,
            "iterations": 0,
            "intermediate_steps": [],
        }


async def _run_langgraph(graph, state: AgentState, *, config=None, graph_input=None) -> dict:
    """
    使用 LangGraph 编译图运行 Agent。

    LangGraph 内部已经实现了 call_llm → execute_tool → call_llm 的循环，
    我们只需要调用 graph.ainvoke() 并解析最终状态。

    说明：异常时**仍然降级**到内置循环，但降级路径本身已修好（P1-8），
    且最终一定产出非空回答（P0-4）。
    """
    max_iterations = state.get("max_iterations", settings.AGENT_MAX_ITERATIONS)
    try:
        final_state = await graph.ainvoke(
            graph_input if graph_input is not None else state, config=config
        )
    except Exception:
        if config is not None or state.get("registry_loaded") or state.get("trace_callback"):
            raise
        logger.warning("LangGraph failed. Using the manual loop.")
        return await _run_manual_loop(state)

    return await _ensure_final_answer(dict(final_state), max_iterations)


async def _run_manual_loop(state: AgentState) -> dict:
    """
    内置 Agent 循环（不依赖 LangGraph）。

    手动实现思考-行动-观察循环：
      while True:
          response = call_llm(messages, tools)
          if no tool_calls → break
          for each tool_call → execute_tool → append result
    """
    current_state = dict(state)
    max_iterations = current_state.get("max_iterations", settings.AGENT_MAX_ITERATIONS)

    for _ in range(current_state.get("iteration", 0), max_iterations):
        # 调用 LLM
        result = await call_llm_node(current_state)
        _merge_state(current_state, result)

        # 检查是否需要继续
        decision = should_continue(current_state)
        if decision == "end":
            break

        # 执行工具
        tool_result = await execute_tool_node(current_state)
        _merge_state(current_state, tool_result)
        if current_state.get("status") in {"failed", "waiting_approval"}:
            break

    return await _ensure_final_answer(current_state, max_iterations)


def _extract_result(state: AgentState) -> dict:
    """
    从最终状态中提取返回结果。

    遍历所有 assistant 消息，提取最后的回答。
    """
    messages = state.get("messages", [])
    tool_results = state.get("tool_results", [])
    iteration = state.get("iteration", 0)

    # 收集所有 assistant 消息作为中间步骤
    intermediate_steps = []
    for msg in messages:
        if msg.get("role") == "assistant":
            if msg.get("tool_calls"):
                for tc in msg["tool_calls"]:
                    intermediate_steps.append(
                        {
                            "type": "tool_call",
                            "function": tc.get("function", {}).get("name", ""),
                            "arguments": tc.get("function", {}).get("arguments", ""),
                        }
                    )
            elif msg.get("content"):
                intermediate_steps.append(
                    {
                        "type": "answer",
                        "content": msg["content"],
                    }
                )

    # 找最后一个 assistant 的内容作为最终回答
    final_answer = ""
    for msg in reversed(messages):
        if msg.get("role") == "assistant" and msg.get("content"):
            final_answer = msg["content"]
            break

    return {
        "result": final_answer,
        "tool_calls_count": len(tool_results),
        "iterations": iteration,
        "intermediate_steps": intermediate_steps,
        "status": state.get("status", "running"),
        "error_type": state.get("error_type"),
        "budget": state.get("budget", {}),
    }
