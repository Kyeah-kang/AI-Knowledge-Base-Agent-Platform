"""
知识库数据访问层

封装对 knowledge_bases 表的数据库操作。
"""

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_base import KnowledgeBase
from app.models.tenant import TenantMembership
from app.repositories.base import BaseRepository


# 专门操作知识库表的工具类
class KnowledgeBaseRepository(BaseRepository[KnowledgeBase]):
    """知识库 Repository"""

    def __init__(self, db: AsyncSession):
        # 调用父类 BaseRepository 的初始化方法，并把 db 和 KnowledgeBase 传给父类
        super().__init__(db, KnowledgeBase)

    async def count_by_owner(self, owner_id: int) -> int:
        """某个用户拥有的知识库数量（Dashboard 真实统计用，P2-9）"""
        result = await self.db.execute(
            select(func.count(self.model.id)).where(
                self.model.owner_id == owner_id,
                self.model.deleted_at.is_(None),
            )
        )
        return result.scalar_one()

    # 根据用户 ID 查询这个用户拥有的知识库，并支持分页
    async def get_by_owner_id(
        self, owner_id: int, skip: int = 0, limit: int = 20
    ) -> tuple[list[KnowledgeBase], int]:
        """
        获取某个用户的所有知识库，按更新时间倒序,并支持分页。
        返回 (items, total)。
        """
        # 总数(查询这个用户一共有多少个知识库)
        count_query = select(func.count(self.model.id)).where(
            self.model.owner_id == owner_id,
            self.model.deleted_at.is_(None),
        )
        # 把这条查询发给数据库执行
        total_result = await self.db.execute(count_query)
        # scalar_one() 直接拿到 count(*) 的结果（一个整数），如果没有结果或多于一个结果会抛异常
        total = total_result.scalar_one()

        # 分页查询(查询具体的知识库列表)
        query = (
            select(self.model)
            .where(
                self.model.owner_id == owner_id,
                self.model.deleted_at.is_(None),
            )
            .order_by(self.model.updated_at.desc())    # 按照更新时间倒序排列(最近更新的知识库排在最前面)
            .offset(skip)                              # 跳过前 skip 条记录
            .limit(limit)                              # 最多返回 limit 条记录
        )
        result = await self.db.execute(query)
        items = list(result.scalars().all())

        # 返回当前页的知识库列表, 总数量
        return items, total

    # 校验知识库是否属于当前用户
    async def verify_owner(self, kb_id: int, owner_id: int) -> KnowledgeBase | None:
        """
        验证知识库是否属于该用户（多租户安全校验）。
        返回知识库对象或 None。
        """
        # 查询 ID 等于 kb_id，并且 owner_id 等于当前用户 ID 的知识库
        result = await self.db.execute(
            select(self.model).where(
                self.model.id == kb_id,
                self.model.owner_id == owner_id,
                self.model.deleted_at.is_(None),
            )
        )
        # 如果查到了唯一一条数据，就返回它；如果没查到，就返回 None
        return result.scalar_one_or_none()

    async def verify_access(self, kb_id: int, user_id: int) -> KnowledgeBase | None:
        """校验请求用户是否能读取知识库。

        owner 保留完整读取权。共享库必须同时满足同租户有效成员和
        access_scope=tenant，避免仅凭可猜测的 knowledge_base_id 越权。
        """
        membership = and_(
            TenantMembership.tenant_id == KnowledgeBase.tenant_id,
            TenantMembership.user_id == user_id,
            TenantMembership.is_active.is_(True),
        )
        result = await self.db.execute(
            select(KnowledgeBase)
            .outerjoin(TenantMembership, membership)
            .where(
                KnowledgeBase.id == kb_id,
                KnowledgeBase.deleted_at.is_(None),
                or_(
                    KnowledgeBase.owner_id == user_id,
                    and_(
                        KnowledgeBase.access_scope == "tenant",
                        TenantMembership.user_id == user_id,
                    ),
                ),
            )
        )
        return result.scalar_one_or_none()

    async def get_tenant_id_for_user(self, user_id: int) -> int | None:
        result = await self.db.execute(
            select(TenantMembership.tenant_id)
            .where(
                TenantMembership.user_id == user_id,
                TenantMembership.is_active.is_(True),
            )
            .order_by(TenantMembership.tenant_id)
            .limit(1)
        )
        return result.scalar_one_or_none()

    # ─── 软删除 / 恢复（P2-3）───

    async def soft_delete(self, kb_id: int) -> bool:
        """标记删除（不物理删除，管理员可恢复）"""
        from app.utils.datetime_utils import utc_now

        kb = await self.get(kb_id)
        if kb is None or kb.deleted_at is not None:
            return False
        kb.deleted_at = utc_now()
        await self.db.flush()
        return True

    async def restore(self, kb_id: int) -> bool:
        """恢复软删除的知识库"""
        result = await self.db.execute(
            select(self.model).where(
                self.model.id == kb_id, self.model.deleted_at.isnot(None)
            )
        )
        kb = result.scalar_one_or_none()
        if kb is None:
            return False
        kb.deleted_at = None
        await self.db.flush()
        return True
