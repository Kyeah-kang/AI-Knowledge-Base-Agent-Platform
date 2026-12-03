"""Agent run、权限、审批、脱敏和工具调用审计服务。"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools import tool_error_type
from app.core import metrics
from app.core.config import settings
from app.core.request_context import get_request_id
from app.database.session import MySQLAsyncSessionLocal
from app.models.agent import AgentTool
from app.models.agent_run import AgentApproval, AgentRun
from app.repositories.agent_repo import AgentToolRepository
from app.repositories.agent_run_repo import AgentRunRepository
from app.services.audit_service import AuditService
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


class AgentPermissionError(Exception):
    pass


class AgentApprovalRequired(Exception):
    def __init__(self, approval: AgentApproval):
        super().__init__("approval required")
        self.approval = approval


class AgentRunService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.runs = AgentRunRepository(db)
        self.tools = AgentToolRepository(db)

    @staticmethod
    def continuation_cipher() -> Fernet:
        digest = hmac.digest(
            settings.JWT_SECRET_KEY.encode(), b"agent-approval-continuation-v1", "sha256"
        )
        return Fernet(base64.urlsafe_b64encode(digest))

    @staticmethod
    def task_cipher() -> MultiFernet:
        from app.agent.checkpoint import checkpoint_cipher

        return checkpoint_cipher()

    @classmethod
    def encrypt_task_data(cls, value: dict[str, Any]) -> str:
        return cls.task_cipher().encrypt(json.dumps(value, ensure_ascii=False).encode()).decode()

    @classmethod
    def decrypt_task_data(cls, value: str) -> dict[str, Any]:
        return json.loads(cls.task_cipher().decrypt(value.encode()))

    @staticmethod
    def redact(value: Any) -> str:
        if isinstance(value, dict):
            safe = {}
            for key, item in value.items():
                if any(word in key.lower() for word in ("token", "secret", "password", "key")):
                    safe[key] = "[REDACTED]"
                else:
                    safe[key] = AgentRunService._redacted_value(item)
            value = safe
        text = json.dumps(
            AgentRunService._redacted_value(value), ensure_ascii=False, sort_keys=True, default=str
        )
        return text[:2000]

    @staticmethod
    def _redacted_value(value: Any) -> Any:
        if isinstance(value, str):
            return {"chars": len(value)}
        if isinstance(value, list):
            return [AgentRunService._redacted_value(item) for item in value[:20]]
        if isinstance(value, dict):
            return {
                key: "[REDACTED]"
                if any(
                    word in key.casefold()
                    for word in (
                        "token",
                        "secret",
                        "password",
                        "key",
                        "authorization",
                        "credential",
                    )
                )
                else AgentRunService._redacted_value(item)
                for key, item in value.items()
            }
        return value

    @staticmethod
    def hash_arguments(arguments: Any) -> str:
        normalized = json.dumps(
            arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        )
        return hashlib.sha256(normalized.encode()).hexdigest()

    async def start_run(
        self,
        *,
        user_id: int,
        tenant_id: int | None,
        session_id: int | None,
        content: str,
        model_name: str | None,
    ) -> AgentRun:
        run = await self.runs.create_run(
            run_id=secrets.token_urlsafe(24),
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=session_id,
            request_id=get_request_id(),
            input_summary=self.redact(content),
            prompt_version=settings.PROMPT_AGENT_VERSION,
            model_name=model_name,
            status="running",
            prompt_tokens=0,
            completion_tokens=0,
            tool_result_chars=0,
            estimated_cost=0.0,
            metadata_json={},
        )
        return run

    async def submit_task(
        self,
        *,
        user_id: int,
        tenant_id: int | None,
        session_id: int,
        content: str,
        system_prompt: str | None,
        knowledge_base_ids: list[int] | None,
        model_name: str | None,
        user_message_id: int,
    ) -> AgentRun:
        payload = {
            "content": content,
            "system_prompt": system_prompt,
            "knowledge_base_ids": knowledge_base_ids or [],
            "model_name": model_name,
            "user_message_id": user_message_id,
        }
        run = await self.start_run(
            user_id=user_id,
            tenant_id=tenant_id,
            session_id=session_id,
            content=content,
            model_name=model_name,
        )
        run.task_type = "long"
        run.status = "pending"
        run.task_payload = self.encrypt_task_data(payload)
        run.expires_at = utc_now() + timedelta(hours=settings.AGENT_TASK_MAX_AGE_HOURS)
        await self.db.flush()
        return run

    async def enqueue_resume(self, run: AgentRun, approval: AgentApproval, call: dict) -> None:
        run.resume_payload = self.encrypt_task_data({"approved_call": call})
        run.status = "pending"
        run.finished_at = None
        run.cancel_requested_at = None
        run.lease_owner = None
        run.lease_expires_at = None
        approval.status = "approved"
        approval.continuation = None
        approval.decided_at = utc_now()
        await self.db.flush()

    async def finish_run(
        self,
        run: AgentRun,
        *,
        status: str,
        budget: dict[str, Any],
        failure_type: str | None = None,
        result_summary: str | None = None,
    ) -> AgentRun:
        now = utc_now()
        duration_ms = (now - run.started_at).total_seconds() * 1000
        if status != "waiting_approval":
            metrics.incr("agent_runs_total", status=status, error=failure_type or "none")
            metrics.observe_ms("agent_run_duration_ms", duration_ms, quantiles=True, status=status)
            metrics.observe_ms("agent_iterations", float(budget.get("llm_calls", 0)), status=status)
            metrics.observe_ms(
                "agent_tools_per_run", float(budget.get("tool_calls", 0)), status=status
            )
            metrics.incr(
                "agent_token_usage", int(budget.get("prompt_tokens", 0)), direction="prompt"
            )
            metrics.incr(
                "agent_token_usage", int(budget.get("completion_tokens", 0)), direction="completion"
            )
            metrics.observe_ms(
                "agent_estimated_cost", float(budget.get("estimated_cost", 0.0)), status=status
            )
            if failure_type == "budget_exceeded":
                metrics.incr("agent_budget_exceeded_total")
        return await self.runs.update_run(
            run,
            status=status,
            finished_at=now,
            duration_ms=duration_ms,
            prompt_tokens=int(budget.get("prompt_tokens", 0)),
            completion_tokens=int(budget.get("completion_tokens", 0)),
            tool_result_chars=int(budget.get("tool_result_chars", 0)),
            estimated_cost=float(budget.get("estimated_cost", 0.0)),
            failure_type=failure_type,
            result_summary=result_summary
            if result_summary is not None
            else getattr(run, "result_summary", None),
            task_payload=None
            if status in {"completed", "cancelled", "stopped"}
            else getattr(run, "task_payload", None),
            resume_payload=None
            if status != "waiting_approval"
            else getattr(run, "resume_payload", None),
        )

    async def authorize(
        self, tool: AgentTool, *, user_id: int, role: str, scopes: set[str]
    ) -> None:
        if tool.disabled_at is not None or not tool.enabled:
            raise AgentPermissionError("工具已禁用")
        allowed_roles = set(tool.allowed_roles or [])
        allowed_scopes = set(tool.allowed_scopes or [])
        if allowed_roles and role not in allowed_roles:
            raise AgentPermissionError("用户角色无权使用此工具")
        if allowed_scopes and not allowed_scopes.issubset(scopes):
            raise AgentPermissionError("用户 scope 无权使用此工具")

    async def require_approval(
        self,
        *,
        run_id: str,
        tool_call_id: str,
        tool: AgentTool,
        user_id: int,
        tenant_id: int | None,
        arguments: Any,
        continuation: dict | None = None,
    ) -> AgentApproval:
        approval = await self.runs.create_approval(
            approval_id=secrets.token_urlsafe(20),
            run_id=run_id,
            tool_call_id=tool_call_id,
            tenant_id=tenant_id,
            requester_id=user_id,
            continuation=self.continuation_cipher()
            .encrypt(json.dumps(continuation).encode())
            .decode()
            if continuation
            else None,
            tool_name=tool.name,
            arguments_summary=self.redact(arguments),
            arguments_hash=self.hash_arguments(arguments),
            risk_level=tool.risk_level,
            status="waiting_approval",
            created_at=utc_now(),
            expires_at=utc_now() + timedelta(seconds=settings.AGENT_APPROVAL_TTL_SECONDS),
        )
        metrics.incr("agent_approval_total", status="waiting")
        return approval

    async def approval_callback(self, *, run_id: str, user_id: int, tenant_id: int | None):
        async def callback(
            tool_call: dict, arguments: Any, policy: dict, continuation: dict | None = None
        ) -> str:
            approval = await self.require_approval(
                run_id=run_id,
                tool_call_id=tool_call.get("id", ""),
                tool=type(
                    "ToolPolicy",
                    (),
                    {
                        "name": tool_call.get("function", {}).get("name", ""),
                        "risk_level": policy.get("risk_level", "high"),
                    },
                )(),
                user_id=user_id,
                tenant_id=tenant_id,
                arguments=arguments,
                continuation=continuation,
            )
            return approval.approval_id

        return callback

    async def expire_pending(self, run: AgentRun) -> None:
        if run.status != "waiting_approval":
            return
        now = utc_now()
        for approval in await self.runs.list_approvals(run.run_id):
            if approval.status != "waiting_approval" or approval.expires_at > now:
                continue
            current = await self.runs.get_approval(approval.approval_id, lock=True)
            if current is None or current.status != "waiting_approval":
                continue
            current.status = "expired"
            current.continuation = None
            current.decided_at = now
            await self.finish_run(
                run,
                status="failed",
                failure_type="timeout_error",
                budget={
                    "prompt_tokens": run.prompt_tokens,
                    "completion_tokens": run.completion_tokens,
                    "tool_result_chars": run.tool_result_chars,
                    "estimated_cost": run.estimated_cost,
                },
            )
            await self.db.commit()

    async def decide_approval(
        self, approval: AgentApproval, *, approver_id: int, approved: bool, reason: str | None
    ) -> AgentApproval:
        now = utc_now()
        if approval.status != "waiting_approval":
            return approval
        if approval.expires_at <= now:
            approval.status = "expired"
        else:
            approval.status = "approved" if approved else "rejected"
        if approval.status != "approved":
            approval.continuation = None
        approval.approver_id = approver_id
        approval.reason = reason
        approval.decided_at = now
        await self.db.flush()
        metrics.observe_ms(
            "agent_approval_wait_ms",
            (now - approval.created_at).total_seconds() * 1000
            if getattr(approval, "created_at", None)
            else 0,
            status=approval.status,
        )
        metrics.incr("agent_approval_total", status=approval.status)
        return approval

    def trace_callback(self, run: AgentRun, policies: dict | None = None):
        sequence = int((run.metadata_json or {}).get("tool_sequence", 0))

        async def trace(
            kind, payload, *, call=None, tools=None, started_at=None, execution_id=None
        ):
            nonlocal sequence
            metadata = dict(run.metadata_json or {})
            if kind == "llm_turn":
                turns = list(metadata.get("llm_turns", []))
                turns.append(
                    {
                        "type": payload.get("type"),
                        "summary": self.redact(payload.get("content", "")),
                        "tool_names": [
                            item["function"]["name"] for item in payload.get("tool_calls", [])
                        ],
                    }
                )
                metadata["llm_turns"] = turns
                metadata["available_tools"] = [item["function"]["name"] for item in (tools or [])]
            elif kind == "tool_call":
                sequence += 1
                metadata["tool_sequence"] = sequence
                await self.trace_tool(
                    run, sequence, call, payload, started_at, policies or {}, execution_id
                )
            else:
                metadata["answer_summary"] = self.redact(payload)
            run.metadata_json = metadata
            if kind != "answer":
                await self.db.commit()

        return trace

    async def trace_tool(
        self,
        run: AgentRun,
        sequence: int,
        call: dict,
        result: str,
        started_at: datetime,
        policies: dict,
        execution_id: str | None,
    ) -> None:
        function = call.get("function", {})
        name = function.get("name", "")
        raw = function.get("arguments", "")
        try:
            arguments = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            arguments = raw
        error = tool_error_type(result)
        status = (
            "waiting_approval"
            if error == "approval_required"
            else "failed"
            if error
            else "completed"
        )
        finished = utc_now()
        duration_ms = (finished - started_at).total_seconds() * 1000
        if execution_id and await self.runs.has_execution(execution_id):
            return
        await self.record_tool_call(
            audit_user_id=run.user_id,
            run_id=run.run_id,
            sequence_no=sequence,
            tool_call_id=str(call.get("id") or f"call_{sequence}")[:128],
            tool_name=name[:100],
            tool_version=policies.get(name, {}).get("version", 1),
            arguments_summary=self.redact(arguments),
            arguments_hash=self.hash_arguments(arguments),
            result_summary=self.redact(result),
            status=status,
            error_type=error,
            started_at=started_at,
            finished_at=finished,
            duration_ms=duration_ms,
            requires_approval=error == "approval_required",
            approval_status=status
            if error == "approval_required"
            else "approved"
            if execution_id
            else None,
            idempotency_key=execution_id,
        )
        if execution_id and execution_id.startswith("approval:") and status == "completed":
            approval_id = execution_id.split(":", 1)[1]
            approval = await self.runs.get_approval(approval_id, lock=True)
            if approval is not None and approval.status == "approved":
                approval.status = "executed"
                approval.decided_at = utc_now()
                await self.db.flush()
        metrics.incr("agent_tool_calls_total", status=status, error=error or "none")
        metrics.observe_ms("agent_tool_duration_ms", duration_ms, status=status)

    async def record_tool_call(self, *, audit_user_id=None, **kwargs):
        call = await self.runs.create_tool_call(**kwargs)
        await AuditService(self.db).record(
            "agent.tool_call",
            user_id=audit_user_id,
            resource_type="agent_run",
            detail={
                "run_id": kwargs.get("run_id"),
                "tool_name": kwargs.get("tool_name"),
                "arguments_hash": kwargs.get("arguments_hash"),
                "status": kwargs.get("status"),
            },
        )
        return call


async def expire_agent_approvals() -> None:
    """Expire abandoned approvals in bounded batches."""
    while True:
        await asyncio.sleep(60)
        try:
            async with asyncio.timeout(10), MySQLAsyncSessionLocal() as db:
                service = AgentRunService(db)
                run_ids = list(
                    await db.scalars(
                        select(AgentApproval.run_id)
                        .where(
                            AgentApproval.status == "waiting_approval",
                            AgentApproval.expires_at <= utc_now(),
                        )
                        .order_by(AgentApproval.expires_at)
                        .limit(100)
                    )
                )
                for run_id in dict.fromkeys(run_ids):
                    run = await service.runs.get_run(run_id)
                    if run is not None:
                        await service.expire_pending(run)
        except Exception as exc:
            logger.warning("Agent 审批清理失败 error=%s", type(exc).__name__)
