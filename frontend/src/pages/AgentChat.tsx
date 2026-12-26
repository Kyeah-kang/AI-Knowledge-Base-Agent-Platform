// Agent 对话页面 — 工具调用可视化 + SSE 流式

import { useState, useRef, useEffect } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { App, Input, Button, Select, Spin, Tooltip } from "antd";
import {
  ArrowUpOutlined, BookOutlined, CopyOutlined, PlusOutlined, ReloadOutlined,
  RightOutlined, StopOutlined,
} from "@ant-design/icons";
import { getKnowledgeBases } from "../api/knowledgeBase";
import { useSSE } from "../hooks/useSSE";
import { useResource } from "../hooks/useResource";
import { API_BASE } from "../api/client";
import { SidebarSlot } from "../components/SidebarSlot";
import MarkdownMessage from "../components/MarkdownMessage";
import { AgentToolCalls, AgentToolLabel } from "../components/AgentToolStatus";
import { applyToolResult, finishAgentTurn, restoreToolCalls } from "../lib/agentStreamState";
import type { ToolCallItem } from "../lib/agentStreamState";
import { copyAnswer } from "../lib/copyAnswer";
import { getAgentTools, hasKnownExecutor } from "../api/agent";
import { getSessionDetail, type Citation } from "../api/chat";
import "./Chat.css";
import "./AgentChat.css";

interface MessageItem {
  id: number;
  role: "user" | "assistant";
  content: string;
  toolCalls?: ToolCallItem[];
  citations?: Citation[];
  runId?: string;
}

async function loadLibraries() {
  const { data } = await getKnowledgeBases(1, 50);
  return data.data.items.map((kb) => ({ label: kb.name, value: kb.id }));
}

async function loadTools() {
  const tools = (await getAgentTools(true)).data.data;
  return tools.filter((tool) => tool.enabled && !tool.disabled_at && hasKnownExecutor(tool));
}

function ToolSidebar() {
  const { data: tools, failed, reload } = useResource(loadTools);
  return (
    <SidebarSlot>
      <div className="agent-tools-heading">可用工具</div>
      <div className="agent-tools">
        {failed ? (
          <Button type="text" icon={<ReloadOutlined />} onClick={reload}>重新加载工具</Button>
        ) : !tools ? (
          <Spin size="small" />
        ) : !tools.length ? (
          <p>暂无可用工具</p>
        ) : tools.map((tool) => (
          <details key={tool.id}>
            <summary>
              <AgentToolLabel name={tool.name} label={tool.display_name} />
              <RightOutlined />
            </summary>
            <p>{tool.description || "暂无工具描述"}</p>
          </details>
        ))}
      </div>
    </SidebarSlot>
  );
}

type ReplyProps = Pick<MessageItem, "content" | "toolCalls" | "runId" | "citations"> & { streaming?: boolean };

function AgentReply({ content, toolCalls, runId, citations, streaming }: ReplyProps) {
  const { message } = App.useApp();
  return (
    <div className="chat-answer">
      <div className="chat-author"><img src="/brand.svg" alt="" />Agent 助手</div>
      {toolCalls && <AgentToolCalls calls={toolCalls} />}
      {content && <MarkdownMessage content={content} sources={{ citations }} />}
      {streaming && <Spin size="small" aria-label="生成中" />}
      <div className="chat-message-tools">
        {!streaming && content && (
          <Tooltip title="复制回答">
            <Button type="text" icon={<CopyOutlined />} aria-label="复制回答" onClick={() => copyAnswer(content, message)} />
          </Tooltip>
        )}
        {runId && <span className="agent-run-id">运行 ID：{runId}</span>}
      </div>
    </div>
  );
}

export default function AgentChat() {
  const location = useLocation();
  // 首次收到会话 ID 时只更新地址，继续接收当前流。主动导航时重新挂载并清理旧请求。
  const conversationKey = location.state?.agentKey ?? location.key;
  return (
    <div className="chat-page">
      <ToolSidebar />
      <AgentConversation key={conversationKey} conversationKey={conversationKey} />
    </div>
  );
}

function AgentConversation({ conversationKey }: { conversationKey: string }) {
  const { message } = App.useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const [sid] = useState(() => searchParams.get("session_id"));
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const libraries = useResource(loadLibraries);
  const [selectedKbIds, setSelectedKbIds] = useState<number[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(Boolean(sid));
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamContent, setStreamContent] = useState("");
  const [currentToolCalls, setCurrentToolCalls] = useState<ToolCallItem[]>([]);
  const [runId, setRunId] = useState<string | undefined>();
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const { connect, stop } = useSSE();
  const msgIdRef = useRef(0);

  const [sessionId, setSessionId] = useState<number | null>(null);
  // 用 ref 保存"最新值"：onDone 是连接建立那一刻形成的闭包，读不到之后的 state 更新。
  // 这正是 P0-5「流式结束后答案变空」的根因。
  const streamContentRef = useRef("");
  const toolCallsRef = useRef<ToolCallItem[]>([]);
  const citationsRef = useRef<Citation[]>([]);
  const runIdRef = useRef<string | undefined>(undefined);
  const turnStatusRef = useRef<string | undefined>(undefined);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ block: "end" });
  }, [messages, streamContent, currentToolCalls]);

  useEffect(() => {
    if (!sid) return;
    let active = true;
    const loadHistory = async () => {
      try {
        const res = await getSessionDetail(Number(sid));
        if (!active) return;
        const detail = res.data.data;
        setSessionId(detail.id);
        setMessages(
          detail.messages.map((m) => ({
            id: ++msgIdRef.current,
            role: m.role,
            content: m.content,
            citations: m.citations ?? m.extra_meta?.citations,
            runId: m.extra_meta?.run_id ?? undefined,
            toolCalls: restoreToolCalls(m.extra_meta?.tool_calls),
          }))
        );
      } catch {
        if (active) message.error("加载历史对话失败");
      } finally {
        if (active) setLoadingHistory(false);
      }
    };
    void loadHistory();
    return () => { active = false; };
  }, [sid, message]);

  function newConversation() {
    if (isStreaming) return;
    setSearchParams({}, { replace: true });
  }

  const nextId = () => ++msgIdRef.current;

  const handleSend = () => {
    if (!input.trim() || isStreaming || loadingHistory) return;

    const userContent = input.trim();
    setInput("");

    setMessages((prev) => [
      ...prev,
      { id: nextId(), role: "user", content: userContent },
    ]);

    setIsStreaming(true);
    setStreamContent("");
    setCurrentToolCalls([]);
    streamContentRef.current = "";
    toolCallsRef.current = [];
    citationsRef.current = [];
    runIdRef.current = undefined;
    turnStatusRef.current = undefined;
    setRunId(undefined);

    // 消息内容与 session_id 都走 POST body（P1-12）
    const url = `${API_BASE}/agent/chat/stream`;

    connect(
      url,
      {
        onSession: (data) => {
          // 后端首次会新建会话并回传 id，记住它，后续追问才在同一个会话里
          if (!data?.session_id) return;
          setSessionId(data.session_id);
          if (!sessionId) {
            setSearchParams({ session_id: String(data.session_id) }, {
              replace: true, state: { agentKey: conversationKey },
            });
          }
        },
        onRag: (data) => {
          if (Array.isArray(data?.citations)) citationsRef.current = data.citations;
        },
        onRun: (data) => {
          runIdRef.current = data.run_id;
          setRunId(data.run_id);
        },
        onRefusal: (data) => {
          const notice = data.message || "资料不足，无法基于所选知识库回答。";
          streamContentRef.current += `${streamContentRef.current ? "\n\n" : ""}${notice}${data.reason ? `（原因：${data.reason}）` : ""}`;
          setStreamContent(streamContentRef.current);
        },
        onApprovalRequired: (data) => {
          turnStatusRef.current = "waiting_approval";
          if (data.run_id) {
            runIdRef.current = data.run_id;
            setRunId(data.run_id);
          }
          toolCallsRef.current = applyToolResult(toolCallsRef.current, {
            name: data.name ?? "", tool_call_id: data.tool_call_id, status: "waiting_approval",
          });
          setCurrentToolCalls(toolCallsRef.current);
          const notice = `工具调用等待人工审批。${data.approval_id ? `审批编号：${data.approval_id}` : ""}`;
          streamContentRef.current += `${streamContentRef.current ? "\n\n" : ""}${notice}`;
          setStreamContent(streamContentRef.current);
        },
        onToolCall: (data) => {
          if (data.tool_call_id && toolCallsRef.current.some((item) => item.tool_call_id === data.tool_call_id)) return;
          toolCallsRef.current = [
            ...toolCallsRef.current,
            { name: data.name, arguments: data.arguments, tool_call_id: data.tool_call_id, status: "running" },
          ];
          setCurrentToolCalls(toolCallsRef.current);
        },
        onToolResult: (data) => {
          toolCallsRef.current = applyToolResult(toolCallsRef.current, data);
          setCurrentToolCalls(toolCallsRef.current);
        },
        onToken: (token) => {
          streamContentRef.current += token;
          setStreamContent(streamContentRef.current);
        },
        onDone: (data) => {
          // 从 ref 读最新值：闭包里的 streamContent / currentToolCalls 是连接建立那一刻的旧值
          const final = finishAgentTurn(streamContentRef.current, toolCallsRef.current, data?.status ?? turnStatusRef.current);
          const citations = citationsRef.current;
          setMessages((prev) => [
            ...prev,
            {
              id: nextId(),
              role: "assistant",
              content: final.content,
              citations,
              toolCalls: final.toolCalls.length > 0 ? final.toolCalls : undefined,
              runId: data?.run_id ?? runIdRef.current,
            },
          ]);
          setIsStreaming(false);
          setStreamContent("");
          setCurrentToolCalls([]);
          streamContentRef.current = "";
          toolCallsRef.current = [];
        },
        onAborted: () => {
          const partialContent = streamContentRef.current;
          const stoppedToolCalls = toolCallsRef.current.map((tc) =>
            tc.status === "running" ? { ...tc, status: "error" as const } : tc
          );
          setMessages((prev) => [...prev, {
            id: nextId(), role: "assistant",
            content: `${partialContent}\n\n（已停止生成）`,
            toolCalls: stoppedToolCalls,
            runId: runIdRef.current,
          }]);
          setIsStreaming(false);
          setStreamContent("");
          setCurrentToolCalls([]);
          streamContentRef.current = "";
          toolCallsRef.current = [];
        },
        onError: (msg) => {
          message.error(msg);
          // 已经收到的部分回答不要丢：追加一条带中断说明的消息
          const partial = streamContentRef.current;
          const final = finishAgentTurn(partial, toolCallsRef.current, "failed");
          setMessages((prev) => [...prev, {
            id: nextId(), role: "assistant",
            content: `${final.content}\n\n（生成中断：${msg}）`,
            toolCalls: final.toolCalls,
            runId: runIdRef.current,
          }]);
          setIsStreaming(false);
          setStreamContent("");
          setCurrentToolCalls([]);
          streamContentRef.current = "";
          toolCallsRef.current = [];
        },
      },
      {
        // 消息内容与 session_id 都走 body
        method: "POST",
        body: {
          content: userContent,
          session_id: sessionId,
          knowledge_base_ids: selectedKbIds,
        },
      }
    );
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <>
      <header className="chat-topbar">
        <h1>Agent 对话</h1>
        <Button icon={<PlusOutlined />} onClick={newConversation} disabled={isStreaming}>
          新建对话
        </Button>
      </header>
      <div className="chat-scroll">
        <div className="chat-thread">
          {loadingHistory ? (
            <div className="chat-welcome"><Spin /></div>
          ) : messages.length === 0 && !isStreaming ? (
            <div className="chat-welcome">
              <img src="/brand.svg" alt="" />
              <h2>交给 Agent 处理</h2>
              <p>描述你的任务，Agent 会按需调用可用工具。</p>
            </div>
          ) : messages.map((msg) => msg.role === "user" ? (
            <div className="chat-question" key={msg.id}>
              <div className="chat-bubble">{msg.content}</div>
            </div>
          ) : (
            <AgentReply key={msg.id} content={msg.content} runId={msg.runId} toolCalls={msg.toolCalls} citations={msg.citations} />
          ))}
          {isStreaming && (
            <AgentReply content={streamContent} runId={runId} toolCalls={currentToolCalls} streaming />
          )}
          <div ref={messagesEndRef} />
        </div>
      </div>
      <div className="chat-dock">
        <div className="chat-composer">
          <Input.TextArea
            variant="borderless"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            aria-label="输入消息"
            placeholder={messages.length ? "继续向 Agent 提问…" : "输入消息，Enter 发送，Shift+Enter 换行"}
            autoSize={{ minRows: 2, maxRows: 6 }}
            disabled={isStreaming || loadingHistory}
          />
          <div className="chat-actions">
            {libraries.failed ? (
              <Button type="text" icon={<ReloadOutlined />} onClick={libraries.reload}>重新加载知识库</Button>
            ) : (
              <Select
                className="chat-kb-select"
                aria-label="选择知识库"
                mode="multiple"
                prefix={<BookOutlined />}
                variant="filled"
                placeholder="选择知识库（可选）"
                loading={!libraries.data}
                options={libraries.data}
                value={selectedKbIds}
                onChange={setSelectedKbIds}
                maxTagCount="responsive"
                popupMatchSelectWidth={260}
                allowClear
              />
            )}
            {isStreaming ? (
              <Tooltip title="停止生成">
                <Button type="primary" danger className="chat-send" icon={<StopOutlined />} aria-label="停止生成" onClick={stop} />
              </Tooltip>
            ) : (
              <Button
                type="primary"
                className="chat-send"
                icon={<ArrowUpOutlined />}
                aria-label="发送"
                title="发送"
                onClick={handleSend}
                disabled={loadingHistory || !input.trim()}
              />
            )}
          </div>
        </div>
      </div>
    </>
  );
}
