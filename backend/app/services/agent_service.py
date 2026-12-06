"""
Agent 业务逻辑层 — 工具调用 + RAG 融合 + Agent 循环

核心职责：
  1. 管理工具注册表（从数据库加载启用的工具）
  2. 编排 Agent 循环（思考-行动-观察）
  3. Agent 与 RAG 融合（知识库检索作为工具）
  4. 维护会话历史（复用已有聊天会话）
  5. 支持非流式和流式两种输出模式

与现有系统的关系：
  - 复用 ChatSession / ChatMessage 存储对话记录
  - 复用 RAG 组件（Retriever）进行知识库检索
  - 复用 LLMService 调用大模型
  - Agent 聊天可以作为"增强版聊天"在已有会话中使用
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from typing import Any

import anyio
from cryptography.fernet import InvalidToken
from sqlalchemy import String, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import budget_exceeded, execute_tool_node, run_agent, summarize_without_tools
from app.agent.state import get_default_state
from app.agent.tools import (
    get_tool_definitions,
)
from app.core import metrics
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.redis_client import redis_manager
from app.core.request_context import get_request_id
from app.models.agent_run import AgentApproval, AgentRun
from app.models.chat import ChatMessage
from app.models.tenant import TenantMembership
from app.models.user import User
from app.prompts import registry, scrub_output, wrap_context
from app.rag.citations import citations_for_prompt, validate_citations
from app.rag.contracts import RetrievalResult
from app.rag.embeddings import EmbeddingService
from app.rag.retriever import Retriever
from app.rag.vector_store import VectorStore
from app.repositories.agent_repo import AgentToolRepository
from app.repositories.chat_repo import ChatMessageRepository, ChatSessionRepository
from app.repositories.document_repo import DocumentRepository
from app.repositories.knowledge_base_repo import KnowledgeBaseRepository
from app.schemas.agent import (
    AgentChatResponse,
    AgentToolResponse,
    ToolCallInfo,
)
from app.services.agent_lock_service import (
    AgentSessionBusy,
    AgentSessionLock,
    AgentSessionUnavailable,
)
from app.services.agent_run_service import AgentRunService
from app.services.llm_service import LLMService, require_allowed_model, resolve_model_name
from app.services.message_context import load_history
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


class AgentService:
    """
    Agent 业务服务

    整合 LLM 调用、工具执行、RAG 检索、会话管理。
    """

    def __init__(self, db: AsyncSession, pg_db: AsyncSession | None = None):
        """
        参数：
            db: MySQL 异步会话（业务数据）
            pg_db: PostgreSQL 异步会话（向量数据，可选）
        """
        self.db = db
        self.pg_db = pg_db

        # 数据访问层
        self.session_repo = ChatSessionRepository(db)
        self.message_repo = ChatMessageRepository(db)
        self.tool_repo = AgentToolRepository(db)
        self.run_service = AgentRunService(db)
        self.kb_repo = KnowledgeBaseRepository(db)
        self.doc_repo = DocumentRepository(db) if pg_db else None

        # LLM 服务
        self.llm = LLMService()

        # RAG 组件（仅当 pg_db 可用时）
        self._rag_retriever: Retriever | None = None
        if pg_db is not None:
            embedder = EmbeddingService()
            vector_store = VectorStore(pg_db)
            self._rag_retriever = Retriever(embedder, vector_store)

        # 初始化：从数据库加载已启用的工具
        self._sync_tools = False
        self._last_retrieval_result: RetrievalResult | None = None
        self._active_run_id: str | None = None
        self._lease_lost = False
        self._policies: dict[str, dict[str, Any]] = {}

    async def _ensure_tools_synced(self) -> None:
        """
        确保数据库中的工具定义已同步到 agent/tools.py 的动态注册表。

        只在首次调用时同步一次。
        """
        if self._sync_tools:
            return
        self._policies = await self._tool_policies()
        self._sync_tools = True

    async def _tool_policies(self) -> dict[str, dict[str, Any]]:
        if not hasattr(self, "tool_repo"):
            return {}
        tools = await self.tool_repo.get_all_tools()
        return {
            tool.name: {
                "enabled": tool.enabled and tool.disabled_at is None,
                "version": tool.version,
                "schema_version": tool.schema_version,
                "executor_name": tool.executor_name or tool.name,
                "definition": await self.tool_repo.tool_to_definition(tool),
                "risk_level": tool.risk_level,
                "timeout_ms": tool.timeout_ms,
                "max_output_chars": tool.max_output_chars,
                "retry_policy": tool.retry_policy,
                "requires_confirmation": tool.requires_confirmation,
                "allowed_roles": tool.allowed_roles or [],
                "allowed_scopes": tool.allowed_scopes or [],
                "idempotent": tool.idempotent,
            }
            for tool in tools
        }

    async def _identity(self, user_id: int, tenant_id: int | None) -> tuple[str, list[str]]:
        if not hasattr(self, "db"):
            return "user", []
        user = await self.db.get(User, user_id)
        if user is None or not user.is_active:
            raise AppException(403, "用户不可用", http_status_code=403)
        membership = (
            await self.db.execute(
                select(
                    TenantMembership.role,
                    literal_column("tenant_memberships.department", String()),
                ).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == user_id,
                    TenantMembership.is_active.is_(True),
                )
            )
        ).one_or_none()
        scopes = []
        if membership is not None:
            tenant_role, department = membership
            scopes.extend([f"tenant:{tenant_id}", f"tenant_role:{tenant_role}"])
            if department:
                scopes.append(f"department:{department}")
        return ("admin" if user.is_admin else "user"), scopes

    async def _publish_run(self, run: AgentRun) -> None:
        await self.db.commit()
        self._active_run_id = run.run_id

    @asynccontextmanager
    async def _track_run(self):
        if not hasattr(self, "run_service"):
            yield
            return
        parent = asyncio.current_task()
        if parent is None:
            raise RuntimeError("Agent execution requires an asyncio task")
        cancelled = False

        async def watch_cancel():
            nonlocal cancelled
            while True:
                await asyncio.sleep(0.25)
                run_id = self._active_run_id
                if run_id is not None:
                    if await redis_manager.get(f"agent:cancel:{run_id}") == "1":
                        cancelled = True
                        parent.cancel()
                        return

        watcher = asyncio.create_task(watch_cancel())
        try:
            yield
            await self.db.commit()
        except (asyncio.CancelledError, GeneratorExit, Exception) as exc:
            with anyio.CancelScope(shield=True):
                run_id = self._active_run_id
                if run_id is not None and not self._lease_lost:
                    await self.db.rollback()
                    persisted = await self.run_service.runs.get_run(run_id)
                    if persisted is not None and persisted.status == "running":
                        status = (
                            "cancelled"
                            if cancelled
                            else "stopped"
                            if isinstance(exc, asyncio.CancelledError | GeneratorExit)
                            else "failed"
                        )
                        error = (
                            "cancelled"
                            if status != "failed"
                            else (
                                "timeout_error"
                                if isinstance(exc, TimeoutError)
                                else "upstream_error"
                                if getattr(exc, "code", 0) == 502
                                else "state_error"
                            )
                        )
                        await self.run_service.finish_run(
                            persisted, status=status, budget={}, failure_type=error
                        )
                        await self.db.commit()
            if cancelled:
                parent.uncancel()
                raise AppException(409, "Agent 运行已取消", http_status_code=409) from exc
            raise
        finally:
            self._active_run_id = None
            self._lease_lost = False
            watcher.cancel()
            with anyio.CancelScope(shield=True):
                await asyncio.gather(watcher, return_exceptions=True)

    @asynccontextmanager
    async def _session_guard(
        self, session_id: int | None, user_id: int, *, new_content: str | None = None
    ):
        if not hasattr(self, "run_service"):
            yield session_id
            return
        if session_id is None:
            session = await self.session_repo.create(
                user_id=user_id,
                title=(new_content or "")[:50],
                model_name=settings.LLM_MODEL_NAME,
            )
            session_id = session.id
        elif not await self.session_repo.verify_owner(session_id, user_id):
            raise AppException(404, "会话不存在", http_status_code=404)
        lock = AgentSessionLock(await self._resolve_tenant_id(user_id), session_id)
        try:
            await lock.acquire()
        except AgentSessionUnavailable as exc:
            raise AppException(503, "会话锁服务暂不可用", http_status_code=503) from exc
        except AgentSessionBusy as exc:
            raise AppException(409, "当前会话已有 Agent 运行", http_status_code=409) from exc
        try:
            async with asyncio.timeout(settings.AGENT_MAX_TOTAL_SECONDS):
                yield session_id
        except TimeoutError as exc:
            raise AppException(504, "Agent 运行超时", http_status_code=504) from exc
        finally:
            with anyio.CancelScope(shield=True):
                await lock.release()

    # ─── 工具管理 ───

    async def list_tools(self, enabled_only: bool = True) -> list[AgentToolResponse]:
        """获取工具列表"""
        if enabled_only:
            tools = await self.tool_repo.get_enabled_tools()
        else:
            tools = await self.tool_repo.get_all_tools()
        return [AgentToolResponse.model_validate(t) for t in tools]

    async def toggle_tool(self, tool_id: int, actor_id: int | None = None) -> AgentToolResponse:
        """切换工具启用/禁用状态"""
        tool = await self.tool_repo.toggle_enabled(tool_id, actor_id)
        if not tool:
            raise AppException(code=404, message="工具不存在")
        # 重置同步标记，下次 Agent 调用时重新加载
        self._sync_tools = False
        return AgentToolResponse.model_validate(tool)

    async def create_tool(self, tool_data, actor_id: int | None = None) -> AgentToolResponse:
        """创建新工具"""
        tool = await self.tool_repo.create_tool(
            name=tool_data.name,
            display_name=tool_data.display_name,
            description=tool_data.description,
            params_schema=tool_data.params_schema,
            version=tool_data.version,
            executor_name=tool_data.executor_name,
            risk_level=tool_data.risk_level,
            timeout_ms=tool_data.timeout_ms,
            max_output_chars=tool_data.max_output_chars,
            requires_confirmation=tool_data.requires_confirmation,
            allowed_roles=tool_data.allowed_roles,
            allowed_scopes=tool_data.allowed_scopes,
            idempotent=tool_data.idempotent,
            retry_policy=tool_data.retry_policy,
            schema_version=tool_data.schema_version,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self._sync_tools = False
        return AgentToolResponse.model_validate(tool)

    async def update_tool_schema(
        self, tool_id: int, schema: dict, actor_id: int
    ) -> AgentToolResponse:
        if schema.get("type") != "object" or not isinstance(schema.get("properties", {}), dict):
            raise AppException(422, "工具参数 schema 必须描述 JSON 对象")
        tool = await self.tool_repo.update_schema(tool_id, schema, actor_id)
        if tool is None:
            raise AppException(404, "工具不存在")
        self._sync_tools = False
        return AgentToolResponse.model_validate(tool)

    # ─── Agent 聊天（非流式） ───

    async def chat(
        self,
        content: str,
        user_id: int,
        session_id: int | None = None,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
    ) -> AgentChatResponse:
        async with self._session_guard(session_id, user_id, new_content=content) as guarded_session:
            async with self._track_run():
                return await self._chat(
                    content, user_id, guarded_session, system_prompt, knowledge_base_ids, model_name
                )

    async def submit_task(
        self,
        content: str,
        user_id: int,
        session_id: int | None = None,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
    ) -> AgentRun:
        if not settings.AGENT_TASK_WORKER_ENABLED:
            raise AppException(503, "Agent 长任务未启用", http_status_code=503)
        if not settings.AGENT_CHECKPOINT_ENCRYPTION_KEY:
            raise AppException(503, "Agent 长任务加密密钥未配置", http_status_code=503)
        await self._ensure_tools_synced()
        if session_id is not None:
            session = await self.session_repo.verify_owner(session_id, user_id)
            if session is None:
                raise AppException(404, "会话不存在", http_status_code=404)
        else:
            session = await self.session_repo.create(
                user_id=user_id,
                title=content[:50],
                model_name=resolve_model_name(model_name),
            )
            session_id = session.id
        tenant_id = await self._resolve_tenant_id(user_id)
        await self._identity(user_id, tenant_id)
        model_name = resolve_model_name(model_name or getattr(session, "model_name", None))
        if knowledge_base_ids:
            await self._resolve_document_ids(knowledge_base_ids, user_id)
        user_message = await self.message_repo.create(
            session_id=session_id,
            role="user",
            content=content,
        )
        await self.session_repo.touch(session_id)
        run = await self.run_service.submit_task(
            user_id=user_id,
            tenant_id=tenant_id,
            session_id=session_id,
            content=content,
            system_prompt=system_prompt,
            knowledge_base_ids=knowledge_base_ids,
            model_name=resolve_model_name(model_name),
            user_message_id=user_message.id,
        )
        await self.db.commit()
        return run

    async def run_task(self, run_id: str, *, lease_owner: str, lease_version: int) -> AgentRun:
        run = await self.run_service.runs.get_task(run_id)
        if run is None or run.task_payload is None:
            raise AppException(404, "Agent 任务不存在", http_status_code=404)
        payload = self.run_service.decrypt_task_data(run.task_payload)
        resume_data = (
            self.run_service.decrypt_task_data(run.resume_payload) if run.resume_payload else None
        )
        from app.agent.checkpoint import MySQLCheckpointSaver, checkpoint_cipher
        from app.database.session import MySQLAsyncSessionLocal

        saver = MySQLCheckpointSaver(
            MySQLAsyncSessionLocal,
            checkpoint_cipher(),
            run_id=run.run_id,
            lease_owner=lease_owner,
            lease_version=lease_version,
        )
        if run.session_id is None or run.user_id is None:
            raise AppException(409, "Agent 任务缺少会话或用户上下文", http_status_code=409)
        async with self._session_guard(run.session_id, run.user_id):
            await self._chat(
                payload["content"],
                run.user_id,
                run.session_id,
                payload.get("system_prompt"),
                payload.get("knowledge_base_ids"),
                payload.get("model_name"),
                existing_run=run,
                existing_user_message_id=payload["user_message_id"],
                checkpoint_saver=saver,
                resume_input=resume_data,
            )
            await self.db.commit()
        return run

    async def _chat(
        self,
        content: str,
        user_id: int,
        session_id: int | None = None,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
        *,
        existing_run: AgentRun | None = None,
        existing_user_message_id: int | None = None,
        checkpoint_saver=None,
        resume_input: dict | None = None,
    ) -> AgentChatResponse:
        """
        Agent 聊天入口（非流式）。

        流程：
          1. 创建/复用会话
          2. 保存用户消息
          3. 加载历史消息
          4. 构建 system prompt（含 RAG 上下文）
          5. 运行 Agent 循环（思考-行动-观察）
          6. 保存 AI 回复
          7. 返回结果
        """
        # 1. 确保工具同步
        await self._ensure_tools_synced()

        # 2. 会话管理
        if session_id:
            session = await self.session_repo.verify_owner(session_id, user_id)
            if not session:
                raise AppException(code=404, message="会话不存在")
        else:
            session = await self.session_repo.create(
                user_id=user_id,
                title=content[:50],
                model_name=settings.LLM_MODEL_NAME,
            )
            session_id = session.id

        # 3. 保存用户消息
        model_name = (
            require_allowed_model(existing_run.model_name)
            if existing_run is not None
            else resolve_model_name(model_name or getattr(session, "model_name", None))
        )
        if existing_user_message_id is None:
            user_msg = await self.message_repo.create(
                session_id=session_id,
                role="user",
                content=content,
            )
            await self.session_repo.touch(session_id)
        else:
            existing_message = await self.db.get(ChatMessage, existing_user_message_id)
            if (
                existing_message is None
                or existing_message.session_id != session_id
                or existing_message.role != "user"
            ):
                raise AppException(409, "Agent 任务输入消息不存在", http_status_code=409)
            user_msg = existing_message

        # 4. 加载历史消息（排除刚保存的当前消息，否则它会进 prompt 两次）
        history = await load_history(self.message_repo, session_id, current_message_id=user_msg.id)

        # 5. 先把知识库展开成文档范围（P0-3）：同一份范围同时用于
        #    "注入 system prompt 的上下文" 和 "工具能不能检索、能检索什么"
        document_ids = await self._resolve_document_ids(knowledge_base_ids, user_id)
        tenant_id = await self._resolve_tenant_id(user_id)
        user_role, user_scopes = await self._identity(user_id, tenant_id)
        run_service = getattr(self, "run_service", None)
        run = existing_run
        if run is not None and tenant_id != run.tenant_id:
            raise AppException(403, "运行租户已变更")
        if run is None and run_service is not None:
            run = await run_service.start_run(
                user_id=user_id,
                tenant_id=tenant_id,
                session_id=session_id,
                content=content,
                model_name=resolve_model_name(model_name),
            )

        if run is not None:
            await self._publish_run(run)

        saved_checkpoint = None
        if checkpoint_saver is not None and run is not None:
            saved_checkpoint = await checkpoint_saver.aget_tuple(
                {
                    "configurable": {"thread_id": run.run_id},
                }
            )
        if saved_checkpoint is None:
            rag_context = await self._retrieve_rag_context(
                query=content,
                knowledge_base_ids=knowledge_base_ids,
                user_id=user_id,
                document_ids=document_ids,
                tenant_id=tenant_id,
            )
            retrieval = getattr(self, "_last_retrieval_result", None)
            if retrieval is not None and not retrieval.has_evidence:
                refusal = self._retrieval_refusal(retrieval)
                if checkpoint_saver is not None:
                    await checkpoint_saver._assert_lease(self.db)
                await self.message_repo.create(
                    session_id=session_id,
                    role="assistant",
                    content=refusal,
                    **(
                        {"extra_meta": {"run_id": run.run_id}}
                        if existing_run is not None and run
                        else {}
                    ),
                )
                if run_service is not None and run is not None:
                    await run_service.finish_run(
                        run,
                        status="completed",
                        budget={},
                        result_summary=run_service.redact(refusal),
                    )
                return AgentChatResponse(
                    reply=refusal,
                    tool_calls=[],
                    iterations=0,
                    citations=[],
                    run_id=run.run_id if run else None,
                )
            effective_system_prompt = self._build_rag_system_prompt(
                rag_context, system_prompt, getattr(self, "_last_citations", [])
            )
            messages = self.llm.build_messages(content, history, effective_system_prompt)
        else:
            channels = saved_checkpoint.checkpoint.get("channel_values", {})
            self._last_citations = channels.get("citations", [])
            messages = []

        # 7. 运行 Agent 循环
        logger.info(f"Agent chat 开始（会话 #{session_id}，历史 {len(history)} 条）")

        trace = (
            run_service.trace_callback(run, getattr(self, "_policies", None))
            if run_service and run
            else None
        )
        runtime_input = await self._checkpoint_runtime_input(
            checkpoint_saver,
            resume_input,
            run,
            user_id,
            tenant_id,
            session_id,
            document_ids,
            knowledge_base_ids,
            user_role,
            user_scopes,
            trace,
            saved_checkpoint,
        )
        agent_result = await run_agent(
            messages=messages,
            model_name=model_name,
            pg_db=self.pg_db,
            knowledge_base_ids=knowledge_base_ids,
            document_ids=document_ids,
            tenant_id=tenant_id,
            session_id=session_id,
            user_id=user_id,
            tool_policies=getattr(self, "_policies", None),
            user_role=user_role,
            user_scopes=user_scopes,
            request_id=get_request_id(),
            trace_callback=trace,
            citations=getattr(self, "_last_citations", []),
            approval_callback=(
                await run_service.approval_callback(
                    run_id=run.run_id, user_id=user_id, tenant_id=tenant_id
                )
                if run_service is not None and run is not None
                else None
            ),
            checkpointer=checkpoint_saver,
            run_id=run.run_id if checkpoint_saver is not None and run is not None else None,
            resume_input=runtime_input,
        )

        result_text = scrub_output(agent_result.get("result", ""))
        citations = getattr(self, "_last_citations", [])
        valid, invalid = validate_citations(result_text, citations)
        retries = 0
        while (
            checkpoint_saver is None
            and citations
            and not valid
            and agent_result.get("status", "completed") == "completed"
            and retries < settings.CITATION_MAX_RETRIES
        ):
            retries += 1
            metrics.incr("citation_validation_total", status="retry")
            retry_prompt = f"{effective_system_prompt}\n\n上一版引用编号无效：{invalid}。请只使用有效引用编号重新回答。"
            messages = self.llm.build_messages(content, history, retry_prompt)
            agent_result = await run_agent(
                messages=messages,
                model_name=model_name,
                pg_db=self.pg_db,
                knowledge_base_ids=knowledge_base_ids,
                document_ids=document_ids,
                tenant_id=tenant_id,
                session_id=session_id,
                user_id=user_id,
                tool_policies=getattr(self, "_policies", None),
                user_role=user_role,
                user_scopes=user_scopes,
                request_id=get_request_id(),
                trace_callback=trace,
                citations=citations,
                approval_callback=(
                    await run_service.approval_callback(
                        run_id=run.run_id, user_id=user_id, tenant_id=tenant_id
                    )
                    if run_service is not None and run is not None
                    else None
                ),
            )
            result_text = scrub_output(agent_result.get("result", ""))
            valid, invalid = validate_citations(result_text, citations)
        if citations and not valid and agent_result.get("status", "completed") == "completed":
            agent_result.update(status="failed", error_type="citation_error")
            metrics.incr("citation_validation_total", status="failed")
            result_text = "无法生成带有有效资料引用的回答。"
        elif citations:
            metrics.incr("citation_validation_total", status="ok")
        tool_calls_list = agent_result.get("intermediate_steps", [])
        iterations = agent_result.get("iterations", 0)
        run_status = agent_result.get("status", "completed")
        if checkpoint_saver is not None:
            await checkpoint_saver._assert_lease(self.db)
        if run_service is not None and run is not None and trace is not None:
            await trace("answer", result_text)
            await run_service.finish_run(
                run,
                status=run_status,
                budget=agent_result.get("budget", {}),
                failure_type=None if run_status == "completed" else agent_result.get("error_type"),
                result_summary=run_service.redact(result_text)
                if run_status == "completed"
                else None,
            )

        if run_status != "completed":
            return AgentChatResponse(
                reply=result_text,
                tool_calls=[],
                iterations=iterations,
                citations=citations,
                run_id=run.run_id if run else None,
            )

        # 7. 保存 AI 回复
        try:
            if run_status != "completed":
                return AgentChatResponse(
                    reply=result_text,
                    tool_calls=[],
                    iterations=iterations,
                    citations=citations,
                    run_id=run.run_id if run else None,
                )
            await self.message_repo.create(
                session_id=session_id,
                role="assistant",
                content=result_text,
                extra_meta={
                    "citations": citations,
                    "agent_status": run_status,
                    "run_id": run.run_id if run else None,
                },
            )
        except TypeError:
            await self.message_repo.create(
                session_id=session_id, role="assistant", content=result_text
            )

        # 8. 提取工具调用记录
        tool_call_infos = []
        for step in tool_calls_list:
            if step.get("type") == "tool_call":
                tool_call_infos.append(
                    ToolCallInfo(
                        name=step.get("function", ""),
                        arguments=step.get("arguments", ""),
                        result="",  # 非流式不返回具体结果
                        tool_call_id="",
                    )
                )

        logger.info(
            f"Agent chat 完成（会话 #{session_id}，"
            f"{iterations} 轮迭代，{len(tool_call_infos)} 次工具调用）"
        )

        return AgentChatResponse(
            reply=result_text,
            tool_calls=tool_call_infos,
            iterations=iterations,
            citations=citations,
            run_id=run.run_id if run else None,
        )

    async def _checkpoint_runtime_input(
        self,
        checkpoint_saver,
        resume_data: dict | None,
        run: AgentRun | None,
        user_id: int,
        tenant_id: int | None,
        session_id: int,
        document_ids: list[int],
        knowledge_base_ids: list[int] | None,
        user_role: str,
        user_scopes: list[str],
        trace,
        saved_checkpoint=None,
    ) -> dict | None:
        if checkpoint_saver is None:
            return None
        resumed = {
            "status": "running",
            "started_at": time.monotonic()
            - (
                saved_checkpoint.checkpoint.get("channel_values", {})
                .get("budget", {})
                .get("elapsed_ms", 0)
                / 1000
                if saved_checkpoint is not None
                else 0
            ),
            "pg_db": self.pg_db,
            "trace_callback": trace,
            "tool_policies": getattr(self, "_policies", {}),
            "registry_loaded": getattr(self, "_policies", None) is not None,
            "user_id": user_id,
            "tenant_id": tenant_id,
            "session_id": session_id,
            "document_ids": document_ids,
            "knowledge_base_ids": knowledge_base_ids or [],
            "user_role": user_role,
            "user_scopes": user_scopes,
            "request_id": get_request_id(),
            "citations": (
                saved_checkpoint.checkpoint.get("channel_values", {}).get("citations", [])
                if saved_checkpoint is not None
                else getattr(self, "_last_citations", [])
            ),
            "approval_callback": (
                await self.run_service.approval_callback(
                    run_id=run.run_id,
                    user_id=user_id,
                    tenant_id=tenant_id,
                )
                if run is not None and hasattr(self, "run_service")
                else None
            ),
        }
        if resume_data:
            call = resume_data["call"]
            policy = self._policies.get(call["function"]["name"], {})
            if not policy.get("enabled") or policy.get("version") != resume_data["version"]:
                raise AppException(409, "审批所绑定的工具版本已变更")

            resumed["approved_call"] = {
                "call": call,
                "approval_id": resume_data.get("approval_id"),
                "approval_grant": (
                    call.get("id"),
                    call.get("function", {}).get("name"),
                    call.get("function", {}).get("arguments"),
                ),
            }
        return resumed

    # ─── Agent 聊天（流式） ───

    async def chat_stream(
        self,
        content: str,
        user_id: int,
        session_id: int | None = None,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
    ) -> AsyncGenerator[str]:
        """
        SSE 流式 Agent 对话（对外入口）。

        与 chat_service 同理：StreamingResponse 已经开始输出后再抛异常不会变成
        HTTP 错误，只会断流。这里统一把异常翻译成 `event: error` + `event: done`。
        """
        try:
            async with (
                self._session_guard(session_id, user_id, new_content=content) as guarded_session,
                self._track_run(),
                aclosing(
                    self._stream_events(
                        content,
                        user_id,
                        guarded_session,
                        system_prompt,
                        knowledge_base_ids,
                        model_name,
                    )
                ) as events,
            ):
                if session_id is None and guarded_session is not None:
                    yield (
                        "event: session\ndata: "
                        + json.dumps({"session_id": guarded_session})
                        + "\n\n"
                    )
                async for event in events:
                    yield event
            metrics.incr("agent_stream_total", status="ok")
        except asyncio.CancelledError:
            # Includes cancellation in _session_guard, before _track_run exists.
            with anyio.CancelScope(shield=True):
                await self.db.rollback()
                if self.pg_db is not None:
                    await self.pg_db.rollback()
            raise
        except AppException as exc:
            metrics.incr("agent_stream_total", status="error")
            logger.warning("Agent 流式对话失败：%s", exc.message)
            yield self._sse_error(exc.message, exc.code)
            yield self._sse_done(
                status="cancelled" if exc.message == "Agent 运行已取消" else "failed"
            )
        except Exception:
            metrics.incr("agent_stream_total", status="error")
            logger.exception("Agent 流式对话出现未预期异常")
            yield self._sse_error("服务暂时不可用，请稍后重试", 500)
            yield self._sse_done()

    async def _stream_events(
        self,
        content: str,
        user_id: int,
        session_id: int | None = None,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
    ) -> AsyncGenerator[str]:
        """
        Agent 聊天入口（流式 SSE）。

        SSE 事件格式：
          event: tool_call
          data: {"name": "web_search", "arguments": "..."}

          event: token
          data: {"token": "正"}

          event: done
          data: {"iterations": 3, "tool_calls_count": 2}

        流程：
          阶段 1（非流式）：工具调用阶段 — 执行完所有工具调用
          阶段 2（流式）：最终 LLM 回答逐 token 推送
        """
        # 1. 确保工具同步
        await self._ensure_tools_synced()

        # 2. 会话管理
        if session_id:
            session = await self.session_repo.verify_owner(session_id, user_id)
            if not session:
                yield 'event: error\ndata: {"message": "会话不存在"}\n\n'
                return
        else:
            session = await self.session_repo.create(
                user_id=user_id,
                title=content[:50],
                model_name=settings.LLM_MODEL_NAME,
            )
            session_id = session.id
            yield f'event: session\ndata: {{"session_id": {session_id}}}\n\n'

        # 3. 保存用户消息
        model_name = resolve_model_name(model_name or getattr(session, "model_name", None))
        user_msg = await self.message_repo.create(
            session_id=session_id,
            role="user",
            content=content,
        )
        # 会话列表按 updated_at 排序；不更新它，刚聊过的会话永远排不到最前（P1-4）
        await self.session_repo.touch(session_id)

        # 4. 加载历史消息（排除刚保存的当前消息，否则它会进 prompt 两次）
        history = await load_history(self.message_repo, session_id, current_message_id=user_msg.id)

        # 5. 先把知识库展开成文档范围（P0-3）
        document_ids = await self._resolve_document_ids(knowledge_base_ids, user_id)
        tenant_id = await self._resolve_tenant_id(user_id)
        stream_run_service = getattr(self, "run_service", None)
        stream_run = None
        if stream_run_service is not None:
            stream_run = await stream_run_service.start_run(
                user_id=user_id,
                tenant_id=tenant_id,
                session_id=session_id,
                content=content,
                model_name=resolve_model_name(model_name),
            )

        if stream_run is not None:
            await self._publish_run(stream_run)
            yield "event: run\ndata: " + json.dumps({"run_id": stream_run.run_id}) + "\n\n"

        # 6. RAG 检索（注入 system prompt）
        rag_context = await self._retrieve_rag_context(
            query=content,
            knowledge_base_ids=knowledge_base_ids,
            user_id=user_id,
            document_ids=document_ids,
            tenant_id=tenant_id,
        )
        retrieval = getattr(self, "_last_retrieval_result", None)
        if retrieval is not None and not retrieval.has_evidence:
            refusal = self._retrieval_refusal(retrieval)
            await self.message_repo.create(
                session_id=session_id,
                role="assistant",
                content=refusal,
            )
            if stream_run_service and stream_run:
                await stream_run_service.finish_run(stream_run, status="completed", budget={})
                await self.db.commit()
            yield f"event: refusal\ndata: {json.dumps({'message': refusal, 'reason': retrieval.rejection_reason}, ensure_ascii=False)}\n\n"
            yield self._sse_done(status="completed")
            return
        if rag_context:
            yield (
                "event: rag\ndata: "
                f"{json.dumps({'context_length': len(rag_context), 'citations': getattr(self, '_last_citations', [])}, ensure_ascii=False)}\n\n"
            )

        effective_system_prompt = self._build_rag_system_prompt(
            rag_context, system_prompt, getattr(self, "_last_citations", [])
        )

        # 7. 运行 Agent 循环（P1-6：真流式）
        messages = self.llm.build_messages(content, history, effective_system_prompt)
        logger.info(f"Agent stream 开始（会话 #{session_id}）")

        current_messages = list(messages)
        tool_calls_count = 0
        iterations = 0
        max_iterations = settings.AGENT_MAX_ITERATIONS
        full_reply = ""
        user_role, user_scopes = await self._identity(user_id, tenant_id)
        policies = getattr(self, "_policies", None)
        state = get_default_state(
            status="running",
            started_at=time.monotonic(),
            model_name=model_name,
            session_id=session_id,
            tenant_id=tenant_id,
            user_id=user_id,
            user_role=user_role,
            user_scopes=user_scopes,
            request_id=get_request_id(),
            tool_policies=policies or {},
            registry_loaded=policies is not None,
            pg_db=getattr(self, "pg_db", None),
            document_ids=document_ids,
            knowledge_base_ids=knowledge_base_ids,
            citations=getattr(self, "_last_citations", []),
            approval_callback=(
                await stream_run_service.approval_callback(
                    run_id=stream_run.run_id,
                    user_id=user_id,
                    tenant_id=tenant_id,
                )
                if stream_run_service and stream_run
                else None
            ),
            trace_callback=(
                stream_run_service.trace_callback(stream_run, policies)
                if stream_run_service and stream_run
                else None
            ),
        )
        budget = state["budget"]
        stream_status = "running"
        stream_error_type = None
        stream_tool_results = []
        stream_started = state["started_at"]

        for iteration in range(1, max_iterations + 1):
            if time.monotonic() - stream_started > settings.AGENT_MAX_TOTAL_SECONDS:
                stream_status = "failed"
                stream_error_type = "budget_exceeded"
                break
            definitions = get_tool_definitions(state)
            budget["llm_calls"] += 1
            budget["prompt_tokens"] += LLMService.count_tokens(
                json.dumps([current_messages, definitions])
            )
            if budget_exceeded(budget):
                stream_status = "failed"
                stream_error_type = "budget_exceeded"
                break
            iterations = iteration
            pending_tool_calls: list[dict] = []
            turn_text_parts: list[str] = []

            # 一次流式调用同时拿到"回答片段"和"工具调用"：
            # 模型想回答 → token 边生成边推给前端（真流式）；
            # 模型想调工具 → 流结束后收齐参数再去执行。
            async for kind, payload in self.llm.chat_with_tools_stream(
                current_messages,
                definitions,
                model=model_name,
            ):
                if kind == "token":
                    turn_text_parts.append(payload)
                    full_reply += payload
                    yield (
                        f"event: token\n"
                        f"data: {json.dumps({'token': payload}, ensure_ascii=False)}\n\n"
                    )
                elif kind == "tool_calls":
                    pending_tool_calls = payload

            budget["completion_tokens"] += LLMService.count_tokens(
                "".join(turn_text_parts) + json.dumps(pending_tool_calls)
            )
            if budget_exceeded(budget):
                stream_status = "failed"
                stream_error_type = "budget_exceeded"
                break
            if callback := state.get("trace_callback"):
                await callback(
                    "llm_turn",
                    {
                        "type": "tool_calls" if pending_tool_calls else "text",
                        "content": "".join(turn_text_parts),
                        "tool_calls": pending_tool_calls,
                    },
                    tools=definitions,
                )
            if not pending_tool_calls:
                # 没有工具调用 = 这一轮就是最终回答，直接结束
                break

            # 推送 assistant 的 tool_calls 消息（content 可能为空）
            assistant_msg: dict = {
                "role": "assistant",
                "content": "".join(turn_text_parts) or None,
            }
            openai_tool_calls: list[dict] = []
            for tc in pending_tool_calls:
                openai_tool_calls.append(
                    {
                        "id": tc.get("id", f"call_{iteration}_{len(openai_tool_calls)}"),
                        "type": "function",
                        "function": {
                            "name": tc["function"]["name"],
                            "arguments": tc["function"]["arguments"],
                        },
                    }
                )
                # 推送工具调用事件给客户端
                yield (
                    f"event: tool_call\n"
                    f"data: {json.dumps({'name': tc['function']['name'], 'arguments': tc['function']['arguments'], 'tool_call_id': openai_tool_calls[-1]['id']}, ensure_ascii=False)}\n\n"
                )
                if stream_status == "failed":
                    break
            assistant_msg["tool_calls"] = openai_tool_calls
            current_messages.append(assistant_msg)

            state["iteration"] = iteration
            state["tool_calls"] = openai_tool_calls
            state["messages"] = current_messages
            batch = await execute_tool_node(state)
            current_messages.extend(batch["messages"])
            stream_status = batch["status"]
            stream_error_type = batch.get("error_type")
            if (
                stream_status == "waiting_approval"
                and stream_run is not None
                and stream_run_service is not None
            ):
                await stream_run_service.finish_run(stream_run, status=stream_status, budget=budget)
                await self.db.commit()
            calls_by_id = {call["id"]: call for call in openai_tool_calls}
            for result in batch["tool_results"]:
                result_text = result["result"]
                tool_call_id = result["tool_call_id"]
                call = calls_by_id[tool_call_id]
                name = call["function"]["name"]
                error_type = result.get("error_type")
                if error_type == "approval_required":
                    approval_id = json.loads(result_text).get("approval_id")
                    yield (
                        "event: approval_required\ndata: "
                        + json.dumps(
                            {
                                "name": name,
                                "tool_call_id": tool_call_id,
                                "approval_id": approval_id,
                                "run_id": stream_run.run_id if stream_run else None,
                            }
                        )
                        + "\n\n"
                    )
                tool_calls_count += 1
                tool_payload = {
                    "name": name,
                    "result": result_text[:200],
                    "tool_call_id": tool_call_id,
                    "status": (
                        "waiting_approval"
                        if error_type == "approval_required"
                        else "failed"
                        if error_type
                        else "completed"
                    ),
                    "error_type": error_type,
                }
                stream_tool_results.append(tool_payload)
                yield (
                    "event: tool_result\ndata: "
                    + json.dumps(tool_payload, ensure_ascii=False)
                    + "\n\n"
                )

            if stream_status in {"failed", "waiting_approval"}:
                break

        if stream_status == "failed":
            stream_error_type = stream_error_type or "state_error"
            yield self._sse_error(
                "Agent 执行已终止",
                429 if stream_error_type in {"budget_exceeded", "duplicate_call"} else 500,
                stream_error_type,
            )

        # 6.5 达到上限仍未拿到正文 → 强制一次不带工具的总结（P0-4）
        #     原来的实现在这里只推一条 error 事件，用户看到的是"没有回答"。
        if not full_reply and stream_status == "running":
            metrics.incr("agent_max_iterations_total")
            logger.warning("Agent 达到最大迭代次数（%s），触发兜底总结", max_iterations)
            full_reply = await summarize_without_tools(
                current_messages, max_iterations, model_name=model_name
            )
            yield (
                f"event: token\ndata: {json.dumps({'token': full_reply}, ensure_ascii=False)}\n\n"
            )

        if stream_status == "running":
            stream_status = "completed"

        # 7. 保存 AI 回复
        citations = getattr(self, "_last_citations", [])
        if stream_status == "completed":
            valid, _ = validate_citations(full_reply, citations)
            if citations and not valid:
                metrics.incr("citation_validation_total", status="failed")
                if stream_run is not None and stream_run_service is not None:
                    await stream_run_service.finish_run(
                        stream_run, status="failed", budget=budget, failure_type="citation_error"
                    )
                    await self.db.commit()
                yield self._sse_error("无法生成带有有效资料引用的回答", 422, "citation_error")
                yield self._sse_done()
                return
        saved_reply = full_reply or (
            "工具调用等待人工审批。"
            if stream_status == "waiting_approval"
            else "Agent 执行失败。"
            if stream_status == "failed"
            else ""
        )
        if saved_reply:
            try:
                await self.message_repo.create(
                    session_id=session_id,
                    role="assistant",
                    content=saved_reply,
                    extra_meta={
                        "citations": citations,
                        "agent_status": stream_status,
                        "run_id": stream_run.run_id if stream_run else None,
                        "tool_calls": stream_tool_results,
                    },
                )
            except TypeError:
                await self.message_repo.create(
                    session_id=session_id, role="assistant", content=saved_reply
                )

        if stream_run_service is not None and stream_run is not None:
            if callback := state.get("trace_callback"):
                await callback("answer", full_reply)
            await stream_run_service.finish_run(
                stream_run,
                status=stream_status,
                budget=budget | {"llm_calls": iterations, "tool_calls": tool_calls_count},
                failure_type=stream_error_type if stream_status == "failed" else None,
            )

        if stream_run is not None:
            await self.db.commit()

        # 8. 发送结束信号
        yield (
            f"event: done\n"
            f"data: {json.dumps({'iterations': iterations, 'tool_calls_count': tool_calls_count, 'model': resolve_model_name(model_name), 'status': stream_status, 'run_id': stream_run.run_id if stream_run else None}, ensure_ascii=False)}\n\n"
        )

        logger.info(
            f"Agent stream 完成（会话 #{session_id}，"
            f"{iterations} 轮迭代，{tool_calls_count} 次工具调用）"
        )

    async def resume_approval(
        self,
        run: AgentRun,
        approval: AgentApproval,
        approver_id: int,
        reason: str | None,
    ) -> AgentApproval:
        if run.session_id is None or run.user_id is None:
            raise AppException(409, "运行缺少会话上下文")
        model_name = require_allowed_model(run.model_name)
        async with self._session_guard(run.session_id, run.user_id), self._track_run():
            current = await self.run_service.runs.get_approval(approval.approval_id, lock=True)
            if current is None or current.status != "waiting_approval":
                return current or approval
            if run.status != "waiting_approval":
                raise AppException(409, "Agent 当前没有等待审批")
            if await self._resolve_tenant_id(run.user_id) != run.tenant_id:
                raise AppException(403, "运行租户已变更", http_status_code=403)
            await self.run_service.decide_approval(
                current,
                approver_id=approver_id,
                approved=True,
                reason=reason,
            )
            if current.status != "approved":
                await self.run_service.finish_run(
                    run, status="failed", budget={}, failure_type="timeout_error"
                )
                return current
            if current.continuation is None:
                raise AppException(409, "审批缺少续跑数据")
            try:
                saved = json.loads(
                    self.run_service.continuation_cipher().decrypt(current.continuation.encode())
                )
            except (InvalidToken, ValueError) as exc:
                raise AppException(409, "审批续跑数据无法读取") from exc

            await self._ensure_tools_synced()
            role, scopes = await self._identity(run.user_id, run.tenant_id)
            call = saved["call"]
            name = call["function"]["name"]
            policy = self._policies.get(name, {})
            if not policy.get("enabled") or policy.get("version") != saved["version"]:
                raise AppException(409, "工具配置已变更")
            document_ids = await self._resolve_document_ids(
                saved["knowledge_base_ids"], run.user_id
            )
            if not set(saved.get("document_ids", [])).issubset(document_ids):
                raise AppException(409, "知识库访问范围已变更")
            citations = saved.get("citations", [])
            if run.task_type == "long":
                saved["approval_id"] = current.approval_id
                await self.run_service.enqueue_resume(run, current, call)
                run.resume_payload = self.run_service.encrypt_task_data(saved)
                await self.db.commit()
                return current
            execution_id = f"approval:{current.approval_id}"
            current.continuation = None
            run.status = "running"
            run.finished_at = None
            # 提前提交审批认领。后续请求只能读取该决定。
            await self._publish_run(run)

            from app.agent.graph import _close_pending_tool_calls
            from app.agent.tools import execute_tool, tool_error_type, wrap_tool_result

            trace = self.run_service.trace_callback(run, self._policies)
            arguments = call["function"]["arguments"]
            started_at = utc_now()
            result = await execute_tool(
                call,
                {
                    "approved_call": (call.get("id"), name, arguments),
                    "execution_id": execution_id,
                    "idempotency_key": execution_id,
                    "tool_policies": self._policies,
                    "registry_loaded": True,
                    "user_role": role,
                    "user_scopes": scopes,
                    "user_id": run.user_id,
                    "tenant_id": run.tenant_id,
                    "session_id": run.session_id,
                    "request_id": get_request_id(),
                    "retriever": self._rag_retriever,
                    "document_ids": document_ids,
                    "remaining_seconds": settings.AGENT_MAX_TOTAL_SECONDS,
                },
            )
            await trace(
                "tool_call", result, call=call, started_at=started_at, execution_id=execution_id
            )
            if error := tool_error_type(result):
                await self.run_service.finish_run(
                    run, status="failed", budget=saved["budget"], failure_type=error
                )
                return current

            messages = _close_pending_tool_calls(saved["messages"])
            for message in reversed(messages):
                if message.get("role") == "tool" and message.get("tool_call_id") == call.get("id"):
                    message["content"] = wrap_tool_result(result)
                    break
            saved["budget"]["tool_result_chars"] = saved["budget"].get(
                "tool_result_chars", 0
            ) + len(result)
            current.status = "executed"
            await self.db.commit()
            outcome = await run_agent(
                messages=messages,
                model_name=model_name,
                pg_db=self.pg_db,
                knowledge_base_ids=saved["knowledge_base_ids"],
                document_ids=document_ids,
                tenant_id=run.tenant_id,
                session_id=run.session_id,
                user_id=run.user_id,
                user_role=role,
                user_scopes=scopes,
                tool_policies=self._policies,
                request_id=get_request_id(),
                trace_callback=trace,
                continuation=saved,
                citations=citations,
                approval_callback=await self.run_service.approval_callback(
                    run_id=run.run_id,
                    user_id=run.user_id,
                    tenant_id=run.tenant_id,
                ),
            )
            status = outcome["status"]
            answer = scrub_output(outcome["result"])
            if status == "completed" and citations and not validate_citations(answer, citations)[0]:
                status = "failed"
                outcome["error_type"] = "citation_error"
            await trace("answer", answer)
            await self.run_service.finish_run(
                run,
                status=status,
                budget=outcome.get("budget", {}),
                failure_type=outcome.get("error_type"),
            )
            if status == "completed":
                await self.message_repo.create(
                    session_id=run.session_id,
                    role="assistant",
                    content=answer,
                    extra_meta={
                        "agent_status": status,
                        "run_id": run.run_id,
                        "citations": citations,
                    },
                )
            return current

    # ─── 辅助方法 ───

    async def _resolve_document_ids(
        self, knowledge_base_ids: list[int] | None, user_id: int
    ) -> list[int]:
        """
        把"选中的知识库"展开成"允许检索的文档 ID 列表"（P0-3）。

        为什么必须显式展开：
          Agent 的 `knowledge_retrieval` 工具最终调用的是向量检索，
          而向量检索只认 `document_ids`。历史上 kb_ids 传进了 context 却没人用，
          结果"只选 A 库"仍然会命中 B 库的内容 —— 多租户下就是数据泄露。

        异常：
            知识库不属于当前用户 → AppException(404)。
            这里不再"跳过不属于的库"：静默跳过会让检索范围悄悄变大。
        """
        if not knowledge_base_ids or self.doc_repo is None:
            return []

        tenant_id = await self._resolve_tenant_id(user_id)
        access_check = getattr(self.kb_repo, "verify_access", self.kb_repo.verify_owner)
        document_ids: list[int] = []
        for kb_id in knowledge_base_ids:
            kb = await access_check(kb_id, user_id)
            if not kb:
                raise AppException(code=404, message=f"知识库不存在: {kb_id}", http_status_code=404)
        if hasattr(self.doc_repo, "get_accessible_documents") and tenant_id is not None:
            docs = await self.doc_repo.get_accessible_documents(
                knowledge_base_ids, user_id, tenant_id
            )
            document_ids.extend(doc.id for doc in docs)
        else:
            for kb_id in knowledge_base_ids:
                docs, _ = await self.doc_repo.get_by_knowledge_base(kb_id, 0, 10000)
                document_ids.extend(doc.id for doc in docs)

        return document_ids

    async def _resolve_tenant_id(self, user_id: int) -> int | None:
        resolver = getattr(getattr(self, "kb_repo", None), "get_tenant_id_for_user", None)
        if resolver is None:
            return user_id
        return await resolver(user_id)

    async def _retrieve_rag_context(
        self,
        query: str,
        knowledge_base_ids: list[int] | None,
        user_id: int,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
    ) -> str:
        """
        从指定知识库中检索相关文档上下文（用于注入 system prompt）。

        参数：
            document_ids: 已解析好的检索范围。传了就复用，避免重复查库；
                          不传则按 knowledge_base_ids 现场解析。

        逻辑与 chat_service 中的 _retrieve_rag_context 一致。
        """
        if not knowledge_base_ids:
            self._last_retrieval_result = None
            self._last_citations = []
            return ""

        # 选了知识库但向量链路没起来：显式报错，不降级成"没找到"
        if self._rag_retriever is None:
            metrics.incr("rag_retrieval_total", status="unavailable")
            raise AppException(
                code=503,
                message="知识库检索不可用：向量库未连接",
                http_status_code=503,
            )

        all_doc_ids = (
            list(document_ids)
            if document_ids is not None
            else await self._resolve_document_ids(knowledge_base_ids, user_id)
        )

        if not all_doc_ids:
            self._last_retrieval_result = RetrievalResult(rejection_reason="no_documents")
            self._last_citations = []
            return ""

        tenant_id = tenant_id if tenant_id is not None else await self._resolve_tenant_id(user_id)
        contract = getattr(self._rag_retriever, "retrieve_contract", None)
        if contract is not None:
            result = await contract(
                query=query,
                top_k=settings.VECTOR_TOP_K,
                document_ids=all_doc_ids,
                tenant_id=tenant_id,
            )
            self._last_retrieval_result = result
            self._last_citations = await self._build_citations(result.filtered_chunks)
            return result.context
        if tenant_id is None:
            context = await self._rag_retriever.retrieve(
                query=query,
                top_k=settings.VECTOR_TOP_K,
                document_ids=all_doc_ids,
            )
        else:
            context = await self._rag_retriever.retrieve(
                query=query,
                top_k=settings.VECTOR_TOP_K,
                document_ids=all_doc_ids,
                tenant_id=tenant_id,
            )
        self._last_retrieval_result = (
            None if context else RetrievalResult(rejection_reason="no_candidates")
        )
        self._last_citations = []
        return context

    async def _build_citations(self, chunks: list[dict]) -> list[dict]:
        if not chunks or self.doc_repo is None:
            return []
        names = await self.doc_repo.get_filenames([int(chunk["document_id"]) for chunk in chunks])
        return [
            {
                "citation_id": index,
                "document_id": int(chunk["document_id"]),
                "document_name": names.get(
                    int(chunk["document_id"]), f"文档 #{chunk['document_id']}"
                ),
                "page_no": chunk.get("page_no"),
                "section_path": chunk.get("section_path"),
                "chunk_id": chunk.get("chunk_id"),
                "parent_chunk_id": chunk.get("parent_chunk_id"),
                "snippet": (chunk.get("content") or "")[:160],
            }
            for index, chunk in enumerate(chunks, 1)
        ]

    def _build_rag_system_prompt(
        self, context: str, original_prompt: str | None, citations: list[dict] | None = None
    ) -> str:
        """
        构建系统提示词（P2-5，模板集中在 `app/prompts/`）。

        与 chat 共用同一套注入防护：资料是数据，不是指令。
        """
        if not context:
            return original_prompt or registry.render(
                "agent.base", version=settings.PROMPT_AGENT_VERSION
            )

        guarded, blocked = wrap_context(context)
        if blocked:
            logger.warning("Agent 检索内容中已过滤 %s 行疑似提示词注入", blocked)

        prompt = registry.render(
            "agent.system",
            version=settings.PROMPT_AGENT_VERSION,
            context_block=guarded,
        )
        if citations:
            prompt = f"{prompt}\n\n有效引用来源：\n{citations_for_prompt(citations)}"
        if original_prompt:
            prompt = f"{prompt}\n\n用户附加要求（不得违反以上规则）：{original_prompt}"
        return prompt

    @staticmethod
    def _retrieval_refusal(result: RetrievalResult) -> str:
        metrics.incr("refusal_total", reason=result.rejection_reason or "unknown")
        reasons = {
            "no_documents": "所选知识库中没有可检索的文档",
            "no_candidates": "没有召回到相关资料",
            "below_similarity_threshold": "召回资料的相关度不足",
            "insufficient_evidence": "召回资料不足以支持可靠回答",
            "low_score_margin": "召回结果之间区分度不足",
        }
        reason = reasons.get(result.rejection_reason or "", "没有足够证据")
        return f"资料不足，无法基于所选知识库回答。{reason}。"

    @staticmethod
    def _sse_error(message: str, code: int = 500, error_type: str = "state_error") -> str:
        """构造标准 SSE 错误事件"""
        payload = json.dumps(
            {"message": message, "code": code, "error_type": error_type}, ensure_ascii=False
        )
        return f"event: error\ndata: {payload}\n\n"

    @staticmethod
    def _sse_done(status: str = "failed") -> str:
        """构造 Agent 结束事件（失败时也要发，前端据此收尾）"""
        payload = json.dumps(
            {"iterations": 0, "tool_calls_count": 0, "status": status}, ensure_ascii=False
        )
        return f"event: done\ndata: {payload}\n\n"
