"""Encrypted MySQL persistence for LangGraph checkpoints."""

import base64
import hashlib
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

from cryptography.fernet import Fernet, MultiFernet
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    PendingWrite,
    RunnableConfig,
)
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models.agent_run import AgentCheckpoint, AgentCheckpointWrite, AgentRun
from app.utils.datetime_utils import utc_now

_EPHEMERAL_STATE_KEYS = {"pg_db", "trace_callback", "approval_callback"}


def _serializable(value: Any, key: str | None = None) -> Any:
    if key in _EPHEMERAL_STATE_KEYS or callable(value):
        return None
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if isinstance(value, dict):
        return {
            item_key: _serializable(item_value)
            for item_key, item_value in value.items()
            if item_key not in _EPHEMERAL_STATE_KEYS and not callable(item_value)
        }
    if isinstance(value, (list, tuple)):
        return [_serializable(item) for item in value]
    return repr(value)


class LostTaskLease(RuntimeError):
    """A worker no longer owns the task lease required to save a checkpoint."""


def checkpoint_cipher() -> MultiFernet:
    key = settings.AGENT_CHECKPOINT_ENCRYPTION_KEY.strip()
    if not key:
        raise RuntimeError("AGENT_CHECKPOINT_ENCRYPTION_KEY is required for durable Agent tasks")
    try:
        return MultiFernet([Fernet(item.strip().encode("ascii")) for item in key.split(",")])
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("AGENT_CHECKPOINT_ENCRYPTION_KEY must be a Fernet key") from exc


class MySQLCheckpointSaver(BaseCheckpointSaver):
    """Persist checkpoints and LangGraph pending writes as encrypted MySQL rows."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        cipher: Fernet | MultiFernet,
        *,
        run_id: str | None = None,
        lease_owner: str | None = None,
        lease_version: int | None = None,
    ) -> None:
        super().__init__()
        self.sessions = sessions
        self.cipher = cipher
        self.run_id = run_id
        self.lease_owner = lease_owner
        self.lease_version = lease_version

    @staticmethod
    def _identity(config: RunnableConfig) -> tuple[str, str, str | None]:
        configurable = config.get("configurable", {})
        thread_id = configurable.get("thread_id")
        if not thread_id:
            raise ValueError("LangGraph checkpoint config requires thread_id")
        return (
            str(thread_id),
            str(configurable.get("checkpoint_ns", "")),
            configurable.get("checkpoint_id"),
        )

    def _pack(self, value: Any) -> tuple[str, bytes]:
        value = _serializable(value)
        type_tag, payload = self.serde.dumps_typed(value)
        envelope = json.dumps(
            {
                "type": type_tag,
                "payload": base64.b64encode(payload).decode("ascii"),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        return type_tag, self.cipher.encrypt(envelope)

    def _unpack(self, encrypted: bytes) -> Any:
        envelope = json.loads(self.cipher.decrypt(encrypted))
        payload = base64.b64decode(envelope["payload"], validate=True)
        return self.serde.loads_typed((envelope["type"], payload))

    @staticmethod
    def _sanitize_checkpoint(checkpoint: Checkpoint) -> Checkpoint:
        safe = _serializable(checkpoint)
        if not isinstance(safe, dict):
            raise TypeError("checkpoint must serialize to a mapping")
        channels = safe.get("channel_values", {})
        safe["channel_values"] = channels if isinstance(channels, dict) else {}
        return cast(Checkpoint, safe)

    async def _assert_lease(self, db: AsyncSession) -> None:
        if self.run_id is None:
            return
        run = await db.scalar(
            select(AgentRun)
            .where(AgentRun.run_id == self.run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            run is None
            or run.status != "running"
            or run.lease_owner != self.lease_owner
            or run.lease_version != self.lease_version
            or run.lease_expires_at is None
            or run.lease_expires_at <= utc_now()
            or run.cancel_requested_at is not None
        ):
            raise LostTaskLease(f"run {self.run_id} lease is no longer valid")

    async def execute_step(self, step_id, call, context, executor) -> str:
        from app.agent.tools import _WRITE_EXECUTORS, tool_call_fingerprint

        name = call["function"]["name"]
        if context["tool_policies"].get(name, {}).get("executor_name", name) in _WRITE_EXECUTORS:
            return json.dumps(
                {"error_type": "policy_blocked", "message": "写操作需要外部幂等与对账支持"}
            )
        fingerprint = tool_call_fingerprint(
            call, tenant_id=context["tenant_id"], session_id=context["session_id"]
        )
        step = hashlib.sha256(f"{step_id}:{fingerprint}".encode()).hexdigest()
        query = select(AgentCheckpointWrite).where(
            AgentCheckpointWrite.thread_id == self.run_id,
            AgentCheckpointWrite.checkpoint_ns == "tool_results",
            AgentCheckpointWrite.checkpoint_id == step,
        )
        async with self.sessions() as db, db.begin():
            await self._assert_lease(db)
            row = await db.scalar(query)
            if row is not None:
                return self._unpack(row.value_data)
        result = await executor(call, context)
        async with self.sessions() as db, db.begin():
            await self._assert_lease(db)
            value_type, value_data = self._pack(result)
            db.add(
                AgentCheckpointWrite(
                    thread_id=self.run_id,
                    checkpoint_ns="tool_results",
                    checkpoint_id=step,
                    task_id=step,
                    write_index=0,
                    channel="result",
                    value_type=value_type,
                    value_data=value_data,
                )
            )
        return result

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id, checkpoint_ns, checkpoint_id = self._identity(config)
        async with self.sessions() as db:
            query = select(AgentCheckpoint).where(
                AgentCheckpoint.thread_id == thread_id,
                AgentCheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                query = query.where(AgentCheckpoint.checkpoint_id == checkpoint_id)
            else:
                query = query.order_by(
                    AgentCheckpoint.created_at.desc(), AgentCheckpoint.id.desc()
                ).limit(1)
            row = await db.scalar(query)
            if row is None:
                return None
            rows = await db.scalars(
                select(AgentCheckpointWrite)
                .where(
                    AgentCheckpointWrite.thread_id == thread_id,
                    AgentCheckpointWrite.checkpoint_ns == checkpoint_ns,
                    AgentCheckpointWrite.checkpoint_id == row.checkpoint_id,
                )
                .order_by(AgentCheckpointWrite.task_id, AgentCheckpointWrite.write_index)
            )
            writes: list[PendingWrite] = [
                (item.task_id, item.channel, self._unpack(item.value_data)) for item in rows
            ]
            restored_config = cast(
                RunnableConfig,
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": row.checkpoint_id,
                    }
                },
            )
            parent_config = None
            if row.parent_checkpoint_id:
                parent_config = cast(
                    RunnableConfig,
                    {
                        "configurable": {
                            "thread_id": thread_id,
                            "checkpoint_ns": checkpoint_ns,
                            "checkpoint_id": row.parent_checkpoint_id,
                        }
                    },
                )
            return CheckpointTuple(
                restored_config,
                self._unpack(row.checkpoint_data),
                self._unpack(row.metadata_data),
                parent_config,
                writes,
            )

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        async with self.sessions() as db:
            query = select(AgentCheckpoint)
            if config is not None:
                thread_id, checkpoint_ns, _ = self._identity(config)
                query = query.where(
                    AgentCheckpoint.thread_id == thread_id,
                    AgentCheckpoint.checkpoint_ns == checkpoint_ns,
                )
            if before is not None:
                before_thread, before_ns, before_id = self._identity(before)
                before_row = await db.scalar(
                    select(AgentCheckpoint).where(
                        AgentCheckpoint.thread_id == before_thread,
                        AgentCheckpoint.checkpoint_ns == before_ns,
                        AgentCheckpoint.checkpoint_id == before_id,
                    )
                )
                if before_row is not None:
                    query = query.where(AgentCheckpoint.created_at < before_row.created_at)
            query = query.order_by(AgentCheckpoint.created_at.desc(), AgentCheckpoint.id.desc())
            if limit is not None:
                query = query.limit(limit)
            for row in (await db.scalars(query)).all():
                metadata = self._unpack(row.metadata_data)
                if filter and any(metadata.get(key) != value for key, value in filter.items()):
                    continue
                cfg = cast(
                    RunnableConfig,
                    {
                        "configurable": {
                            "thread_id": row.thread_id,
                            "checkpoint_ns": row.checkpoint_ns,
                            "checkpoint_id": row.checkpoint_id,
                        }
                    },
                )
                parent = None
                if row.parent_checkpoint_id:
                    parent = cast(
                        RunnableConfig,
                        {
                            "configurable": {
                                "thread_id": row.thread_id,
                                "checkpoint_ns": row.checkpoint_ns,
                                "checkpoint_id": row.parent_checkpoint_id,
                            }
                        },
                    )
                yield CheckpointTuple(cfg, self._unpack(row.checkpoint_data), metadata, parent, [])

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        thread_id, checkpoint_ns, _ = self._identity(config)
        checkpoint_id = str(checkpoint["id"])
        parent_id = config.get("configurable", {}).get("checkpoint_id")
        checkpoint_type, checkpoint_data = self._pack(self._sanitize_checkpoint(checkpoint))
        _, metadata_data = self._pack(dict(metadata))
        async with self.sessions() as db, db.begin():
            await self._assert_lease(db)
            row = await db.scalar(
                select(AgentCheckpoint)
                .where(
                    AgentCheckpoint.thread_id == thread_id,
                    AgentCheckpoint.checkpoint_ns == checkpoint_ns,
                    AgentCheckpoint.checkpoint_id == checkpoint_id,
                )
                .with_for_update()
            )
            values = {
                "parent_checkpoint_id": parent_id,
                "checkpoint_type": checkpoint_type,
                "checkpoint_data": checkpoint_data,
                "metadata_data": metadata_data,
                "created_at": utc_now(),
            }
            if row is None:
                db.add(
                    AgentCheckpoint(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        **values,
                    )
                )
            else:
                for key, value in values.items():
                    setattr(row, key, value)
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id, checkpoint_ns, checkpoint_id = self._identity(config)
        if checkpoint_id is None:
            raise ValueError("checkpoint_id is required when storing pending writes")
        async with self.sessions() as db, db.begin():
            await self._assert_lease(db)
            for index, (channel, value) in enumerate(writes):
                write_index = WRITES_IDX_MAP.get(channel, index)
                row = await db.scalar(
                    select(AgentCheckpointWrite)
                    .where(
                        AgentCheckpointWrite.thread_id == thread_id,
                        AgentCheckpointWrite.checkpoint_ns == checkpoint_ns,
                        AgentCheckpointWrite.checkpoint_id == checkpoint_id,
                        AgentCheckpointWrite.task_id == task_id,
                        AgentCheckpointWrite.write_index == write_index,
                    )
                    .with_for_update()
                )
                value_type, value_data = self._pack(value)
                if row is None:
                    db.add(
                        AgentCheckpointWrite(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            checkpoint_id=checkpoint_id,
                            task_id=task_id,
                            task_path=task_path,
                            write_index=write_index,
                            channel=channel,
                            value_type=value_type,
                            value_data=value_data,
                            created_at=utc_now(),
                        )
                    )
                elif channel in WRITES_IDX_MAP:
                    row.value_type = value_type
                    row.value_data = value_data
                    row.task_path = task_path

    async def adelete_thread(self, thread_id: str) -> None:
        async with self.sessions() as db, db.begin():
            await db.execute(
                delete(AgentCheckpointWrite).where(AgentCheckpointWrite.thread_id == thread_id)
            )
            await db.execute(delete(AgentCheckpoint).where(AgentCheckpoint.thread_id == thread_id))
