"""Read-only verification of disposable UI data and transaction/lock cleanup."""

import argparse
import asyncio
import json
from pathlib import Path

import asyncpg
import pymysql
import redis

parser = argparse.ArgumentParser()
parser.add_argument(
    "--output",
    type=Path,
    default=Path(__file__).resolve().parent / "verified-ui-final",
)
parser.add_argument("--prompt-prefix", default="DC2验收")
args = parser.parse_args()
OUT = args.output.resolve()


async def main():
    db = pymysql.connect(
        host="127.0.0.1",
        port=54891,
        user="root",
        password="stage1-test-only",
        database="stage1_test",
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT session_id FROM chat_messages WHERE content LIKE %s",
                (args.prompt_prefix + "%",),
            )
            sessions = [row["session_id"] for row in cursor.fetchall()]
            assert sessions
            placeholders = ",".join(["%s"] * len(sessions))
            cursor.execute(
                f"SELECT session_id,role,content FROM chat_messages WHERE session_id IN ({placeholders}) ORDER BY id",
                sessions,
            )
            messages = cursor.fetchall()
            cursor.execute(
                f"SELECT session_id,run_id,status FROM agent_runs WHERE session_id IN ({placeholders}) ORDER BY id",
                sessions,
            )
            runs = cursor.fetchall()
            cursor.execute(
                "SELECT t.trx_id,t.trx_state,t.trx_mysql_thread_id,p.DB FROM information_schema.innodb_trx t JOIN information_schema.processlist p ON p.ID=t.trx_mysql_thread_id WHERE p.DB='stage1_test'"
            )
            transactions = cursor.fetchall()
    finally:
        db.rollback()
        db.close()
    cache = redis.Redis(host="127.0.0.1", port=54893, db=0, decode_responses=True)
    try:
        locks = [
            key
            for key in cache.scan_iter("agent:session-lock:*")
            if int(key.rsplit(":", 1)[1]) in sessions
        ]
    finally:
        cache.close()
    pg = await asyncpg.connect(
        host="127.0.0.1",
        port=54892,
        user="postgres",
        password="stage1-test-only",
        database="stage1_test",
    )
    try:
        pg_transactions = [
            dict(row)
            for row in await pg.fetch(
                "SELECT pid,state FROM pg_stat_activity WHERE datname='stage1_test' AND state LIKE 'idle in transaction%'"
            )
        ]
    finally:
        await pg.close()
    report = {
        "sessions": sessions,
        "messages": messages,
        "runs": runs,
        "mysql_active_transactions": transactions,
        "pg_idle_transactions": pg_transactions,
        "ui_session_locks": locks,
    }
    with (OUT / "database-after.json").open("x", encoding="utf-8") as output:
        output.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    assert not transactions and not pg_transactions and not locks
    assert all(run["status"] in {"stopped", "completed"} for run in runs)
    print(json.dumps(report, ensure_ascii=False, indent=2))


asyncio.run(main())
