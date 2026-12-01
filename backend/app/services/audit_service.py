"""
 审计服务（P2-3）

原则：**审计失败绝不阻断业务**。
  审计是"旁路证据"，不能因为写日志失败就让用户的删除操作回滚——
  但也不能静默：失败要打 warning 并计数，运维看得见。
"""

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import metrics
from app.core.request_context import get_client_ip, get_request_id
from app.repositories.audit_repo import AuditLogRepository

logger = logging.getLogger(__name__)


class AuditService:
    """记录"谁/何时/对什么/做了什么" """

    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = AuditLogRepository(db)

    async def record(
        self,
        action: str,
        *,
        user_id: int | None = None,
        username: str | None = None,
        resource_type: str | None = None,
        resource_id: int | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """
        写一条审计记录。

        不 commit：让它和业务变更落在**同一个事务**里，
        业务回滚时审计也不会留下"删了但没删"的假记录。
        """
        try:
            # 用 SAVEPOINT：审计写失败只回滚这一小段。
            # 否则 MySQL 一旦报错（比如表不存在），整个 session 会进入"待回滚"状态，
            # 后面的业务 commit 也跟着失败 —— 那就成了"审计拖垮业务"。
            async with self.db.begin_nested():
                await self.repo.create(
                    action=action,
                    user_id=user_id,
                    username=username,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    detail=detail,
                    ip=get_client_ip(),
                    request_id=get_request_id(),
                )
            metrics.incr("audit_log_total", action=action)
        except Exception as e:  # noqa: BLE001 - 审计失败不允许影响主流程
            metrics.incr("audit_log_total", status="error")
            logger.warning("审计写入失败（不影响业务）: %s", e)
