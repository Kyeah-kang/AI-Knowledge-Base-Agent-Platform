/** Agent UI state derived from protocol metadata, never from truncated tool text. */
export type ToolStatus = "running" | "done" | "error" | "waiting_approval";

export interface ToolCallItem {
  tool_call_id?: string;
  name: string;
  arguments: string;
  result?: string;
  error_type?: string | null;
  status: ToolStatus;
}

export interface ToolResultEvent {
  tool_call_id?: string;
  name: string;
  result?: string;
  status?: string;
  error_type?: string | null;
}

export function toolResultStatus(data: ToolResultEvent): ToolStatus {
  if (data.status === "waiting_approval" || data.error_type === "approval_required") return "waiting_approval";
  if (data.status === "failed" || data.error_type) return "error";
  return "done";
}

export function applyToolResult(items: ToolCallItem[], data: ToolResultEvent): ToolCallItem[] {
  const index = data.tool_call_id
    ? items.findIndex((item) => item.tool_call_id === data.tool_call_id)
    : items.findIndex((item) => item.name === data.name && (item.status === "running" || item.status === "waiting_approval"));
  if (index < 0) return items;
  return items.map((item, i) => i === index
    ? { ...item, result: data.result ?? item.result, error_type: data.error_type, status: toolResultStatus(data) }
    : item);
}

export function finishAgentTurn(content: string, items: ToolCallItem[], status?: string) {
  const notice = status === "waiting_approval" ? "工具调用等待人工审批。"
    : status === "failed" ? "Agent 执行失败。" : "";
  return {
    content: notice && !content.includes(notice) ? `${content}${content ? "\n\n" : ""}${notice}` : content || "本轮执行结束，未返回回答。",
    toolCalls: items.map((item) => item.status === "running"
      ? { ...item, status: "error" as const } : item),
  };
}

export function restoreToolCalls(value: unknown): ToolCallItem[] | undefined {
  if (!Array.isArray(value)) return undefined;
  return value.filter((item): item is ToolResultEvent => item !== null && typeof item === "object" && typeof item.name === "string")
    .map((item) => ({
      name: item.name,
      arguments: "",
      tool_call_id: typeof item.tool_call_id === "string" ? item.tool_call_id : undefined,
      result: typeof item.result === "string" ? item.result : undefined,
      error_type: typeof item.error_type === "string" ? item.error_type : null,
      status: toolResultStatus(item),
    }));
}
