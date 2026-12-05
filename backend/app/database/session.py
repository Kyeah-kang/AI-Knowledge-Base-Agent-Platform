"""
数据库会话管理 — 异步引擎 + 依赖注入
"""

import logging

import anyio
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

logger = logging.getLogger(__name__)


# MySQL 引擎与会话工厂
# 创建异步数据库引擎
mysql_engine = create_async_engine(
    settings.ASYNC_MYSQL_URL,
    pool_size=settings.DB_POOL_SIZE,  # 连接池保持的连接数，避免反复创建新连接
    max_overflow=settings.DB_MAX_OVERFLOW,  # 高峰时允许额外创建的连接数（总共 pool_size + max_overflow）
    pool_pre_ping=settings.DB_POOL_PRE_PING,  # 取出连接前先执行 SELECT 1 验证连接是否有效
    echo=settings.DB_ECHO_SQL,
)

# 会话工厂
MySQLAsyncSessionLocal = async_sessionmaker(
    bind=mysql_engine,
    class_=AsyncSession,
    expire_on_commit=False,  # 防止 commit 后所有模型对象过期（无法访问属性）
)


# PostgreSQL 引擎与会话工厂
pg_engine = create_async_engine(
    settings.POSTGRES_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=settings.DB_POOL_PRE_PING,
    echo=settings.DB_ECHO_SQL,
)

PostgreSQLAsyncSessionLocal = async_sessionmaker(
    bind=pg_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


# ─── pgvector 驱动检查 ───
# 本项目通过 SQLAlchemy 的 ``pgvector.sqlalchemy.Vector`` 类型访问向量列。
# 该类型自带 bind/result processor，已经负责把 Python list 编码成 pgvector
# 的文本表示；如果再给 asyncpg 安装 binary codec，SQLAlchemy 传出的字符串
# 会被 binary encoder 当成 list 解析，反而导致 DataError。因此这里仅检查
# 依赖是否存在，不在 SQLAlchemy 的 connect 事件里注册 asyncpg codec。
try:
    import pgvector.sqlalchemy  # noqa: F401

    _HAS_PGVECTOR_DRIVER = True
    logger.info("pgvector SQLAlchemy 类型已加载")
except ImportError:
    _HAS_PGVECTOR_DRIVER = False
    logger.warning("pgvector 未安装，Vector 类型不可用")


# FastAPI 依赖注入（Depends）— 请求生命周期管理
async def get_mysql_db() -> AsyncSession:
    """FastAPI 依赖注入：获取 MySQL 会话（业务数据）"""
    async with MySQLAsyncSessionLocal() as session:
        try:
            yield session  # 把会话交给路由函数
            # StreamingResponse 在客户端断开时可能取消请求任务；提交属于已进入
            # 依赖收尾的事务边界，必须在 shield 中完成，避免取消打断 aiomysql
            # 的 COMMIT 并让连接以半完成状态回到连接池。
            with anyio.CancelScope(shield=True):
                await session.commit()  # 成功后提交事务
        except BaseException:
            with anyio.CancelScope(shield=True):
                await session.rollback()  # 失败或取消后回滚事务
            raise
        finally:
            with anyio.CancelScope(shield=True):
                await session.close()  # 释放连接回连接池


async def get_pg_db() -> AsyncSession:
    """
    获取 PostgreSQL 会话（向量数据）。

    注意：HTTP 请求路径请用 `app.core.deps.get_vector_db` —— 它在本函数之上增加了
    "拿不到会话时降级为 None" 的能力，并且**不会**把路由抛出的业务异常吞掉。
    本函数保留给脚本与后台任务直接使用。
    """
    async with PostgreSQLAsyncSessionLocal() as session:
        try:
            yield session
            with anyio.CancelScope(shield=True):
                await session.commit()
        except BaseException:
            with anyio.CancelScope(shield=True):
                await session.rollback()
            raise
        finally:
            with anyio.CancelScope(shield=True):
                await session.close()
