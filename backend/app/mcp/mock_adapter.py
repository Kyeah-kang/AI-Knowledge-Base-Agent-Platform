import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.agent.tools import _error_result, _truncate_result, _validate_schema, execute_tool
from app.mcp.contracts import MCPAdapter, MCPToolDescriptor, MCPToolResult
from app.utils.datetime_utils import utc_now


class MockMCPAdapter:
    """Deterministic MCP adapter used by tests and offline evaluation."""

    def __init__(
        self,
        descriptors: list[MCPToolDescriptor],
        executors: dict[str, Callable[[dict[str, Any]], Awaitable[str]]],
    ) -> None:
        self.descriptors = {item.name: item for item in descriptors}
        self.executors = executors

    async def discover(self) -> list[MCPToolDescriptor]:
        return list(self.descriptors.values())

    async def call(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        descriptor = self.descriptors.get(name)
        if descriptor is None or name not in self.executors:
            return MCPToolResult(name, "failed", error_type="tool_selection_error")
        errors = _validate_schema(arguments, descriptor.input_schema)
        if errors:
            return MCPToolResult(name, "failed", error_type="argument_validation_error")
        started = time.perf_counter()
        try:
            content = await asyncio.wait_for(
                self.executors[name](arguments), timeout=descriptor.timeout_seconds
            )
        except TimeoutError:
            return MCPToolResult(
                name,
                "failed",
                error_type="timeout_error",
                duration_ms=(time.perf_counter() - started) * 1000,
            )
        return MCPToolResult(
            name,
            "completed",
            content=_truncate_result(content, descriptor.max_output_chars),
            duration_ms=(time.perf_counter() - started) * 1000,
        )


async def execute_local_mcp(
    adapter: MCPAdapter,
    call: dict,
    context: dict,
    *,
    allowed_tools: set[str],
    audit: Callable[..., Awaitable[None]],
) -> str:
    """Execute a discovered read-only mock through the Agent's existing tool gates."""
    name = call["function"]["name"]
    started = utc_now()
    descriptor = next((item for item in await adapter.discover() if item.name == name), None)
    if descriptor is None or name not in allowed_tools or not descriptor.read_only:
        result = _error_result("policy_blocked", "模拟工具未授权")
    else:

        async def invoke(arguments, _context):
            output = await adapter.call(name, arguments)
            if output.error_type:
                return _error_result(output.error_type, "模拟工具调用失败")
            return output.content

        policy = dict(context.get("tool_policies", {}).get(name, {}))
        policy.update(
            definition={
                "type": "function",
                "function": {
                    "name": name,
                    "description": descriptor.description,
                    "parameters": descriptor.input_schema,
                },
            },
            schema_version=2,
            risk_level="high"
            if "high" in {policy.get("risk_level"), descriptor.risk_level}
            else descriptor.risk_level,
            timeout_ms=min(
                policy.get("timeout_ms", 120_000), max(1, int(descriptor.timeout_seconds * 1000))
            ),
            max_output_chars=min(
                policy.get("max_output_chars", 12_000), descriptor.max_output_chars
            ),
        )
        result = await execute_tool(
            call,
            context
            | {
                "registry_loaded": True,
                "tool_policies": {name: policy},
                "local_executors": {name: invoke},
            },
        )
    await audit("tool_call", result, call=call, started_at=started)
    return result
