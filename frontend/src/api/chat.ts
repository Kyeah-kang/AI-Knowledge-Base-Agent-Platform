// Chat API

import client, { API_BASE } from "./client";
import type { PaginatedData } from "./knowledgeBase";

export interface ChatSession {
  id: number;
  title: string;
  model_name: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

/** 普通对话和 Agent 共用的引用，来自 SSE 的 `event: rag` 或历史消息。 */
export interface Citation {
  citation_id?: number;
  document_id: number;
  document_name: string;
  // Agent 只返回切片 ID，不提供段号和相似度。
  chunk_index?: number | null;
  similarity?: number | null;
  snippet: string;
  page_no?: number | null;
  section_path?: string | null;
  chunk_id?: number | null;
  parent_chunk_id?: number | null;
  chunk_type?: string;
  rerank_score?: number;
}

export interface ChatMessage {
  id: number;
  session_id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  /** 该条回答引用了哪些资料（仅 assistant 且有 RAG 时有值） */
  citations?: Citation[];
  extra_meta?: {
    citations?: Citation[];
    run_id?: string | null;
    agent_status?: string;
    tool_calls?: unknown;
  } | null;
}

export interface SessionDetail extends Omit<ChatSession, "message_count"> {
  messages: ChatMessage[];
  /** 详情返回的总条数可能大于被截断的 messages 长度。 */
  message_total?: number;
}

export interface ModelOptions {
  models: string[];
  default: string;
  fallbacks: string[];
}

/** 可用模型列表（P2-4）：后端按白名单返回，前端只负责展示 */
export const getModels = () =>
  client.get<{ code: number; data: ModelOptions }>("/chat/models");

export const createSession = (title?: string) =>
  client.post<{ code: number; data: ChatSession }>("/chat/sessions", {
    title: title || "新对话",
  });

export const getSessions = (page = 1, pageSize = 50) =>
  client.get<{ code: number; data: PaginatedData<ChatSession> }>(
    `/chat/sessions?page=${page}&page_size=${pageSize}`
  );

export const getSessionDetail = (id: number) =>
  client.get<{ code: number; data: SessionDetail }>(`/chat/sessions/${id}`);

export const updateSession = (id: number, title: string) =>
  client.put<{ code: number; data: ChatSession }>(`/chat/sessions/${id}`, { title });

export const deleteSession = (id: number) =>
  client.delete<{ code: number }>(`/chat/sessions/${id}`);

export const deleteMessage = (sessionId: number, messageId: number) =>
  client.delete<{ code: number; data: null }>(
    `/chat/sessions/${sessionId}/messages/${messageId}`
  );

export const editMessageStreamUrl = (sessionId: number, messageId: number) =>
  `${API_BASE}/chat/sessions/${sessionId}/messages/${messageId}/edit/stream`;

export const sendMessage = (
  sessionId: number,
  content: string,
  knowledgeBaseIds?: number[]
) =>
  client.post<{ code: number; data: ChatMessage }>(
    `/chat/sessions/${sessionId}/messages`,
    { content, knowledge_base_ids: knowledgeBaseIds }
  );
