"""Start/check/migrate only labeled, dedicated S1 test services."""

import argparse
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.evaluate_rag_suite import read_json  # noqa: E402
from scripts.rag_eval.isolation import activate, load_profile  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "check", "migrate", "cleanup"])
    parser.add_argument("--profile-file", type=Path, default=Path("data/eval/isolated.local.json"))
    parser.add_argument("--run", type=Path)
    args = parser.parse_args()
    try:
        profile = load_profile(args.profile_file, verify_docker=args.action != "start")
        if args.action == "start":
            running = subprocess.check_output(
                ["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=s1-rag-eval"],
                text=True,
            ).split()
            if running:
                # Complete project is a safe no-op; a partial project is never
                # auto-repaired because its ownership/state needs inspection.
                load_profile(args.profile_file, verify_docker=True)
                print("Isolated S1 services are already running")
                return 0
            for db in ("MYSQL", "POSTGRES", "REDIS"):
                with socket.socket() as listener:
                    listener.bind(("127.0.0.1", int(profile["env"][f"{db}_PORT"])))
            compose_env = {**os.environ, **{k: str(v) for k, v in profile["env"].items()}}
            subprocess.run(
                [
                    "docker",
                    "compose",
                    "-f",
                    "data/eval/compose.isolated.yml",
                    "up",
                    "-d",
                    "--wait",
                    "--wait-timeout",
                    "120",
                ],
                check=True,
                env=compose_env,
            )
            load_profile(args.profile_file)
        if args.action == "migrate":
            env = {**os.environ, **{k: str(v) for k, v in profile["env"].items()}}
            for target in ([], ["-n", "postgres"]):
                subprocess.run(
                    [sys.executable, "-m", "alembic", *target, "upgrade", "head"],
                    env=env,
                    check=True,
                )
        if args.action == "cleanup":
            if not args.run:
                raise ValueError("--run is required")
            state_path = args.run / "fixture-state.json"
            seed_path = args.run / "seeding-started.json"
            recorded = (
                read_json(state_path)
                if state_path.is_file()
                else read_json(seed_path)
                if seed_path.is_file()
                else {}
            )
            activate(profile, "fixture")
            import asyncio

            from sqlalchemy import delete, func, select

            # Isolation validation above occurs before these imports.
            from app.core.redis_client import redis_manager
            from app.database.session import (
                MySQLAsyncSessionLocal,
                PostgreSQLAsyncSessionLocal,
                mysql_engine,
                pg_engine,
            )
            from app.models.chat import ChatMessage, ChatSession
            from app.models.document import Document, DocumentChunk
            from app.models.knowledge_base import KnowledgeBase
            from app.models.tenant import Tenant, TenantMembership
            from app.models.user import User

            prefix = recorded.get("prefix")
            if prefix and not re.fullmatch(r"s1-[0-9a-f]{12}", prefix):
                raise ValueError("Run fixture prefix is malformed; refusing cleanup")

            def recorded_ids(field):
                values = recorded.get(field, [])
                if not isinstance(values, list) or any(
                    type(value) is not int or value < 1 for value in values
                ):
                    raise ValueError(f"Malformed owned id list: {field}")
                return set(values)

            recorded_ids("user_ids")
            recorded_ids("knowledge_base_ids")
            recorded_doc_ids = recorded_ids("document_ids")
            recorded_ids("tenant_ids")

            async def clean_owned_rows():
                async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
                    owned_prefix = prefix
                    if not owned_prefix:
                        first_record = next(
                            (
                                read_json(path)
                                for path in (args.run / "records").glob("*.json")
                                if read_json(path).get("session_id")
                            ),
                            None,
                        )
                        if first_record is None:
                            raise ValueError("Run has no recorded session to identify fixture rows")
                        session = await db.get(ChatSession, first_record["session_id"])
                        user = await db.get(User, session.user_id) if session else None
                        if (
                            user is None
                            or not user.username.startswith("s1-")
                            or not user.username.endswith("-reader")
                        ):
                            raise ValueError("Recorded session is not owned by an S1 fixture user")
                        owned_prefix = user.username.removesuffix("-reader")
                        names = set(
                            (
                                await db.execute(
                                    select(User.username).where(
                                        User.username.like(owned_prefix + "%")
                                    )
                                )
                            ).scalars()
                        )
                        if names != {
                            owned_prefix + suffix for suffix in ("-reader", "-peer", "-outsider")
                        }:
                            raise ValueError(
                                "Fixture user group does not match expected isolated run"
                            )
                    users = list(
                        (
                            await db.execute(
                                select(User).where(User.username.like(owned_prefix + "%"))
                            )
                        ).scalars()
                    )
                    # MySQL rows are selected only by their random run prefix.
                    # Checkpoint IDs for uncommitted MySQL inserts may later be
                    # reused, so never delete MySQL rows by checkpoint ID alone.
                    user_ids = {user.id for user in users}
                    kb_ids = set(
                        (
                            await db.execute(
                                select(KnowledgeBase.id).where(
                                    KnowledgeBase.name.like(owned_prefix + "%")
                                )
                            )
                        ).scalars()
                    )
                    found_doc_ids = (
                        set(
                            (
                                await db.execute(
                                    select(Document.id).where(
                                        Document.knowledge_base_id.in_(kb_ids)
                                    )
                                )
                            ).scalars()
                        )
                        if kb_ids
                        else set()
                    )
                    doc_ids = found_doc_ids | recorded_doc_ids
                    existing_doc_ids = (
                        set(
                            (
                                await db.execute(
                                    select(Document.id).where(Document.id.in_(doc_ids))
                                )
                            ).scalars()
                        )
                        if doc_ids
                        else set()
                    )
                    if existing_doc_ids - found_doc_ids:
                        raise ValueError(
                            "Checkpoint IDs now belong to other fixture rows; refusing cleanup"
                        )

                    async def counts():
                        return {
                            "users": await db.scalar(
                                select(func.count())
                                .select_from(User)
                                .where(User.username.like(owned_prefix + "%"))
                            ),
                            "knowledge_bases": await db.scalar(
                                select(func.count())
                                .select_from(KnowledgeBase)
                                .where(KnowledgeBase.name.like(owned_prefix + "%"))
                            ),
                            "documents": await db.scalar(
                                select(func.count())
                                .select_from(Document)
                                .where(Document.id.in_(found_doc_ids))
                            ),
                            "chunks": await pg.scalar(
                                select(func.count())
                                .select_from(DocumentChunk)
                                .where(DocumentChunk.document_id.in_(doc_ids))
                            ),
                            "sessions": await db.scalar(
                                select(func.count())
                                .select_from(ChatSession)
                                .where(ChatSession.user_id.in_(user_ids))
                            ),
                        }

                    before = await counts()
                    if doc_ids:
                        await pg.execute(
                            delete(DocumentChunk).where(DocumentChunk.document_id.in_(doc_ids))
                        )
                        await pg.commit()
                    session_ids = select(ChatSession.id).where(ChatSession.user_id.in_(user_ids))
                    await db.execute(
                        delete(ChatMessage).where(ChatMessage.session_id.in_(session_ids))
                    )
                    await db.execute(delete(ChatSession).where(ChatSession.user_id.in_(user_ids)))
                    if found_doc_ids:
                        await db.execute(delete(Document).where(Document.id.in_(found_doc_ids)))
                    if kb_ids:
                        await db.execute(delete(KnowledgeBase).where(KnowledgeBase.id.in_(kb_ids)))
                    if user_ids:
                        await db.execute(
                            delete(TenantMembership).where(TenantMembership.user_id.in_(user_ids))
                        )
                        await db.execute(delete(User).where(User.id.in_(user_ids)))
                    tenant_ids = set(
                        (
                            await db.execute(
                                select(Tenant.id).where(Tenant.slug.like(owned_prefix + "%"))
                            )
                        ).scalars()
                    )
                    if tenant_ids:
                        await db.execute(delete(Tenant).where(Tenant.id.in_(tenant_ids)))
                    await db.commit()
                    after = await counts()
                    redis = await redis_manager.get_client()
                    if redis:
                        patterns = [f"rate:user:{user_id}:*" for user_id in user_ids]
                        patterns += [f"app:doc:{doc_id}:chunks" for doc_id in doc_ids]
                        for pattern in patterns:
                            keys = [key async for key in redis.scan_iter(match=pattern)]
                            if keys:
                                await redis.delete(*keys)
                await redis_manager.close()
                await mysql_engine.dispose()
                await pg_engine.dispose()
                return {
                    "prefix": owned_prefix,
                    "before": before,
                    "after": after,
                    "remaining_owned_rows": sum(after.values()),
                }

            result = asyncio.run(clean_owned_rows())
            from scripts.rag_eval.reports import write_json

            revision = len(list(args.run.glob("cleanup-*.json"))) + 1
            write_json(args.run / f"cleanup-{revision:02d}.json", result)
            if result["remaining_owned_rows"]:
                raise ValueError("Cleanup left owned rows; inspect saved evidence")
            print("Removed only run-owned evaluation fixtures")
        print("Isolated service check completed")
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Isolated services refused/failed: {type(exc).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
