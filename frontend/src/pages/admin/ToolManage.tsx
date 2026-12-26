import { useState } from "react";
import { Grid, Table, Tag, message, Switch, Tooltip, type TableColumnsType } from "antd";
import { getAgentTools, hasKnownExecutor, toggleAgentTool, type AgentTool } from "../../api/agent";
import { useResource } from "../../hooks/useResource";
import { localTime } from "../../lib/apiTime";
import Management from "./Management";

const loadTools = async () => (await getAgentTools(false)).data.data;

export default function ToolManage() {
  const { data, failed, reload } = useResource(loadTools);
  const [pending, setPending] = useState<number>();
  const [notice, holder] = message.useMessage();
  const compact = !Grid.useBreakpoint().xl;
  const toggle = async (id: number) => {
    setPending(id);
    try {
      await toggleAgentTool(id);
      notice.success("工具状态已更新");
      reload();
    } catch { notice.error("更新工具状态失败"); }
    finally { setPending(undefined); }
  };

  const executable = (tool: AgentTool) => hasKnownExecutor(tool)
    ? <Tag color="blue">已实现</Tag>
    : <Tooltip title="仅定义了工具参数，后端还没有实现对应的执行器。"><Tag color="orange">仅展示</Tag></Tooltip>;
  const detail: TableColumnsType<AgentTool> = compact ? [
    { title: "工具", key: "detail", render: (_, tool) => (
      <div className="admin-detail">
        <strong>{tool.display_name}</strong>
        <small>{tool.name} · ID {tool.id}</small>
        <p>{tool.description}</p>
        {executable(tool)}
        <small>创建于 {localTime(tool.created_at)}</small>
      </div>
    ) },
  ] : [
    { title: "工具", key: "tool", width: 190, render: (_, tool) => <><strong>{tool.display_name}</strong><small>{tool.name} · ID {tool.id}</small></> },
    { title: "描述", dataIndex: "description" },
    { title: "状态", dataIndex: "enabled", width: 90, render: (enabled) => <Tag color={enabled ? "green" : "default"}>{enabled ? "启用" : "禁用"}</Tag> },
    { title: "执行器", key: "executor", width: 102, render: (_, tool) => executable(tool) },
    { title: "创建时间", dataIndex: "created_at", width: 176, render: localTime },
  ];
  const columns: TableColumnsType<AgentTool> = [
    ...detail,
    { title: "启用", key: "action", width: 82, render: (_, tool) => (
      <Switch aria-label={"启用工具 " + tool.display_name} checked={tool.enabled} loading={pending === tool.id}
        disabled={pending !== undefined} onChange={() => toggle(tool.id)} />
    ) },
  ];

  return (
    <Management title="Agent 工具管理" summary="标记为「仅展示」的工具缺少后端执行器，即使启用，Agent 也无法调用。" failed={failed} retry={reload}>
      {holder}
      <Table dataSource={data} columns={columns} rowKey="id" loading={!data} pagination={false} />
    </Management>
  );
}
