"""
Agent 系统 Pydantic Schema — 请求/响应模型

包含：
  - AgentChatRequest / AgentChatResponse: Agent 聊天的请求/响应
  - ToolCallResponse: 工具调用记录
  - AgentToolResponse: 工具注册表中的工具信息
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentToolBase(BaseModel):
    """工具注册表基础字段"""
    name: str = Field(..., description="工具标识名")
    display_name: str = Field(..., description="展示名称")
    description: str = Field(..., description="工具描述")
    params_schema: dict = Field(default_factory=dict, description="参数 JSON Schema")
    version: int = 1
    executor_name: str | None = None
    risk_level: Literal["low", "medium", "high"] = "low"
    timeout_ms: int = Field(15000, ge=1, le=120_000)
    max_output_chars: int = Field(12000, ge=1, le=60_000)
    requires_confirmation: bool = False
    allowed_roles: list[str] = Field(default_factory=list)
    allowed_scopes: list[str] = Field(default_factory=list)
    idempotent: bool = True
    retry_policy: dict = Field(default_factory=dict)
    schema_version: int = 1


class AgentToolCreate(AgentToolBase):
    """创建工具请求"""
    pass


class AgentToolUpdate(BaseModel):
    """更新工具请求（所有字段可选）"""
    display_name: str | None = None
    description: str | None = None
    params_schema: dict | None = None
    enabled: bool | None = None


class AgentToolResponse(AgentToolBase):
    """工具响应模型"""
    id: int
    enabled: bool
    created_at: datetime
    disabled_at: datetime | None = None
    schema_history: list[dict] | None = None

    class Config:
        from_attributes = True


class ToolCallInfo(BaseModel):
    """工具调用记录（返回给客户端）"""
    name: str = Field(..., description="工具名称")
    arguments: str = Field(..., description="调用参数（JSON 字符串）")
    result: str = Field(..., description="执行结果")
    tool_call_id: str = Field("", description="工具调用 ID")


class AgentChatRequest(BaseModel):
    """Agent 聊天请求"""
    content: str = Field(..., min_length=1, description="用户消息内容")
    session_id: int | None = Field(None, description="会话 ID（复用历史上下文）")
    system_prompt: str | None = Field(None, description="系统提示词（可选）")
    knowledge_base_ids: list[int] | None = Field(
        None, description="知识库 ID 列表（可选，用于 RAG 检索）"
    )
    # P2-4：按请求指定模型（不在允许列表内会退回默认并记指标）
    model_name: str | None = Field(
        None, max_length=50, description="本轮使用的模型（可选，需在允许列表内）"
    )


class AgentChatResponse(BaseModel):
    """Agent 聊天响应"""
    reply: str = Field(..., description="Agent 回复内容")
    tool_calls: list[ToolCallInfo] = Field(
        default_factory=list, description="工具调用记录"
    )
    iterations: int = Field(0, description="LLM 调用次数")
    citations: list[dict] = Field(default_factory=list, description="可验证引用")
    run_id: str | None = None


class AgentStreamEvent(BaseModel):
    """Agent 流式事件（SSE）"""
    event: str = Field(..., description="事件类型：token / tool_call / rag / error / done")
    data: Any = Field(None, description="事件数据")


class ApprovalDecision(BaseModel):
    reason: str | None = Field(None, max_length=1000)


class AgentRunResponse(BaseModel):
    run_id: str
    status: str
    session_id: int | None = None
    model_name: str | None = None
    failure_type: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: float | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost: float = 0.0
    result_summary: str | None = None
    worker_attempts: int = 0
    expires_at: datetime | None = None

    class Config:
        from_attributes = True


class AgentTaskAccepted(BaseModel):
    run_id: str
    session_id: int
    status: str = "pending"


class AgentTaskResumeResponse(BaseModel):
    run_id: str
    status: str


class AgentTaskStatusResponse(AgentRunResponse):
    result: str | None = None


class ApprovalResponse(BaseModel):
    approval_id: str
    run_id: str
    tool_call_id: str
    tool_name: str
    risk_level: str
    status: str
    reason: str | None = None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None

    class Config:
        from_attributes = True
