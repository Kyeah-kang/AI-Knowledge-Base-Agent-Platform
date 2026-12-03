# 手动脚本：需自行运行，不参与 pytest / CI（P2-1 归位）
"""Drop and recreate document_chunks table"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import text

from app.database.base import PostgreSQLBase
from app.database.session import pg_engine


async def main():
    async with pg_engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.execute(text("DROP TABLE IF EXISTS document_chunks CASCADE"))
        await conn.run_sync(PostgreSQLBase.metadata.create_all)
        print("document_chunks 表已重建（带 pgvector Vector 类型）")


asyncio.run(main())

# ── 危险操作守卫（P2-1）───────────────────────────────────────────
# 这个脚本会 DROP 掉 document_chunks 表（连带全部向量），
# 必须显式传 --yes 才执行，避免误跑把生产数据清了。
if __name__ == "__main__" and "--yes" not in sys.argv:
    print("拒绝执行：本脚本会 DROP 表 document_chunks（连同全部向量数据）。")
    print("确认要这么做，请加参数：python scripts/dev/reset_pg_table.py --yes")
    sys.exit(1)
