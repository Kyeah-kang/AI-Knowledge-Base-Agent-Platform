import json

import pytest

from app.agent.tools import execute_tool

pytestmark = pytest.mark.unit


def _error_type(result: str) -> str:
    return json.loads(result)["error_type"]


@pytest.mark.asyncio
async def test_tool_arguments_must_be_json_object():
    result = await execute_tool({"function": {"name": "calculator", "arguments": "[1, 2]"}})
    assert _error_type(result) == "invalid_arguments"


@pytest.mark.asyncio
async def test_tool_arguments_require_declared_fields():
    result = await execute_tool(
        {
            "function": {
                "name": "calculator",
                "arguments": json.dumps({"expression": "1+1", "extra": True}),
            }
        }
    )
    assert _error_type(result) == "invalid_arguments"
    assert "extra" in result


@pytest.mark.asyncio
async def test_tool_arguments_enforce_ranges_and_required_fields():
    missing = await execute_tool({"function": {"name": "web_search", "arguments": "{}"}})
    too_many = await execute_tool(
        {
            "function": {
                "name": "web_search",
                "arguments": json.dumps({"query": "x", "max_results": 21}),
            }
        }
    )
    assert _error_type(missing) == "invalid_arguments"
    assert _error_type(too_many) == "invalid_arguments"


@pytest.mark.asyncio
async def test_valid_calculator_arguments_reach_executor():
    result = await execute_tool(
        {"function": {"name": "calculator", "arguments": '{"expression":"2+3"}'}}
    )
    assert result == "2+3 = 5"
