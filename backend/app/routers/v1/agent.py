"""
Agent 路由 — 工具调用 + Agent 聊天

POST   /api/v1/agent/chat                      → Agent 聊天（非流式，含工具调用）
GET    /api/v1/agent/chat/stream               → Agent 聊天（SSE 流式）
GET    /api/v1/agent/tools                     → 获取所有可用工具列表
POST   /api/v1/agent/tools                     → 创建新工具（管理员）
PUT    /api/v1/agent/tools/{id}/toggle         → 切换工具启用/禁用（管理员）

与普通聊天的区别：
  普通聊天（/chat）→ 直接调用 LLM，支持 RAG，不支持工具调用
  Agent 聊天（/agent）→ 调用 LLM + 工具执行循环，支持 RAG + 工具调用
"""

import asyncio
import json
import time
from contextlib import aclosing

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, get_vector_db
from app.core.redis_client import redis_manager
from app.core.streaming import ClosingStreamingResponse
from app.models.user import User
from app.routers.v1 import get_current_admin, get_current_user
from app.schemas.agent import (
    AgentChatRequest,
    AgentChatResponse,
    AgentRunResponse,
    AgentTaskAccepted,
    AgentTaskResumeResponse,
    AgentTaskStatusResponse,
    AgentToolCreate,
    AgentToolResponse,
    ApprovalDecision,
    ApprovalResponse,
)
from app.schemas.common import Response
from app.services.agent_run_service import AgentRunService
from app.services.agent_service import AgentService
from app.utils.datetime_utils import utc_now

router = APIRouter(prefix="/agent", tags=["Agent 智能代理"])


def get_agent_service(
    db: AsyncSession = Depends(get_db),
    pg_db: AsyncSession = Depends(get_vector_db),
) -> AgentService:
    """依赖注入：创建 AgentService 实例"""
    return AgentService(db, pg_db)


# ─── Agent 聊天（非流式） ───


@router.post(
    "/chat",
    summary="Agent 对话（非流式）",
    response_model=Response[AgentChatResponse],
)
async def agent_chat(
    request: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    service: AgentService = Depends(get_agent_service),
):
    """
    Agent 聊天 — 支持工具调用 + RAG 知识库检索。

    与普通聊天的区别：
      - Agent 会自动判断是否需要调用工具（联网搜索、计算器、知识库检索）
      - 支持多轮工具调用后再生成最终回答
      - 会返回工具调用记录

    请求体示例：
        {
            "content": "搜索今天的新闻，然后总结给我",
            "session_id": null,       // 不传则自动创建新会话
            "knowledge_base_ids": [1]  // 可选，指定知识库
        }
    """
    result = await service.chat(
        content=request.content,
        user_id=current_user.id,
        session_id=request.session_id,
        system_prompt=request.system_prompt,
        knowledge_base_ids=request.knowledge_base_ids,
        model_name=request.model_name,
    )
    return Response(data=result)


@router.post("/tasks", status_code=202, response_model=Response[AgentTaskAccepted])
async def submit_agent_task(
    request: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    service: AgentService = Depends(get_agent_service),
):
    run = await service.submit_task(
        content=request.content,
        user_id=current_user.id,
        session_id=request.session_id,
        system_prompt=request.system_prompt,
        knowledge_base_ids=request.knowledge_base_ids,
        model_name=request.model_name,
    )
    return Response(
        data=AgentTaskAccepted(
            run_id=run.run_id,
            session_id=run.session_id or 0,
            status=run.status,
        )
    )


@router.get("/tasks/{run_id}", response_model=Response[AgentTaskStatusResponse])
async def get_agent_task(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_task(run_id)
    if run is None or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    await service.expire_pending(run)
    payload = AgentTaskStatusResponse.model_validate(run)
    if run.status == "completed":
        from sqlalchemy import select

        from app.models.chat import ChatMessage

        payload.result = await db.scalar(
            select(ChatMessage.content)
            .where(
                ChatMessage.session_id == run.session_id,
                ChatMessage.role == "assistant",
                ChatMessage.extra_meta["run_id"].as_string() == run.run_id,
            )
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
    return Response(data=payload)


@router.post("/tasks/{run_id}/cancel", response_model=Response[AgentTaskStatusResponse])
async def cancel_agent_task(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_task(run_id)
    if run is None or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    run = await service.runs.request_task_cancel(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    if run.status == "cancelled":
        for approval in await service.runs.list_approvals(run_id):
            current = await service.runs.get_approval(approval.approval_id, lock=True)
            if current is not None and current.status == "waiting_approval":
                current.status = "cancelled"
                current.continuation = None
                current.decided_at = utc_now()
    await db.commit()
    if run.cancel_requested_at is not None:
        await redis_manager.set(f"agent:cancel:{run_id}", "1", expire=600)
    return Response(data=AgentTaskStatusResponse.model_validate(run))


@router.post("/tasks/{run_id}/resume", response_model=Response[AgentTaskResumeResponse])
async def resume_agent_task(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_task(run_id)
    if run is None or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    run = await service.runs.get_task(run_id, lock=True)
    if run is None or run.expires_at is None or run.expires_at <= utc_now():
        raise HTTPException(status_code=409, detail="Agent 任务已过期")
    if run.status == "pending":
        return Response(data=AgentTaskResumeResponse(run_id=run_id, status=run.status))
    if run.status != "failed" or run.failure_type != "state_error" or not run.task_payload:
        raise HTTPException(status_code=409, detail="此 Agent 任务当前不可恢复")
    from app.agent.checkpoint import MySQLCheckpointSaver, checkpoint_cipher
    from app.database.session import MySQLAsyncSessionLocal

    try:
        saver = MySQLCheckpointSaver(MySQLAsyncSessionLocal, checkpoint_cipher())
        saved = await saver.aget_tuple({"configurable": {"thread_id": run_id}})
    except (InvalidToken, ValueError) as exc:
        raise HTTPException(status_code=409, detail="Agent 检查点无法读取") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Agent 检查点服务未配置") from exc
    if saved is None:
        raise HTTPException(status_code=409, detail="Agent 任务没有可用检查点")
    run.status = "pending"
    run.finished_at = None
    run.failure_type = None
    run.cancel_requested_at = None
    run.lease_owner = None
    run.lease_expires_at = None
    await db.commit()
    return Response(data=AgentTaskResumeResponse(run_id=run_id, status=run.status))


# ─── Agent 聊天（SSE 流式） ───


@router.post(
    "/chat/stream",
    summary="Agent 对话（SSE 流式，含工具调用事件）",
)
async def agent_chat_stream(
    request: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    service: AgentService = Depends(get_agent_service),
):
    """
    Agent 流式对话（**POST + JSON body**，P1-12）。

    与 chat 同理：消息内容不再放进 URL，避免进入访问日志与代理日志。

    请求体：
        {"content": "算一下 1024*768", "session_id": 1, "knowledge_base_ids": [2]}

    SSE 事件：
        event: session / rag / tool_call / tool_result / token / done / error
    """

    async def event_generator():
        async with aclosing(
            service.chat_stream(
                content=request.content,
                user_id=current_user.id,
                session_id=request.session_id,
                system_prompt=request.system_prompt,
                knowledge_base_ids=request.knowledge_base_ids,
                model_name=request.model_name,
            )
        ) as events:
            async for event in events:
                yield event

    return ClosingStreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/tools",
    summary="工具列表",
    response_model=Response[list[AgentToolResponse]],
)
async def list_tools(
    enabled_only: bool = Query(True, description="是否只返回已启用的工具"),
    current_user: User = Depends(get_current_user),
    service: AgentService = Depends(get_agent_service),
):
    """获取 Agent 工具列表"""
    tools = await service.list_tools(enabled_only=enabled_only)
    return Response(data=tools)


@router.post(
    "/tools",
    summary="新增工具（无 executor 时仅展示，不交给 LLM）",
    response_model=Response[AgentToolResponse],
)
async def create_tool(
    tool_data: AgentToolCreate,
    current_user: User = Depends(get_current_admin),
    service: AgentService = Depends(get_agent_service),
):
    """创建新工具（管理员权限）"""
    tool = await service.create_tool(tool_data, current_user.id)
    return Response(data=tool)


@router.put(
    "/tools/{tool_id}/toggle",
    summary="启用/禁用工具",
    response_model=Response[AgentToolResponse],
)
async def toggle_tool(
    tool_id: int,
    current_user: User = Depends(get_current_admin),
    service: AgentService = Depends(get_agent_service),
):
    """切换工具启用/禁用状态（管理员权限）"""
    tool = await service.toggle_tool(tool_id, current_user.id)
    return Response(data=tool)


@router.patch("/tools/{tool_id}/schema", response_model=Response[AgentToolResponse])
async def update_tool_schema(
    tool_id: int,
    schema: dict,
    current_user: User = Depends(get_current_admin),
    service: AgentService = Depends(get_agent_service),
):
    return Response(data=await service.update_tool_schema(tool_id, schema, current_user.id))


async def _can_access_run(db, run, user: User) -> bool:
    from sqlalchemy import select

    from app.models.tenant import TenantMembership

    if run.user_id != user.id and not user.is_admin:
        return False
    if run.tenant_id is None:
        return run.user_id == user.id
    return bool(
        await db.scalar(
            select(TenantMembership.id).where(
                TenantMembership.tenant_id == run.tenant_id,
                TenantMembership.user_id == user.id,
                TenantMembership.is_active.is_(True),
            )
        )
    )


@router.get("/runs/{run_id}", response_model=Response[AgentRunResponse])
async def get_agent_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_run(run_id)
    if not run or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 运行不存在")
    await service.expire_pending(run)
    return Response(data=run)


@router.get("/runs/{run_id}/approvals", response_model=Response[list[ApprovalResponse]])
async def list_agent_approvals(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_run(run_id)
    if not run or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 运行不存在")
    await service.expire_pending(run)
    approvals = await service.runs.list_approvals(run_id)
    return Response(data=approvals)


@router.get("/runs/{run_id}/trace", response_model=Response[dict])
async def get_agent_trace(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_run(run_id)
    if not run or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 运行不存在")
    calls = await service.runs.list_tool_calls(run_id)
    await service.expire_pending(run)
    approvals = await service.runs.list_approvals(run_id)
    return Response(
        data={
            "run": AgentRunResponse.model_validate(run).model_dump(mode="json"),
            "input_summary": run.input_summary,
            "prompt_version": run.prompt_version,
            "llm_turns": run.metadata_json.get("llm_turns", []),
            "available_tools": run.metadata_json.get("available_tools", []),
            "answer_summary": run.metadata_json.get("answer_summary"),
            "tool_calls": [
                {
                    "sequence_no": call.sequence_no,
                    "tool_call_id": call.tool_call_id,
                    "tool_name": call.tool_name,
                    "tool_version": call.tool_version,
                    "arguments_summary": call.arguments_summary,
                    "arguments_hash": call.arguments_hash,
                    "result_summary": call.result_summary,
                    "status": call.status,
                    "error_type": call.error_type,
                    "duration_ms": call.duration_ms,
                    "retry_count": call.retry_count,
                    "approval_status": call.approval_status,
                }
                for call in calls
            ],
            "approvals": [
                ApprovalResponse.model_validate(item).model_dump(mode="json", exclude={"reason"})
                for item in approvals
            ],
        }
    )


@router.get("/runs/{run_id}/export", response_model=Response[dict])
async def export_agent_trace(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """导出脱敏执行轨迹，默认只返回摘要和哈希。"""
    return await get_agent_trace(run_id, current_user, db)


async def _decide_approval(
    run_id: str,
    approval_id: str,
    decision: ApprovalDecision,
    approved: bool,
    current_user: User,
    db: AsyncSession,
    agent_service: AgentService | None = None,
):
    service = AgentRunService(db)
    run = await service.runs.get_run(run_id)
    approval = await service.runs.get_approval(approval_id)
    if not run or not approval or approval.run_id != run_id:
        raise HTTPException(status_code=404, detail="审批不存在")
    if not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="审批不存在")
    if approved and agent_service is not None:
        approval = await agent_service.resume_approval(
            run, approval, current_user.id, decision.reason
        )
        return Response(data=approval)
    approval = await service.runs.get_approval(approval_id, lock=True)
    if approval is None:
        raise HTTPException(status_code=404, detail="审批不存在")
    was_pending = approval.status == "waiting_approval"
    approval = await service.decide_approval(
        approval,
        approver_id=current_user.id,
        approved=approved,
        reason=decision.reason,
    )
    if was_pending and approval.status in {"rejected", "expired"}:
        await service.finish_run(
            run,
            status="failed",
            budget={
                "prompt_tokens": run.prompt_tokens,
                "completion_tokens": run.completion_tokens,
                "tool_result_chars": run.tool_result_chars,
                "estimated_cost": run.estimated_cost,
            },
            failure_type="timeout_error" if approval.status == "expired" else "permission_error",
        )
    await db.commit()
    return Response(data=approval)


@router.post(
    "/runs/{run_id}/approvals/{approval_id}/approve", response_model=Response[ApprovalResponse]
)
async def approve_agent_tool(
    run_id: str,
    approval_id: str,
    decision: ApprovalDecision = ApprovalDecision(reason=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
):
    return await _decide_approval(
        run_id, approval_id, decision, True, current_user, db, agent_service
    )


@router.post(
    "/runs/{run_id}/approvals/{approval_id}/reject", response_model=Response[ApprovalResponse]
)
async def reject_agent_tool(
    run_id: str,
    approval_id: str,
    decision: ApprovalDecision = ApprovalDecision(reason=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _decide_approval(run_id, approval_id, decision, False, current_user, db)


@router.post("/runs/{run_id}/cancel", response_model=Response[AgentRunResponse])
async def cancel_agent_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_run(run_id)
    if not run or not await _can_access_run(db, run, current_user):
        raise HTTPException(status_code=404, detail="Agent 运行不存在")
    if run.status == "waiting_approval":
        for approval in await service.runs.list_approvals(run_id):
            locked = await service.runs.get_approval(approval.approval_id, lock=True)
            if locked and locked.status == "waiting_approval":
                locked.status = "cancelled"
                locked.continuation = None
                await service.finish_run(
                    run,
                    status="cancelled",
                    budget={
                        "prompt_tokens": run.prompt_tokens,
                        "completion_tokens": run.completion_tokens,
                        "tool_result_chars": run.tool_result_chars,
                        "estimated_cost": run.estimated_cost,
                    },
                    failure_type="cancelled",
                )
        await db.commit()
    elif run.status == "running":
        if not await redis_manager.set(f"agent:cancel:{run_id}", "1", expire=600):
            raise HTTPException(status_code=503, detail="取消服务不可用")
    return Response(data=run)


@router.get("/runs/{run_id}/replay", response_model=Response[dict])
async def replay_agent_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    trace = await get_agent_trace(run_id, current_user, db)
    data = trace.data or {}
    return Response(
        data={
            "run_id": run_id,
            "mode": "recorded",
            "llm_turns": data.get("llm_turns", []),
            "tool_outputs": [
                {
                    "tool_call_id": call["tool_call_id"],
                    "result_summary": call["result_summary"],
                    "status": call["status"],
                    "error_type": call["error_type"],
                }
                for call in data.get("tool_calls", [])
            ],
            "answer_summary": data.get("answer_summary"),
        }
    )


@router.get("/runs/{run_id}/approvals/{approval_id}/events")
async def stream_approval_status(
    run_id: str,
    approval_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = AgentRunService(db)
    run = await service.runs.get_run(run_id)
    approval = await service.runs.get_approval(approval_id)
    if (
        not run
        or not approval
        or approval.run_id != run_id
        or not await _can_access_run(db, run, current_user)
    ):
        raise HTTPException(status_code=404, detail="审批不存在")

    async def events():
        deadline = time.monotonic() + settings.AGENT_APPROVAL_TTL_SECONDS + 1
        while time.monotonic() < deadline:
            # Start a fresh read transaction to see a decision committed by another worker.
            await db.commit()
            current_run = await service.runs.get_run(run_id)
            if current_run is not None:
                await service.expire_pending(current_run)
            current = await service.runs.get_approval(approval_id)
            if current is None:
                return
            if current.status != "waiting_approval":
                event = "approved" if current.status == "executed" else current.status
                payload = json.dumps(
                    {
                        "status": current.status,
                        "approval_id": approval_id,
                        "run_id": run_id,
                    }
                )
                yield f"event: {event}\ndata: {payload}\n\n"
                return
            await db.commit()
            yield ": waiting for approval\n\n"
            await asyncio.sleep(1)

    return ClosingStreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
