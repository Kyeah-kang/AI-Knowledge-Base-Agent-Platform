"""Real ASGI authentication, MySQL scope, PG retrieval, Chat and SSE execution."""

import hashlib
import json
import time
from collections import Counter
from contextvars import ContextVar
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from openai import AsyncOpenAI

from scripts.rag_eval.records import build_record
from scripts.rag_eval.reports import write_json

FIXTURE_SCENARIOS = {"t16": "opposite_query_no_evidence"}
fixture_case: ContextVar[str | None] = ContextVar("s1_fixture_case", default=None)


def fixture_response(request: httpx.Request) -> httpx.Response:
    """Deterministic SDK protocol substitute, never reads reference answers."""
    body = json.loads(request.content)
    if request.url.path.endswith("/embeddings"):
        texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
        vectors = []
        for _text in texts:
            # Equal vectors deliberately exercise evidence admission and generation.
            # They encode no semantic relevance and must never serve as a quality baseline.
            direction = (
                -1.0
                if FIXTURE_SCENARIOS.get(fixture_case.get()) == "opposite_query_no_evidence"
                else 1.0
            )
            vectors.append([direction] + [0.0] * 1023)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "model": body["model"],
                "data": [
                    {"index": i, "object": "embedding", "embedding": v}
                    for i, v in enumerate(vectors)
                ],
                "usage": {
                    "prompt_tokens": sum(len(str(t)) for t in texts),
                    "total_tokens": sum(len(str(t)) for t in texts),
                },
            },
        )
    if not body.get("stream"):
        raise RuntimeError("Fixture provider does not simulate semantic Judge scores")
    chunks = [
        {
            "id": "fixture",
            "object": "chat.completion.chunk",
            "model": body["model"],
            "choices": [
                {
                    "index": 0,
                    "delta": {"content": "固定替身回答，仅验证调用链。[1]"},
                    "finish_reason": None,
                }
            ],
        },
        {
            "id": "fixture",
            "object": "chat.completion.chunk",
            "model": body["model"],
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        },
    ]
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content="".join("data: " + json.dumps(c, ensure_ascii=False) + "\n\n" for c in chunks)
        + "data: [DONE]\n\n",
    )


def effective_config(provider: str) -> dict:
    from app.core.config import settings
    from app.prompts import registry

    config = settings.model_dump()
    root = Path(__file__).resolve().parents[2]

    def code_hash(name):
        return hashlib.sha256((root / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()

    def endpoint(base):
        parsed = urlsplit(base)
        return {
            "host": parsed.hostname,
            "port": parsed.port,
            "scheme": parsed.scheme,
            "path_sha256": hashlib.sha256(parsed.path.encode()).hexdigest(),
        }

    return {
        "entrypoint": "POST ASGI /api/v1/chat/sessions/{id}/messages/stream",
        "llm": {
            k: config[k]
            for k in config
            if k.startswith("LLM_") and not any(s in k for s in ("KEY", "BASE", "COST"))
        },
        "embedding": {
            k: config[k]
            for k in config
            if k.startswith("EMBEDDING_") and not any(s in k for s in ("KEY", "BASE", "COST"))
        },
        "retrieval": {
            k: config[k]
            for k in config
            if k.startswith(
                ("VECTOR_", "DENSE_", "KEYWORD_", "RRF_", "RERANK_", "PARENT_", "CHILD_", "HNSW_")
            )
            or k == "RETRIEVAL_MODE"
        },
        "prompt": {
            "rag": registry.get("rag.system", settings.PROMPT_RAG_VERSION).version,
            "templates": {
                name: {
                    "version": registry.get(name, settings.PROMPT_RAG_VERSION).version,
                    "content": registry.get(name, settings.PROMPT_RAG_VERSION).template,
                }
                for name in ("rag.base", "rag.system")
            },
            "max_context_chars": settings.PROMPT_MAX_CONTEXT_CHARS,
        },
        "providers": {
            "llm": endpoint(settings.LLM_API_BASE),
            "embedding": endpoint(settings.EMBEDDING_API_BASE),
        },
        "slicing": {
            "settings": {
                k: v
                for k, v in config.items()
                if k.startswith(("VECTOR_CHUNK", "PARENT_CHUNK", "CHILD_CHUNK"))
            },
            "implementation": code_hash("app/rag/text_splitter.py"),
        },
        "implementations": {
            path.relative_to(root).as_posix(): code_hash(path.relative_to(root).as_posix())
            for path in sorted((root / "app").rglob("*.py"))
            if path.relative_to(root).as_posix() != "app/prompts/rag.py"
        },
        "packages": {
            name: version(name)
            for name in ("openai", "langchain-text-splitters", "sentence-transformers")
        },
        "fixture_scenarios": FIXTURE_SCENARIOS if provider == "fixture" else None,
        "cache": "stream:no-answer-cache;new-session-per-case",
        "provider": provider,
    }


async def seed(suite: Path, manifest: dict, cases: list, out: Path, embedding_client) -> dict:
    """Seed only run-owned synthetic rows, using production parsing and slicing."""
    from sqlalchemy import select

    from app.core.config import settings
    from app.database.session import MySQLAsyncSessionLocal, PostgreSQLAsyncSessionLocal
    from app.models.document import Document, DocumentChunk
    from app.models.knowledge_base import KnowledgeBase
    from app.models.tenant import Tenant, TenantMembership
    from app.models.user import User
    from app.rag.document_parser import DocumentParser
    from app.rag.embeddings import EmbeddingService
    from app.rag.text_splitter import TextSplitter
    from app.services.document_preparation import prepare_document
    from app.services.document_service import DocumentService
    from app.utils.datetime_utils import utc_now
    from scripts.rag_eval.budget import request_context
    from scripts.rag_eval.dataset import load_suite

    # Prepare the whole selected split once. Pilot -> calibration -> tune30 then
    # reuses identical indexed data and distinct pre-created actors without extra calls.
    selected_splits = {c.split for c in cases}
    cases = [c for c in load_suite(suite)[1] if c.split in selected_splits]

    state_path = out / "fixture-state.json"
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        # A resumable run must still point at the same persisted fixture rows.
        # Do not silently replay old records against a freshly-created empty DB.
        user_ids = {int(value["user_id"]) for value in state["cases"].values()}
        kb_ids = {
            int(kb_id) for value in state["cases"].values() for kb_id in value["knowledge_base_ids"]
        }
        doc_ids = {int(value) for value in state["source_map"]}
        async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
            users = (
                set((await db.execute(select(User.id).where(User.id.in_(user_ids)))).scalars())
                if user_ids
                else set()
            )
            kbs = (
                set(
                    (
                        await db.execute(
                            select(KnowledgeBase.id).where(KnowledgeBase.id.in_(kb_ids))
                        )
                    ).scalars()
                )
                if kb_ids
                else set()
            )
            docs = (
                set(
                    (
                        await db.execute(select(Document.id).where(Document.id.in_(doc_ids)))
                    ).scalars()
                )
                if doc_ids
                else set()
            )
            chunks = (
                Counter(
                    (
                        await pg.execute(
                            select(DocumentChunk.document_id).where(
                                DocumentChunk.document_id.in_(doc_ids),
                                DocumentChunk.chunk_level == "child",
                            )
                        )
                    ).scalars()
                )
                if doc_ids
                else Counter()
            )
        if users != user_ids or kbs != kb_ids or docs != doc_ids or set(chunks) != doc_ids:
            raise ValueError(
                "Persisted evaluation fixtures differ from run state; inspect and clean before resume"
            )
        return state
    if (out / "seeding-started.json").exists():
        raise ValueError(
            "Interrupted seeding requires inspection; refusing duplicate indexing/cost"
        )
    prefix = "s1-" + uuid4().hex[:12]
    progress = {
        "status": "started",
        "prefix": prefix,
        "tenant_ids": [],
        "user_ids": [],
        "knowledge_base_ids": [],
        "document_ids": [],
    }

    def checkpoint():
        temporary = (out / "seeding-started.json").with_suffix(".tmp")
        temporary.write_text(
            json.dumps(progress, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(out / "seeding-started.json")

    checkpoint()
    sources = {s["id"]: s for s in manifest["sources"]}
    prepared = {}
    embedder = EmbeddingService()
    await embedder.client.close()
    embedder.client = embedding_client
    needed_splits = {c.split for c in cases}
    for source in manifest["sources"]:
        if source["split"] not in needed_splits:
            continue
        with request_context(None, "index_embedding", source_id=source["id"]):
            value = await prepare_document(
                DocumentParser(),
                TextSplitter(settings.VECTOR_CHUNK_SIZE, settings.VECTOR_CHUNK_OVERLAP),
                embedder,
                suite / source["path"],
                "md",
            )
        if value.status != "completed":
            raise ValueError(
                f"Index preparation failed for {source['id']} ({value.parse_error_code or 'embedding_or_slicing'})"
            )
        prepared[source["id"]] = value
    state = {"prefix": prefix, "source_map": {}, "cases": {}, "indexed": [], "preparation": {}}
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        tenants = [Tenant(name=prefix + suffix, slug=prefix + suffix) for suffix in ("-a", "-b")]
        db.add_all(tenants)
        await db.flush()
        progress["tenant_ids"] = [tenant.id for tenant in tenants]
        checkpoint()
        reader = User(
            username=prefix + "-reader",
            hashed_password="not-login-capable",
            default_tenant_id=tenants[0].id,
        )
        peer = User(
            username=prefix + "-peer",
            hashed_password="not-login-capable",
            default_tenant_id=tenants[0].id,
        )
        outsider = User(
            username=prefix + "-outsider",
            hashed_password="not-login-capable",
            default_tenant_id=tenants[1].id,
        )
        db.add_all([reader, peer, outsider])
        await db.flush()
        # Auth checks apply user-level throttling even when the global/IP
        # middleware is disabled for tests. Give each case its own actor so a
        # 60-case run does not hit the production per-user limit of 30/min.
        case_actors = {
            case.id: User(
                username=prefix + "-case-" + case.id,
                hashed_password="not-login-capable",
                default_tenant_id=tenants[0].id,
            )
            for case in cases
        }
        db.add_all(list(case_actors.values()))
        await db.flush()
        progress["user_ids"] = [reader.id, peer.id, outsider.id] + [
            actor.id for actor in case_actors.values()
        ]
        checkpoint()
        db.add_all(
            [TenantMembership(tenant_id=tenants[0].id, user_id=u.id) for u in (reader, peer)]
            + [TenantMembership(tenant_id=tenants[1].id, user_id=outsider.id)]
            + [
                TenantMembership(tenant_id=tenants[0].id, user_id=actor.id)
                for actor in case_actors.values()
            ]
        )

        async def make_kb(name, source_ids, mode="normal"):
            foreign = mode in {"cross_tenant", "nonmember"}
            tenant = tenants[int(foreign)]
            owner = outsider if foreign else peer if mode == "private" else reader
            kb = KnowledgeBase(
                name=prefix + name,
                owner_id=owner.id,
                tenant_id=tenant.id,
                access_scope="private" if mode == "cross_tenant" else "tenant",
            )
            db.add(kb)
            await db.flush()
            progress["knowledge_base_ids"].append(kb.id)
            checkpoint()
            for source_id in source_ids:
                value, source = prepared[source_id], sources[source_id]
                doc = Document(
                    knowledge_base_id=kb.id,
                    tenant_id=tenant.id,
                    access_scope="private" if mode == "private" else "tenant",
                    document_version=source["version"],
                    filename=source_id,
                    file_type="md",
                    file_size=(suite / source["path"]).stat().st_size,
                    file_path=str(suite / source["path"]),
                    status="completed",
                    parser_version=value.parser_version,
                    parse_warnings=value.parse_warnings,
                    deleted_at=utc_now() if mode == "deleted" else None,
                )
                db.add(doc)
                await db.flush()
                progress["document_ids"].append(doc.id)
                checkpoint()
                state["source_map"][str(doc.id)] = {
                    "source": source_id,
                    "version": source["version"],
                }
                common = {
                    "document_id": doc.id,
                    "tenant_id": tenant.id,
                    "knowledge_base_id": kb.id,
                    "access_scope": doc.access_scope,
                    "document_version": doc.document_version,
                    "is_active": mode != "deleted",
                }
                counter = 0
                for group in value.groups:
                    parent_id = None
                    if "parent_content" in group:
                        parent = DocumentChunk(
                            **DocumentService._chunk_row(
                                common,
                                group["parent_content"],
                                group["parent_metadata"],
                                chunk_level="parent",
                                chunk_index=group["parent_index"],
                                token_count=group["parent_token_count"],
                            )
                        )
                        pg.add(parent)
                        await pg.flush()
                        parent_id = parent.id
                    for child in group["children"]:
                        chunk = DocumentChunk(
                            **DocumentService._chunk_row(
                                common,
                                child["content"],
                                child["metadata"],
                                chunk_level="child",
                                chunk_index=counter,
                                parent_id=parent_id,
                                token_count=child["token_count"],
                                embedding=value.embeddings[counter],
                            )
                        )
                        pg.add(chunk)
                        state["indexed"].append(
                            {
                                "source": source_id,
                                "version": doc.document_version,
                                "content": child["content"],
                                "document_id": doc.id,
                            }
                        )
                        counter += 1
                doc.chunk_count = counter
                state["preparation"][source_id] = {
                    "parser": value.parser_version,
                    "warnings": value.parse_warnings,
                    "child_chunks": counter,
                }
            return kb.id

        normal = {}
        for split in sorted(needed_splits):
            normal[split] = await make_kb(
                split, [s["id"] for s in manifest["sources"] if s["split"] == split]
            )
        for case in cases:
            if case.access.mode == "normal":
                kb_id = normal[case.split]
                accessible_sources = [
                    s["id"] for s in manifest["sources"] if s["split"] == case.split
                ]
            else:
                source_ids = (
                    case.access.selected_sources
                    if case.access.mode == "wrong_kb"
                    else case.access.forbidden_sources
                )
                kb_id = await make_kb(case.id, source_ids, case.access.mode)
                accessible_sources = source_ids
            state["cases"][case.id] = {
                "user_id": case_actors[case.id].id,
                "knowledge_base_ids": [kb_id],
                "sources": accessible_sources,
            }
        progress["status"] = "database_commit_pending"
        checkpoint()
        await pg.commit()
        await db.commit()
        persisted = (
            (
                await pg.execute(
                    select(DocumentChunk).where(
                        DocumentChunk.document_id.in_([int(k) for k in state["source_map"]]),
                        DocumentChunk.chunk_level == "child",
                        DocumentChunk.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        state["indexed"] = [
            {
                "source": state["source_map"][str(chunk.document_id)]["source"],
                "version": str(chunk.document_version),
                "content": chunk.content,
                "document_id": chunk.document_id,
            }
            for chunk in persisted
        ]
    write_json(state_path, state)
    return state


async def execute_case(case, state, capture, llm_client, embedding_client) -> dict:
    from fastapi import Depends

    from app.core.deps import get_db, get_vector_db
    from app.core.security import create_access_token
    from app.main import app
    from app.routers.v1.chat import get_chat_service
    from app.services.chat_service import ChatService
    from scripts.rag_eval.budget import request_context

    async def service(db=Depends(get_db), pg=Depends(get_vector_db)):
        instance = ChatService(db, pg, observer=capture)
        await instance.llm.client.close()
        instance.llm.client = llm_client
        if instance._rag_retriever:
            await instance._rag_retriever.embedder.client.close()
            instance._rag_retriever.embedder.client = embedding_client
        return instance

    if app.dependency_overrides:
        raise ValueError("Evaluation cannot run with pre-existing dependency overrides")
    app.dependency_overrides[get_chat_service] = service
    config = state["cases"][case.id]
    headers = {"Authorization": "Bearer " + create_access_token({"sub": str(config["user_id"])})}
    started = time.perf_counter()
    try:
        fixture_token = fixture_case.set(case.id)
        with request_context(case.id, "answer"):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://eval", timeout=180
            ) as client:
                created = await client.post(
                    "/api/v1/chat/sessions", json={"title": "S1 " + case.id}, headers=headers
                )
                if created.status_code != 200:
                    raise ValueError("Failed to create fresh evaluation session")
                session_id = created.json()["data"]["id"]
                response = await client.post(
                    f"/api/v1/chat/sessions/{session_id}/messages/stream",
                    json={
                        "content": case.question,
                        "knowledge_base_ids": config["knowledge_base_ids"],
                    },
                    headers=headers,
                )
                mapping = {int(k): v for k, v in state["source_map"].items()}
                indexed = [row for row in state["indexed"] if row["source"] in config["sources"]]
                record = build_record(
                    case.id,
                    response.text,
                    capture.events,
                    indexed,
                    mapping,
                    http_status=response.status_code,
                )
                return {
                    **record,
                    "elapsed_ms": (time.perf_counter() - started) * 1000,
                    "session_id": session_id,
                    "fixture_access": config,
                }
    finally:
        fixture_case.reset(fixture_token)
        app.dependency_overrides.pop(get_chat_service, None)


def clients(provider, ledger=None):
    from app.core.config import settings
    from scripts.rag_eval.budget import BudgetTransport

    def create(key, base):
        if provider == "fixture":
            # Fixture clients must not inherit workstation/provider endpoints.
            # CI intentionally has no real model URL, and OpenAI SDK rejects an
            # empty base URL before the MockTransport can serve the request.
            base = "https://fixture.invalid/v1"
        transport = (
            httpx.MockTransport(fixture_response)
            if provider == "fixture"
            else BudgetTransport(ledger)
        )
        return AsyncOpenAI(
            api_key=key,
            base_url=base,
            max_retries=0,
            http_client=httpx.AsyncClient(transport=transport, timeout=90, trust_env=False),
        )

    return (
        create(settings.LLM_API_KEY, settings.LLM_API_BASE),
        create(settings.EMBEDDING_API_KEY, settings.EMBEDDING_API_BASE),
    )
