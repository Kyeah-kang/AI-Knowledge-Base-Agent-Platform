"""
Agent 状态定义 — LangGraph 的 State 模型

Agent 的工作记忆，包含：
  - 对话消息（含工具调用和结果）
  - 当前待执行的工具调用
  - 当前用户和会话上下文

流程：
  call_llm → should_continue ─┬─ "continue" → execute_tool → call_llm（循环）
                               └─ "end"      → 返回最终回答
"""

from typing import Annotated, Any, NotRequired

from typing_extensions import TypedDict

from app.core.config import settings


def merge_messages(current: list[dict], updates: list[dict]) -> list[dict]:
    """Append new messages and replace a tool response when an approval resumes it."""
    merged = list(current or [])
    for message in updates or []:
        call_id = message.get("tool_call_id") if message.get("role") == "tool" else None
        existing = next(
            (
                index
                for index, item in enumerate(merged)
                if call_id and item.get("role") == "tool" and item.get("tool_call_id") == call_id
            ),
            None,
        )
        if existing is None:
            merged.append(message)
        else:
            merged[existing] = message
    return merged


def merge_tool_results(current: list[dict], updates: list[dict]) -> list[dict]:
    merged = list(current or [])
    for result in updates or []:
        existing = next(
            (
                index
                for index, item in enumerate(merged)
                if item.get("tool_call_id") == result.get("tool_call_id")
            ),
            None,
        )
        if existing is None:
            merged.append(result)
        else:
            merged[existing] = result
    return merged


class AgentState(TypedDict):
    """
    Agent 的完整状态。

    每个字段说明：
      messages:    完整的消息列表，包括 system/user/assistant/tool 四种角色
      tool_calls:  LLM 决定要调用的工具列表（本轮）
      tool_results: 工具执行后的结果列表
      iteration:   当前是第几轮思考-行动循环（防止无限循环）
      max_iterations: 最大循环次数
      session_id:  当前聊天会话 ID（用于保存消息）
      user_id:     当前用户 ID（用于权限校验）
      knowledge_base_ids: 用户选中的知识库 ID 列表（仅用于展示/日志）
      document_ids: 已解析的检索范围（选中的知识库下的文档 ID）。
                    **工具检索只认它**：为空时不允许做全库检索（P0-3）。
      tenant_id: 请求级租户边界，和 document_ids 一起传入 PG 检索。
      pg_db:       PostgreSQL 会话（RAG 检索用）
    """

    messages: Annotated[list[dict], merge_messages]
    tool_calls: list[dict]
    tool_results: Annotated[list[dict], merge_tool_results]
    iteration: int
    max_iterations: int
    session_id: int | None
    user_id: int | None
    knowledge_base_ids: list[int] | None
    document_ids: list[int] | None
    tenant_id: int | None
    pg_db: Any | None  # AsyncSession for PostgreSQL
    status: str
    error_type: NotRequired[str | None]
    budget: dict[str, Any]
    tool_call_fingerprints: dict[str, str]
    duplicate_call_count: int
    started_at: float
    model_name: str | None
    tool_policies: dict[str, dict[str, Any]]
    user_role: str
    user_scopes: list[str]
    approved_call: dict[str, Any] | None
    citations: list[dict]
    registry_loaded: bool
    request_id: str | None
    trace_callback: Any | None
    approval_callback: Any | None


def get_default_state(**kwargs) -> AgentState:
    """
    创建默认的 Agent 初始状态。

    使用方式：
        state = get_default_state(
            messages=[{"role": "user", "content": "你好"}],
            session_id=1,
            user_id=1,
        )

    任意关键字参数会覆盖默认值。
    """
    defaults: dict[str, Any] = {
        "messages": [],
        "tool_calls": [],
        "tool_results": [],
        "iteration": 0,
        "max_iterations": settings.AGENT_MAX_ITERATIONS,  # 防止工具调用死循环
        "session_id": None,
        "user_id": None,
        "knowledge_base_ids": None,
        "document_ids": None,
        "tenant_id": None,
        "pg_db": None,
        "status": "pending",
        "budget": {
            "llm_calls": 0,
            "tool_calls": 0,
            "elapsed_ms": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "tool_result_chars": 0,
            "estimated_cost": 0.0,
        },
        "tool_call_fingerprints": {},
        "duplicate_call_count": 0,
        "started_at": 0.0,
        "model_name": None,
        "tool_policies": {},
        "user_role": "user",
        "user_scopes": [],
        "approval_callback": None,
        "request_id": None,
        "registry_loaded": False,
        "citations": [],
        "approved_call": None,
        "trace_callback": None,
    }
    defaults.update(kwargs)
    return defaults  # type: ignore[return-value]
