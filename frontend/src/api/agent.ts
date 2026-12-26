// Agent API

import client from "./client";
import type { Citation } from "./chat";

export interface AgentTool {
  id: number;
  name: string;
  executor_name?: string | null;
  display_name: string;
  description: string;
  params_schema: Record<string, any>;
  enabled: boolean;
  disabled_at?: string | null;
  created_at: string;
}

// 只用于展示已实现的工具。具体调用仍受服务端角色、作用域与审批策略约束。
const knownExecutors = new Set(["web_search", "calculator", "knowledge_retrieval"]);

export function hasKnownExecutor(tool: Pick<AgentTool, "name" | "executor_name">) {
  return knownExecutors.has(tool.executor_name || tool.name);
}

export const agentChat = (data: {
  content: string;
  session_id?: number;
  system_prompt?: string;
  knowledge_base_ids?: number[];
}) =>
  client.post<{
    code: number;
    data: { reply: string; tool_calls: any[]; iterations: number; citations?: Citation[] };
  }>("/agent/chat", data);

export const getAgentTools = (enabledOnly = true) =>
  client.get<{ code: number; data: AgentTool[] }>(
    `/agent/tools?enabled_only=${enabledOnly}`
  );

export const toggleAgentTool = (id: number) =>
  client.put<{ code: number; data: AgentTool }>(`/agent/tools/${id}/toggle`);
