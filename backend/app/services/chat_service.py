"""
聊天业务逻辑 — 会话管理 + 消息发送

作用：决定"发一条消息要做哪些事"的大脑

核心流程（发送消息）：
  1. 保存用户消息到数据库
  2. 加载最近 N 条历史消息
  3. （RAG）如果指定了知识库，检索相关切片注入上下文
  4. 组装成 LLM API 的消息格式
  5. 调用 LLM（非流式或流式）
  6. 保存 AI 回复到数据库
  7. 返回回复内容
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import metrics
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.observation import Observer, observe
from app.prompts import registry, scrub_output, wrap_context
from app.rag.citations import citations_for_prompt, validate_citations
from app.rag.contracts import RetrievalResult
from app.rag.embeddings import EmbeddingService
from app.rag.retriever import Retriever
from app.rag.vector_store import VectorStore
from app.repositories.chat_repo import ChatMessageRepository, ChatSessionRepository
from app.repositories.document_repo import DocumentRepository
from app.repositories.knowledge_base_repo import KnowledgeBaseRepository
from app.schemas.chat import (
    ChatMessageResponse,
    ChatSessionDetailResponse,
    ChatSessionResponse,
    CreateSessionRequest,
    UpdateSessionRequest,
)
from app.services.llm_service import LLMService, resolve_model_name
from app.services.message_context import load_history

logger = logging.getLogger(__name__)


class ChatService:
    """聊天业务服务类，封装所有聊天相关业务逻辑"""

    def __init__(
        self,
        db: AsyncSession,
        pg_db: AsyncSession | None = None,
        *,
        observer: Observer | None = None,
    ):
        """
        构造方法：依赖注入
        :param db: MySQL 异步数据库会话
        :param pg_db: PostgreSQL 异步会话（可选，用于 RAG 检索）
        """
        # 实例化会话数据仓储，操作聊天会话表
        self.observer = observer
        self.session_repo = ChatSessionRepository(db)
        # 实例化消息数据仓储，操作聊天消息表
        self.message_repo = ChatMessageRepository(db)
        # 实例化大模型调用服务
        self.llm = LLMService(observer=observer) if observer is not None else LLMService()

        # RAG 组件（可选：需要 pg_db 且 Embedding 服务可用）
        self.pg_db = pg_db
        self._rag_retriever = None
        self._kb_repo = None
        self._doc_repo = None
        if pg_db is not None:
            embedder = (
                EmbeddingService(observer=observer) if observer is not None else EmbeddingService()
            )
            vector_store = VectorStore(pg_db)
            self._rag_retriever = (
                Retriever(embedder, vector_store, observer=observer)
                if observer is not None
                else Retriever(embedder, vector_store)
            )
            self._kb_repo = KnowledgeBaseRepository(db)
            self._doc_repo = DocumentRepository(db)
        self._last_retrieval_result: RetrievalResult | None = None

    async def _retrieve_rag_context(
        self,
        query: str,
        knowledge_base_ids: list[int] | None,
        user_id: int,
    ) -> tuple[str, list[dict]]:
        """
        从指定知识库中检索与问题相关的文档上下文。

        流程：
          1. 校验用户对每个 KB 的访问权限
          2. 获取这些 KB 下所有文档的 ID
          3. 用 Retriever 检索相关切片
          4. 返回格式化后的上下文

        参数：
            query: 用户问题
            knowledge_base_ids: 知识库 ID 列表
            user_id: 当前用户 ID

        返回：
            (上下文文本, 引用列表)。未指定知识库、或知识库内没有文档时返回 ("", [])。
            引用列表用于前端渲染"引用卡片"（P2-10）：
                [{"document_id", "document_name", "chunk_index", "similarity", "snippet"}]

        异常：
            RetrievalError / AppException: 选了知识库但检索链路不可用时抛出。
            **不允许**把"检索坏了"降级成"没找到"——否则模型会拿通用知识作答，
            而用户以为答案来自知识库。
        """
        # 没有选择知识库 = 普通聊天，本轮不使用 RAG，不视为失败
        if not knowledge_base_ids:
            self._last_retrieval_result = None
            return "", []

        # 选了知识库但向量链路没起来：这是配置/基础设施故障，必须显式报错
        if self._rag_retriever is None:
            metrics.incr("rag_retrieval_total", status="unavailable")
            logger.error("RAG 检索不可用：向量库会话缺失，但请求指定了知识库")
            raise AppException(
                code=503,
                message="知识库检索不可用：向量库未连接",
                http_status_code=503,
            )

        # 仓储与检索器是配套注入的；这里显式校验，别让 None 走到属性访问才崩
        if self._kb_repo is None or self._doc_repo is None:  # pragma: no cover
            metrics.incr("rag_retrieval_total", status="unavailable")
            raise AppException(
                code=503,
                message="知识库检索不可用：仓储未初始化",
                http_status_code=503,
            )

        tenant_id = await self._resolve_tenant_id(user_id)
        all_doc_ids: list[int] = []
        access_check = getattr(self._kb_repo, "verify_access", self._kb_repo.verify_owner)
        for kb_id in knowledge_base_ids:
            kb = await access_check(kb_id, user_id)
            if not kb:
                observe(self, "access_denied", knowledge_base_id=kb_id, code=404)
                raise AppException(code=404, message=f"知识库不存在: {kb_id}", http_status_code=404)

        if hasattr(self._doc_repo, "get_accessible_documents") and tenant_id is not None:
            docs = await self._doc_repo.get_accessible_documents(
                knowledge_base_ids, user_id, tenant_id
            )
            all_doc_ids.extend(doc.id for doc in docs)
        else:
            # 兼容历史替身和尚未完成租户回填的实例，仍然保留逐库 owner 校验。
            for kb_id in knowledge_base_ids:
                docs, _ = await self._doc_repo.get_by_knowledge_base(kb_id, 0, 9999)
                all_doc_ids.extend(doc.id for doc in docs)

        observe(
            self,
            "access_scope",
            tenant_id=tenant_id,
            document_ids=all_doc_ids,
            knowledge_base_ids=knowledge_base_ids,
        )
        if not all_doc_ids:
            # 知识库是空的：这不是故障，是"确实没有可检索的内容"
            metrics.incr("rag_retrieval_total", status="no_documents")
            logger.info(f"RAG 检索跳过：知识库中没有文档（{knowledge_base_ids}）")
            self._last_retrieval_result = RetrievalResult(rejection_reason="no_documents")
            return "", []

        # 执行检索（失败会抛 RetrievalError，由调用方转成错误事件）
        # 用 retrieve_with_details 而不是 retrieve：既要上下文，也要 chunk 元数据
        contract = getattr(self._rag_retriever, "retrieve_contract", None)
        if contract is not None:
            result = await contract(
                query=query,
                top_k=settings.VECTOR_TOP_K,
                document_ids=all_doc_ids,
                tenant_id=tenant_id,
            )
            context = result.context
            chunks = result.filtered_chunks
            self._last_retrieval_result = result
        else:
            detail = await self._rag_retriever.retrieve_with_details(
                query=query,
                top_k=settings.VECTOR_TOP_K,
                document_ids=all_doc_ids,
            )
            context = detail.get("context", "")
            chunks = detail.get("chunks") or []
            self._last_retrieval_result = (
                None
                if detail.get("has_results")
                else RetrievalResult(rejection_reason=detail.get("rejection_reason"))
            )
        citations = await self._build_citations(chunks, include_ids=True)
        observe(self, "citations", rows=citations, chunks=chunks, context=context)
        return context, citations

    async def _resolve_tenant_id(self, user_id: int) -> int | None:
        if self._kb_repo is None:
            return None
        resolver = getattr(self._kb_repo, "get_tenant_id_for_user", None)
        if resolver is None:
            return user_id
        return (await resolver(user_id)) or user_id

    async def _build_citations(self, chunks: list[dict], include_ids: bool = False) -> list[dict]:
        """
        把检索到的切片整理成前端能直接渲染的引用卡片。

        snippet 截断到 160 字：卡片是"让人确认答案出处"，不是再读一遍原文。
        """
        if not chunks:
            return []
        if self._doc_repo is None:  # pragma: no cover - 构造函数里必注入
            return []
        document_ids: list[int] = [int(c["document_id"]) for c in chunks if c.get("document_id")]
        names = await self._doc_repo.get_filenames(document_ids)
        citations: list[dict] = []
        for chunk in chunks:
            doc_id = int(chunk.get("document_id") or 0)
            citation = {
                "document_id": doc_id,
                "document_name": names.get(doc_id, f"文档 #{doc_id}"),
                "chunk_index": chunk.get("chunk_index", 0),
                "similarity": chunk.get("similarity", 0),
                "snippet": (chunk.get("content") or "")[:160],
            }
            if include_ids:
                citation["citation_id"] = len(citations) + 1
            for key in ("page_no", "section_path", "chunk_type", "document_version"):
                value = chunk.get(key)
                if value is not None and (key != "chunk_type" or value != "text"):
                    citation[key] = value
            citations.append(citation)
        return citations

    def _build_rag_system_prompt(
        self, context: str, original_prompt: str | None, citations: list[dict] | None = None
    ) -> str:
        """
        构建系统提示词（P2-5）。

        模板集中在 `app/prompts/`（带版本号），检索内容先过注入过滤再注入，
        并且被 `<knowledge>` 包裹 + 明确声明「这是数据不是指令」。
        """
        if not context:
            return original_prompt or registry.render(
                "rag.base", version=settings.PROMPT_RAG_VERSION
            )

        guarded, blocked = wrap_context(context)
        if blocked:
            logger.warning("检索内容中已过滤 %s 行疑似提示词注入", blocked)

        prompt = registry.render(
            "rag.system",
            version=settings.PROMPT_RAG_VERSION,
            context_block=guarded,
        )
        if citations:
            prompt = f"{prompt}\n\n有效引用来源：\n{citations_for_prompt(citations)}"
        if original_prompt:
            # 用户附加要求放在最后，但**不得覆盖**上面的安全规则
            prompt = f"{prompt}\n\n用户附加要求（不得违反以上规则）：{original_prompt}"
        observe(self, "system_prompt", content=prompt, guarded=guarded, citations=citations or [])
        return prompt

    # 会话管理

    # 创建新会话
    async def create_session(
        self, user_id: int, request: CreateSessionRequest
    ) -> ChatSessionResponse:
        """
        创建新聊天会话
        :param user_id: 当前用户ID
        :param request: 创建会话的请求参数（标题、模型名）
        :return: 会话信息响应模型
        """
        # 调用仓储层，向数据库插入一条新会话数据
        session = await self.session_repo.create(
            user_id=user_id,
            title=request.title,
            model_name=request.model_name,
        )
        # 组装并返回标准响应数据，新会话默认消息数为0
        return ChatSessionResponse(
            id=session.id,
            title=session.title,
            model_name=session.model_name,
            created_at=session.created_at,
            updated_at=session.updated_at,
            message_count=0,
        )

    # 分页查询用户会话列表
    async def list_sessions(
        self, user_id: int, page: int = 1, page_size: int = 20
    ) -> tuple[list[ChatSessionResponse], int]:
        """
        分页获取当前用户的所有会话列表
        :param user_id: 用户ID
        :param page: 页码，默认第1页
        :param page_size: 每页条数，默认20条
        :return: 会话列表、数据总条数
        """
        # 计算分页偏移量：跳过前面多少条数据
        skip = (page - 1) * page_size
        # 调用仓储层分页查询该用户会话，同时获取会话总数
        sessions, total = await self.session_repo.get_by_user_id(
            user_id, skip=skip, limit=page_size
        )

        # 一次查出本页所有会话的消息数（P1-4：原来在循环里逐个 count，是典型 N+1）
        counts = await self.message_repo.count_by_sessions([s.id for s in sessions])

        result = [
            ChatSessionResponse(
                id=s.id,
                title=s.title,
                model_name=s.model_name,
                created_at=s.created_at,
                updated_at=s.updated_at,
                message_count=counts.get(s.id, 0),
            )
            for s in sessions
        ]

        return result, total

    # 获取会话详情（含历史消息）
    async def get_session_detail(self, session_id: int, user_id: int) -> ChatSessionDetailResponse:
        """
        获取会话详情（包含该会话下所有历史消息）
        :param session_id: 会话ID
        :param user_id: 当前操作用户ID
        :return: 会话详情+消息列表
        """
        # 校验会话归属：判断该会话是否属于当前用户（防越权访问）
        session = await self.session_repo.verify_owner(session_id, user_id)
        if not session:
            raise AppException(code=404, message="会话不存在")

        # 查询该会话下所有消息
        # P1-4：原来固定 limit=100 会**静默**截断长会话，前端以为消息丢了。
        # 现在把上限提到配置值，并把真实总数一起返回（message_total），
        # 被截断时至少是可观测的。
        max_messages = settings.SESSION_DETAIL_MAX_MESSAGES
        messages, message_total = await self.message_repo.get_by_session(
            session_id, 0, max_messages
        )
        if message_total > max_messages:
            logger.warning(
                "会话 #%s 共 %s 条消息，超过详情上限 %s，已截断（前端应改用分页）",
                session_id,
                message_total,
                max_messages,
            )

        # ORM对象转为Pydantic响应模型并返回
        return ChatSessionDetailResponse(
            id=session.id,
            title=session.title,
            model_name=session.model_name,
            created_at=session.created_at,
            updated_at=session.updated_at,
            messages=[ChatMessageResponse.model_validate(m) for m in messages],
            message_total=message_total,
        )

    # 修改会话标题
    async def update_session(
        self, session_id: int, user_id: int, request: UpdateSessionRequest
    ) -> ChatSessionResponse:
        """
        修改会话标题
        :param session_id: 会话ID
        :param user_id: 当前用户ID
        :param request: 更新请求参数（新标题）
        :return: 更新后的会话信息
        """
        session = await self.session_repo.verify_owner(session_id, user_id)
        if not session:
            raise AppException(code=404, message="会话不存在")

        session = await self.session_repo.update(session_id, title=request.title)
        return ChatSessionResponse.model_validate(session)

    # 删除会话
    async def delete_session(self, session_id: int, user_id: int) -> None:
        """
        删除会话（连带删除该会话下所有消息）
        :param session_id: 会话ID
        :param user_id: 当前用户ID
        """
        session = await self.session_repo.verify_owner(session_id, user_id)
        if not session:
            raise AppException(code=404, message="会话不存在")
        # 调用仓储层删除会话（级联删除消息）
        await self.session_repo.delete(session_id)

    async def delete_message(self, session_id: int, message_id: int, user_id: int) -> None:
        """删除用户消息及其后的对话内容。"""
        session = await self.session_repo.verify_owner(session_id, user_id)
        if not session:
            raise AppException(code=404, message="会话不存在")

        target = await self.message_repo.get_in_session(session_id, message_id)
        if not target:
            raise AppException(code=404, message="消息不存在")
        if target.role != "user":
            raise AppException(code=400, message="只能删除用户消息")

        await self.message_repo.delete_from_message(session_id, message_id)

    # 消息发送（非流式）
    async def send_message(
        self,
        session_id: int,
        user_id: int,
        content: str,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
    ) -> ChatMessageResponse:
        """
        发送消息并获取 AI 回复（非流式，一次性返回）。

        流程：
          1. 校验会话归属
          2. （RAG）检索相关文档上下文
          3. 保存用户消息
          4. 加载历史消息作为上下文
          5. 组装 messages（含 RAG context）并调用 LLM
          6. 保存 AI 回复
          7. 返回 AI 回复
        """
        # 1. 校验会话归属
        session = await self.session_repo.verify_owner(session_id, user_id)
        if not session:
            raise AppException(code=404, message="会话不存在")

        # 2. RAG 检索（如果指定了知识库）
        rag_context, citations = await self._retrieve_rag_context(
            query=content,
            knowledge_base_ids=knowledge_base_ids,
            user_id=user_id,
        )
        effective_system_prompt = self._build_rag_system_prompt(
            rag_context, system_prompt, citations
        )
        if rag_context:
            logger.info(f"RAG: 找到相关上下文（会话 #{session_id}）")

        # 3. 保存用户消息
        user_msg = await self.message_repo.create(
            session_id=session_id,
            role="user",
            content=content,
        )
        # 会话列表按 updated_at 排序；不更新它，刚聊过的会话永远排不到最前（P1-4）
        await self.session_repo.touch(session_id)

        retrieval = getattr(self, "_last_retrieval_result", None)
        if retrieval is not None and not retrieval.has_evidence:
            refusal = self._retrieval_refusal(retrieval)
            assistant_msg = await self._save_refusal(session_id, refusal, retrieval)
            return ChatMessageResponse.model_validate(assistant_msg)

        # 4. 加载历史消息（排除刚保存的当前消息，否则它会进 prompt 两次）
        history = await load_history(self.message_repo, session_id, current_message_id=user_msg.id)

        # 5. 组装并调用 LLM
        messages = self.llm.build_messages(content, history, effective_system_prompt)
        # P2-4：请求 > 会话 > 配置默认（LLMService 内部再校验白名单）
        reply_text = await self.llm.chat(messages, model=model_name or session.model_name)
        # P2-5 输出过滤：去掉可能被回显的结构化标签（如 </knowledge>）
        reply_text = scrub_output(reply_text)

        valid, invalid = validate_citations(reply_text, citations)
        retries = 0
        while citations and not valid and retries < settings.CITATION_MAX_RETRIES:
            retries += 1
            metrics.incr("citation_validation_total", status="retry")
            retry_prompt = (
                f"{effective_system_prompt}\n\n上一版引用编号无效：{invalid}。"
                "请只使用有效引用编号重新回答。"
            )
            retry_messages = self.llm.build_messages(content, history, retry_prompt)
            reply_text = scrub_output(
                await self.llm.chat(retry_messages, model=model_name or session.model_name)
            )
            valid, invalid = validate_citations(reply_text, citations)
        if citations and not valid:
            metrics.incr("citation_validation_total", status="failed")
            refusal = "无法生成带有有效资料引用的回答。"
            assistant_msg = await self._save_refusal(
                session_id, refusal, RetrievalResult(rejection_reason="citation_validation_failed")
            )
            return ChatMessageResponse.model_validate(assistant_msg)
        if citations:
            metrics.incr("citation_validation_total", status="ok")

        # 6. 保存 AI 回复
        try:
            assistant_msg = await self.message_repo.create(
                session_id=session_id,
                role="assistant",
                content=reply_text,
                extra_meta={"citations": citations},
            )
        except TypeError:
            assistant_msg = await self.message_repo.create(
                session_id=session_id, role="assistant", content=reply_text
            )

        # 7. 返回 AI 回复
        return ChatMessageResponse.model_validate(assistant_msg)

    # 消息发送（流式 — SSE）

    async def send_message_stream(
        self,
        session_id: int,
        user_id: int,
        content: str,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
        *,
        edit_message_id: int | None = None,
    ) -> AsyncGenerator[str]:
        """
        SSE 流式问答（对外入口）。

        为什么多包一层：
          StreamingResponse 一旦开始输出就可能已经写回了 200 响应头，
          生成器内部抛异常不会变成 HTTP 错误，而是**直接断流**——前端只看到连接关闭，
          既没有回答也没有错误提示。所以这里统一把异常翻译成 `event: error`，
          保证"失败"一定以事件形式送达客户端。
        """
        try:
            existing_user_message_id = None
            if edit_message_id is not None:
                session = await self.session_repo.verify_owner(session_id, user_id)
                if not session:
                    raise AppException(code=404, message="会话不存在")

                target = await self.message_repo.get_in_session(session_id, edit_message_id)
                if not target:
                    raise AppException(code=404, message="消息不存在")
                if target.role != "user":
                    raise AppException(code=400, message="只能编辑用户消息")

                await self.message_repo.edit_from_message(session_id, edit_message_id, content)
                await self.session_repo.touch(session_id)
                existing_user_message_id = edit_message_id

            async with aclosing(
                self._stream_events(
                    session_id=session_id,
                    user_id=user_id,
                    content=content,
                    system_prompt=system_prompt,
                    knowledge_base_ids=knowledge_base_ids,
                    model_name=model_name,
                    existing_user_message_id=existing_user_message_id,
                )
            ) as events:
                async for event in events:
                    yield event
            metrics.incr("chat_stream_total", status="ok")
        except asyncio.CancelledError:
            # StreamingResponse consumes disconnect cancellation before dependency
            # exit. End interrupted transactions here; already committed work stays.
            with anyio.CancelScope(shield=True):
                await self.session_repo.db.rollback()
                if self.pg_db is not None:
                    await self.pg_db.rollback()
            raise
        except AppException as exc:
            # 业务异常（如检索不可用、会话不存在）——消息可以直接给用户看
            metrics.incr("chat_stream_total", status="error")
            logger.warning("流式问答失败（会话 #%s）：%s", session_id, exc.message)
            yield self._sse_error(exc.message, exc.code)
            yield self._sse_done()
        except Exception:
            metrics.incr("chat_stream_total", status="error")
            logger.exception("流式问答出现未预期异常（会话 #%s）", session_id)
            yield self._sse_error("服务暂时不可用，请稍后重试", 500)
            yield self._sse_done()

    async def edit_message_stream(
        self,
        session_id: int,
        message_id: int,
        user_id: int,
        content: str,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
    ) -> AsyncGenerator[str]:
        """编辑一条用户消息，截断后续历史并使用现有 SSE 流重答。"""
        async for event in self.send_message_stream(
            session_id=session_id,
            user_id=user_id,
            content=content,
            system_prompt=system_prompt,
            knowledge_base_ids=knowledge_base_ids,
            model_name=model_name,
            edit_message_id=message_id,
        ):
            yield event

    async def _stream_events(
        self,
        session_id: int,
        user_id: int,
        content: str,
        system_prompt: str | None = None,
        knowledge_base_ids: list[int] | None = None,
        model_name: str | None = None,
        existing_user_message_id: int | None = None,
    ) -> AsyncGenerator[str]:
        """
        发送消息并流式获取 AI 回复（SSE 逐 token 推送）。

        SSE 推送格式：
          data: {"token": "你好", "done": false}
          data: {"token": "世界", "done": false}
          data: {"token": "", "done": true}
        """
        # 1. 校验会话归属
        session = await self.session_repo.verify_owner(session_id, user_id)
        if not session:
            raise AppException(code=404, message="会话不存在")

        # 2. RAG 检索（如果指定了知识库）
        rag_context, citations = await self._retrieve_rag_context(
            query=content,
            knowledge_base_ids=knowledge_base_ids,
            user_id=user_id,
        )
        effective_system_prompt = self._build_rag_system_prompt(
            rag_context, system_prompt, citations
        )
        if rag_context:
            logger.info(f"RAG: 找到相关上下文（会话 #{session_id}）")
            yield (
                "event: rag\n"
                f"data: {json.dumps({'context_length': len(rag_context), 'citations': citations}, ensure_ascii=False)}\n\n"
            )

        # 3. 保存用户消息
        if existing_user_message_id is None:
            user_msg = await self.message_repo.create(
                session_id=session_id,
                role="user",
                content=content,
            )
            # 会话列表按 updated_at 排序；不更新它，刚聊过的会话永远排不到最前（P1-4）
            await self.session_repo.touch(session_id)
        else:
            existing_user_msg = await self.message_repo.get_in_session(
                session_id, existing_user_message_id
            )
            if not existing_user_msg or existing_user_msg.role != "user":
                raise AppException(code=404, message="消息不存在")
            user_msg = existing_user_msg

        retrieval = getattr(self, "_last_retrieval_result", None)
        if retrieval is not None and not retrieval.has_evidence:
            refusal = self._retrieval_refusal(retrieval)
            await self._save_refusal(session_id, refusal, retrieval)
            yield (
                "event: refusal\n"
                f"data: {json.dumps({'message': refusal, 'reason': retrieval.rejection_reason}, ensure_ascii=False)}\n\n"
            )
            yield self._sse_done()
            return

        # 4. 加载历史消息（排除刚保存的当前消息，否则它会进 prompt 两次）
        history = await load_history(self.message_repo, session_id, current_message_id=user_msg.id)

        # 5. 组装并调用 LLM（流式）
        messages = self.llm.build_messages(content, history, effective_system_prompt)

        full_reply = ""
        # P2-4：请求 > 会话 > 配置默认；resolve 后就是真正会用的模型名
        effective_model = resolve_model_name(model_name or session.model_name)
        try:
            async for token in self.llm.chat_stream(messages, model=effective_model):
                full_reply += token
                yield f'data: {{"token": "{self._escape_json(token)}", "done": false}}\n\n'

            # 6. 流结束后保存完整回复
            valid, _ = validate_citations(full_reply, citations)
            if citations and not valid:
                metrics.incr("citation_validation_total", status="failed")
                yield self._sse_error("无法生成带有有效资料引用的回答", 422)
                yield self._sse_done()
                return
            try:
                await self.message_repo.create(
                    session_id=session_id,
                    role="assistant",
                    content=full_reply,
                    extra_meta={"citations": citations},
                )
            except TypeError:
                await self.message_repo.create(
                    session_id=session_id, role="assistant", content=full_reply
                )

            # 7. 发送结束信号（带上实际模型，便于前端展示与排障）
            yield (f'data: {{"token": "", "done": true, "model": "{effective_model}"}}\n\n')

        except Exception as e:
            # 流式过程中出错，仍然保存已经收到的部分回复
            if full_reply:
                await self.message_repo.create(
                    session_id=session_id,
                    role="assistant",
                    content=full_reply,
                )
            yield f'data: {{"error": "{self._escape_json(str(e))}", "done": true}}\n\n'

    # 辅助方法
    @staticmethod
    def _escape_json(s: str) -> str:
        """转义 JSON 字符串中的特殊字符"""
        return (
            s.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )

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

    async def _save_refusal(self, session_id: int, content: str, result: RetrievalResult):
        metadata: dict[str, object] = {
            "retrieval": {
                "has_evidence": False,
                "top_score": result.top_score,
                "score_margin": result.score_margin,
                "rejection_reason": result.rejection_reason,
                "citations": [],
            }
        }
        try:
            return await self.message_repo.create(
                session_id=session_id,
                role="assistant",
                content=content,
                extra_meta=metadata,
            )
        except TypeError:
            return await self.message_repo.create(
                session_id=session_id,
                role="assistant",
                content=content,
            )

    @staticmethod
    def _sse_error(message: str, code: int = 500) -> str:
        """构造标准 SSE 错误事件（前端 useSSE 的 case "error" 会处理它）"""
        payload = json.dumps({"message": message, "code": code}, ensure_ascii=False)
        return f"event: error\ndata: {payload}\n\n"

    @staticmethod
    def _sse_done() -> str:
        """构造结束事件（与普通 token 流共用同一格式，前端据此收尾）"""
        return 'data: {"token": "", "done": true}\n\n'
