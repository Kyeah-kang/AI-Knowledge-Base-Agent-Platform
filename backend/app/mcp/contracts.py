from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(slots=True)
class MCPToolDescriptor:
    name: str
    version: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool = True
    risk_level: str = "low"
    timeout_seconds: float = 15.0
    max_output_chars: int = 12_000
    allowed_domains: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MCPToolResult:
    name: str
    status: str
    content: str = ""
    error_type: str | None = None
    duration_ms: float = 0.0


class MCPAdapter(Protocol):
    async def discover(self) -> list[MCPToolDescriptor]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> MCPToolResult: ...
