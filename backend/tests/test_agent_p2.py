import pytest
from cryptography.fernet import Fernet

from app.agent.checkpoint import MySQLCheckpointSaver, checkpoint_cipher
from app.core.config import settings
from app.mcp.contracts import MCPToolDescriptor
from app.mcp.mock_adapter import MockMCPAdapter, execute_local_mcp

pytestmark = pytest.mark.unit


def test_agent_eval_dataset_is_versioned_and_loadable():
    from scripts.evaluate_agent import load_tasks

    tasks = load_tasks(__import__("pathlib").Path("data/eval/agent_tasks.jsonl"))
    assert len(tasks) >= 10
    assert len({task["id"] for task in tasks}) == len(tasks)


def test_checkpoint_cipher_requires_configured_key(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", "")
    with pytest.raises(RuntimeError):
        checkpoint_cipher()


def test_checkpoint_cipher_rejects_invalid_key(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", "invalid")
    with pytest.raises(RuntimeError):
        checkpoint_cipher()


def test_checkpoint_serializer_drops_ephemeral_and_handles_unknown_values(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    saver = MySQLCheckpointSaver(None, checkpoint_cipher())
    packed_type, packed = saver._pack(
        {"callback": lambda: None, "object": object(), "values": [1, 2]}
    )
    unpacked = saver._unpack(packed)
    assert packed_type == "msgpack"
    assert "callback" not in unpacked
    assert unpacked["values"] == [1, 2]
    with pytest.raises(ValueError):
        saver._identity({"configurable": {}})
    with pytest.raises(TypeError):
        saver._sanitize_checkpoint([])


@pytest.mark.asyncio
async def test_checkpoint_lease_without_run_is_local_only(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    saver = MySQLCheckpointSaver(None, checkpoint_cipher())
    await saver._assert_lease(None)


@pytest.mark.asyncio
async def test_task_worker_can_be_disabled(monkeypatch):
    from app.services.agent_task_worker import AgentTaskWorker

    monkeypatch.setattr(settings, "AGENT_TASK_WORKER_ENABLED", False)
    await AgentTaskWorker().run()


@pytest.mark.asyncio
async def test_mock_mcp_validates_schema_and_truncates_result():
    async def executor(arguments):
        return "result-value"

    adapter = MockMCPAdapter(
        [
            MCPToolDescriptor(
                name="mock_lookup",
                version="1",
                description="mock",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string", "maxLength": 10}},
                    "required": ["query"],
                },
                max_output_chars=4,
            )
        ],
        {"mock_lookup": executor},
    )
    good = await adapter.call("mock_lookup", {"query": "ok"})
    bad = await adapter.call("mock_lookup", {"query": "x" * 11})
    assert good.status == "completed"
    assert good.content.startswith("resu")
    assert bad.error_type == "argument_validation_error"


@pytest.mark.asyncio
async def test_mock_mcp_uses_agent_permission_and_audit():
    from unittest.mock import AsyncMock

    executor = AsyncMock(return_value="answer")
    audit = AsyncMock()
    name = "mock_lookup"
    adapter = MockMCPAdapter(
        [
            MCPToolDescriptor(
                name,
                "1",
                "Local lookup",
                {"type": "object", "properties": {}},
            )
        ],
        {name: executor},
    )
    call = {"function": {"name": name, "arguments": "{}"}}
    context = {"tool_policies": {name: {"allowed_roles": ["admin"]}}, "user_role": "user"}
    result = await execute_local_mcp(adapter, call, context, allowed_tools={name}, audit=audit)
    assert "permission_error" in result
    executor.assert_not_awaited()
    audit.assert_awaited_once()
    assert (
        await execute_local_mcp(
            adapter,
            call,
            context | {"user_role": "admin"},
            allowed_tools={name},
            audit=audit,
        )
        == "answer"
    )
    assert "policy_blocked" in await execute_local_mcp(
        adapter, call, context, allowed_tools=set(), audit=audit
    )
