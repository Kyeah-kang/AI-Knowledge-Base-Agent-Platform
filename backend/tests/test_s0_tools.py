"""S0 calculator resource bounds and truthful tool error contracts (offline)."""

import ast
import json
import math
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.agent import tools

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2+3*4", 14),
        ("-3 // 2", -2),
        ("7 % 3", 1),
        ("+2", 2),
        ("2**10", 1024),
        ("pow(2,10,1000)", 24),
        ("2**-2", 0.25),
        ("round(sin(pi/2), 2)", 1),
        ("log(8, 2)", 3),
        ("min(1,2,3)+ceil(1.2)+floor(2.8)", 5),
        ("abs(-2)", 2),
    ],
)
def test_numeric_operations_remain_compatible(expression, expected):
    assert tools._safe_eval(expression) == pytest.approx(expected)


@pytest.mark.parametrize(
    "expression",
    [
        "True",
        "1j",
        "1e309",
        "1e308*1e308",
        "'x'*999999999",
        "sqrt(-1)",
        "1/0",
        "2**1025",
        "pow(2,1025,3)",
        "9**9**9",
        "pow(2,2,2,2)",
        "pi(1)",
        "(1+2)(3)",
        "round(2, pi)",
        "pow(2, 0.5, 3)",
    ],
)
def test_invalid_or_unbounded_numeric_inputs_are_rejected(expression):
    with pytest.raises(ValueError):
        tools._safe_eval(expression)


def test_calculator_limits_apply_at_direct_entrypoint(monkeypatch):
    assert tools._safe_eval(" " * 999 + "1") == 1
    with pytest.raises(ValueError):
        tools._safe_eval(" " * 1000 + "1")
    assert tools._safe_eval("max(" + ",".join(["1"] * 32) + ")") == 1
    with pytest.raises(ValueError):
        tools._safe_eval("max(" + ",".join(["1"] * 33) + ")")
    assert tools._checked_number((1 << 4096) - 1).bit_length() == 4096
    with pytest.raises(ValueError):
        tools._checked_number(1 << 4096)
    monkeypatch.setattr(tools, "_CALC_MAX_INT_BITS", 16)
    assert tools._safe_eval("255*257") == 65535
    with pytest.raises(ValueError):
        tools._safe_eval("256*256")
    with pytest.raises(ValueError):
        tools._safe_eval("256**2")
    assert tools._safe_eval("2**10") == 1024


def test_ast_node_and_depth_limits_include_the_boundary(monkeypatch):
    expression = "1 + abs(-2)"
    tree = ast.parse(expression, mode="eval")
    count = len(list(ast.walk(tree)))
    monkeypatch.setattr(tools, "_CALC_MAX_NODES", count)
    assert tools._safe_eval(expression) == 3
    monkeypatch.setattr(tools, "_CALC_MAX_NODES", count - 1)
    with pytest.raises(ValueError):
        tools._safe_eval(expression)
    monkeypatch.setattr(tools, "_CALC_MAX_NODES", 128)
    monkeypatch.setattr(tools, "_CALC_MAX_DEPTH", 2)
    assert tools._safe_eval("1") == 1
    with pytest.raises(ValueError):
        tools._safe_eval(expression)


def test_hostile_expressions_are_bounded_in_a_child_process():
    # Even a regression must not hang the pytest process or allocate huge strings.
    code = """
from app.agent.tools import _safe_eval
from time import monotonic
started = monotonic()
for expr in ["9**9**9", "'x'*999999999", "2**(2**32)", "pow(9, 9**9)", "+"*100+"1"]:
    try:
        _safe_eval(expr)
    except (ValueError, SyntaxError):
        pass
    else:
        raise AssertionError("hostile expression accepted")
assert monotonic() - started < 2
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
@pytest.mark.parametrize("expression", ["", " ", "1/0", "sqrt(-1)", "1+", "9**9**9", 1])
async def test_calculator_errors_use_existing_error_envelope(expression):
    result = await tools._execute_calculator({"expression": expression})
    assert tools.tool_error_type(result) == "invalid_arguments"
    assert json.loads(result)["retryable"] is False


@pytest.mark.asyncio
async def test_unknown_and_unregistered_tools_are_policy_errors(monkeypatch):
    call = {"function": {"name": "missing", "arguments": "{}"}}
    assert tools.tool_error_type(await tools.execute_tool(call)) == "policy_blocked"
    monkeypatch.delitem(tools._TOOL_EXECUTORS, "calculator")
    call["function"] = {"name": "calculator", "arguments": '{"expression":"2+3"}'}
    assert tools.tool_error_type(await tools.execute_tool(call)) == "policy_blocked"


def test_error_truncation_preserves_metadata_even_with_tiny_limits():
    for limit in (5, 100, 180):
        result = tools._truncate_result(
            tools._error_result("timeout", "secret-free " * 50, retryable=True), limit
        )
        payload = json.loads(result)
        assert tools.tool_error_type(result) == "timeout"
        assert payload["retryable"] and payload["truncated"]
        assert len(payload["message"]) < 550
        if limit >= 100:
            assert len(result) <= limit
    assert tools.tool_error_type('{"error_type": 1}') is None
    assert tools.tool_error_type("valid success text") is None


@pytest.mark.asyncio
async def test_retrieval_is_scoped_and_no_matches_are_not_execution_errors():
    seen = []

    async def retrieve(**kwargs):
        seen.append(kwargs)
        return {"has_results": False}

    retriever = SimpleNamespace(
        embedder=SimpleNamespace(is_available=True), retrieve_with_details=retrieve
    )
    context = {"retriever": retriever, "document_ids": [3], "tenant_id": 4}
    missing_scope = await tools._execute_knowledge_retrieval(
        {"query": "q"}, {"retriever": retriever}
    )
    assert tools.tool_error_type(missing_scope) == "permission_error"
    assert seen == []
    unavailable = await tools._execute_knowledge_retrieval({"query": "q"}, {"document_ids": [3]})
    assert tools.tool_error_type(unavailable) == "upstream_error"
    empty = await tools._execute_knowledge_retrieval({"query": "q"}, context)
    assert tools.tool_error_type(empty) is None and "未在知识库" in empty
    assert seen == [{"query": "q", "top_k": 5, "document_ids": [3], "tenant_id": 4}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc, error",
    [
        (TimeoutError("private"), "timeout"),
        (httpx.ReadTimeout("private"), "timeout"),
        (httpx.HTTPError("private"), "upstream_error"),
        (RuntimeError("private"), "tool_execution_error"),
    ],
)
async def test_retrieval_failures_are_classified_without_exposing_exceptions(exc, error):
    async def retrieve(**kwargs):
        raise exc

    context = {
        "document_ids": [3],
        "retriever": SimpleNamespace(
            embedder=SimpleNamespace(is_available=True),
            retrieve_with_details=retrieve,
        ),
    }
    result = await tools._execute_knowledge_retrieval({"query": "q"}, context)
    assert tools.tool_error_type(result) == error and "private" not in result


@pytest.mark.asyncio
async def test_upstream_failure_does_not_expose_url_or_credentials(monkeypatch):
    async def fail(*args):
        raise httpx.HTTPError("https://user:private@example.test/?token=private")

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", fail)
    result = await tools.execute_tool(
        {"function": {"name": "calculator", "arguments": '{"expression":"1"}'}}
    )
    assert tools.tool_error_type(result) == "upstream_error"
    assert "private" not in result


def test_nonfinite_and_non_numeric_intermediate_values_are_rejected():
    for value in (math.inf, math.nan, True, "1", 1j):
        with pytest.raises(ValueError):
            tools._checked_number(value)
