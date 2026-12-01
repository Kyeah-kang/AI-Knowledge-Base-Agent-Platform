"""租户上下文仓储。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant import Tenant, TenantMembership
from app.models.user import User


class TenantRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_for_user(self, user_id: int) -> Tenant | None:
        """读取用户默认租户，供请求级检索上下文使用。"""
        result = await self.db.execute(
            select(Tenant)
            .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
            .where(
                TenantMembership.user_id == user_id,
                TenantMembership.is_active.is_(True),
            )
            .order_by(Tenant.id)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def ensure_for_user(self, user_id: int) -> Tenant:
        """为新用户建立个人默认租户，兼容尚未迁移的历史用户。"""
        user = await self.db.get(User, user_id)
        if user is None:
            raise ValueError(f"用户不存在: {user_id}")

        if user.default_tenant_id:
            tenant = await self.db.get(Tenant, user.default_tenant_id)
            if tenant is not None:
                return tenant

        tenant = Tenant(name=f"用户 {user_id} 的组织", slug=f"user-{user_id}")
        self.db.add(tenant)
        await self.db.flush()
        self.db.add(
            TenantMembership(tenant_id=tenant.id, user_id=user_id, role="owner")
        )
        user.default_tenant_id = tenant.id
        await self.db.flush()
        return tenant
