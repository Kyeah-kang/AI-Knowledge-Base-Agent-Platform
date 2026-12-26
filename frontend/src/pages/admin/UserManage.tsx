import { useCallback, useState } from "react";
import { Grid, Table, Tag, message, Switch, type TableColumnsType } from "antd";
import { getUsers, toggleUserStatus, type UserInfo } from "../../api/user";
import { DEFAULT_PAGE_SIZE } from "../../utils/constants";
import { useResource } from "../../hooks/useResource";
import { localTime } from "../../lib/apiTime";
import Management from "./Management";

export default function UserManage() {
  const [page, setPage] = useState(1);
  const [pending, setPending] = useState<number>();
  const [notice, holder] = message.useMessage();
  const compact = !Grid.useBreakpoint().lg;
  const load = useCallback(async () => (await getUsers(page, DEFAULT_PAGE_SIZE)).data.data, [page]);
  const { data, failed, reload } = useResource(load);

  const toggle = async (id: number) => {
    setPending(id);
    try {
      const result = await toggleUserStatus(id);
      notice.success(result.data.data.is_active ? "用户已启用" : "用户已禁用");
      reload();
    } catch { notice.error("更新用户状态失败"); }
    finally { setPending(undefined); }
  };

  const detail: TableColumnsType<UserInfo> = compact ? [
    { title: "用户", key: "detail", render: (_, user) => (
      <div className="admin-detail">
        <strong>{user.username}</strong>
        <small>ID {user.id} · {user.is_admin ? "管理员" : "普通用户"}</small>
        <small>注册于 {localTime(user.created_at)}</small>
      </div>
    ) },
  ] : [
    { title: "用户名", dataIndex: "username", render: (name, user) => <><strong>{name}</strong><small>ID {user.id}</small></> },
    { title: "角色", dataIndex: "is_admin", width: 105, render: (admin) => admin ? <Tag color="blue">管理员</Tag> : <Tag>用户</Tag> },
    { title: "状态", dataIndex: "is_active", width: 100, render: (active) => <Tag color={active ? "green" : "default"}>{active ? "已激活" : "已禁用"}</Tag> },
    { title: "注册时间", dataIndex: "created_at", width: 200, render: localTime },
  ];
  const columns: TableColumnsType<UserInfo> = [
    ...detail,
    { title: "启用", key: "action", width: 82, render: (_, user) => (
      <Switch aria-label={"启用用户 " + user.username} checked={user.is_active} loading={pending === user.id}
        disabled={pending !== undefined} onChange={() => toggle(user.id)} />
    ) },
  ];

  return (
    <Management title="用户管理" summary="查看注册用户，管理账户的启用状态。" failed={failed} retry={reload}>
      {holder}
      <Table dataSource={data?.items} columns={columns} rowKey="id" loading={!data}
        pagination={{ current: page, total: data?.total, pageSize: DEFAULT_PAGE_SIZE, onChange: setPage,
          showSizeChanger: false, responsive: true, showTotal: (total) => "共 " + total + " 个用户" }} />
    </Management>
  );
}
