import { Tag } from "antd";
import type { ToolStatus } from "../lib/agentStreamState";

const presentations: Record<ToolStatus, { color: string; text: string }> = {
  running: { color: "processing", text: "执行中..." },
  done: { color: "green", text: "完成" },
  error: { color: "red", text: "失败" },
  waiting_approval: { color: "orange", text: "待审批" },
};

export default function AgentToolStatus({ status }: { status: ToolStatus }) {
  const { color, text } = presentations[status];
  return <Tag color={color}>{text}</Tag>;
}
