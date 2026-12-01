"""
 审计日志数据访问层（P2-3）
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


class AuditLogRepository:
    """审计日志 Repository（只增不改：审计记录不可编辑）"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, **kwargs) -> AuditLog:
        """写入一条审计记录（不 commit，跟随调用方事务）"""
        log = AuditLog(**kwargs)
        self.db.add(log)
        await self.db.flush()
        return log

    async def list_logs(
        self,
        user_id: int | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[AuditLog], int]:
        """按条件分页查询，返回 (items, total)"""
        conditions = []
        if user_id is not None:
            conditions.append(AuditLog.user_id == user_id)
        if action:
            conditions.append(AuditLog.action == action)
        if resource_type:
            conditions.append(AuditLog.resource_type == resource_type)

        count_query = select(func.count(AuditLog.id))
        query = select(AuditLog)
        for cond in conditions:
            count_query = count_query.where(cond)
            query = query.where(cond)

        total = (await self.db.execute(count_query)).scalar_one()
        result = await self.db.execute(
            query.order_by(AuditLog.id.desc()).offset(skip).limit(limit)
        )
        return list(result.scalars().all()), total

    async def count_by_action(self, since=None) -> dict[str, int]:
        """按动作聚合计数（运维看"最近谁在删东西"）"""
        query = select(AuditLog.action, func.count(AuditLog.id)).group_by(AuditLog.action)
        if since is not None:
            query = query.where(AuditLog.created_at >= since)
        rows = await self.db.execute(query)
        return {row[0]: int(row[1]) for row in rows.all()}
