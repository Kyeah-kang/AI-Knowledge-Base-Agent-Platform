"""Agent 执行契约。

这些类型先作为工具执行、运行状态和后续审计能力的共同接口，避免各层
自行拼接不一致的字典字段。
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class AgentRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"
    CANCELLED = "cancelled"


class ToolErrorType(StrEnum):
    INVALID_ARGUMENTS = "invalid_arguments"
    POLICY_BLOCKED = "policy_blocked"
    TIMEOUT = "timeout"
    UPSTREAM_ERROR = "upstream_error"
    PERMISSION_ERROR = "permission_error"
    TOOL_EXECUTION_ERROR = "tool_execution_error"


@dataclass(slots=True)
class ToolExecutionResult:
    """一次工具调用的统一结果，供状态、审计和 tracing 复用。"""

    status: str
    tool_name: str
    tool_call_id: str = ""
    result: str = ""
    error_type: ToolErrorType | None = None
    error_message: str | None = None
    retryable: bool = False
    duration_ms: float = 0.0
    truncated: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "tool_name": self.tool_name,
            "tool_call_id": self.tool_call_id,
            "result": self.result,
            "error_type": self.error_type.value if self.error_type else None,
            "error_message": self.error_message,
            "retryable": self.retryable,
            "duration_ms": self.duration_ms,
            "truncated": self.truncated,
        }


@dataclass(slots=True)
class AgentRunResult:
    """Agent 一次运行的统一返回结构。"""

    status: AgentRunStatus
    result: str = ""
    tool_calls: list[ToolExecutionResult] = field(default_factory=list)
    iterations: int = 0
    duration_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost: float = 0.0


@dataclass(slots=True)
class BudgetState:
    """Agent 预算的最小共享表示，后续阶段逐项接入执行器。"""

    llm_calls: int = 0
    tool_calls: int = 0
    elapsed_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    tool_result_chars: int = 0
    estimated_cost: float = 0.0


@dataclass(slots=True)
class ToolCallTrace:
    """工具调用轨迹的内部表示，后续审计表直接映射该结构。"""

    run_id: str
    tool_call_id: str
    tool_name: str
    arguments_hash: str = ""
    status: str = "pending"
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
