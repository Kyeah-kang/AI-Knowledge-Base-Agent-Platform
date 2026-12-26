// 智能对话页面 — SSE 流式输出 + 知识库选择

import { useCallback, useEffect, useState, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  App, Input, Button, Dropdown, Select, Space, Spin, Tooltip, Modal,
} from "antd";
import {
  ApiOutlined, ArrowUpOutlined, BookOutlined, CopyOutlined, DeleteOutlined, EditOutlined,
  EllipsisOutlined, MessageOutlined, PlusOutlined, ReloadOutlined, StopOutlined,
} from "@ant-design/icons";
import MarkdownMessage from "../components/MarkdownMessage";
import { AgentToolCalls } from "../components/AgentToolStatus";
import { restoreToolCalls } from "../lib/agentStreamState";
import { SidebarSlot, useCloseSidebar } from "../components/SidebarSlot";
import type { ChatMessage, Citation, ChatSession } from "../api/chat";
import {
  getSessions, createSession, getSessionDetail, updateSession, deleteSession, deleteMessage,
  editMessageStreamUrl, getModels,
} from "../api/chat";
import { getKnowledgeBases } from "../api/knowledgeBase";
import { API_BASE } from "../api/client";
import { useChatStore } from "../store/chatStore";
import { useSSE } from "../hooks/useSSE";
import { getChatSessionTitle } from "../lib/chatSessionTitle";
import { reconcileChatTurn } from "../lib/chatTurn";
import { copyAnswer } from "../lib/copyAnswer";
import "./Chat.css";
import "./AgentChat.css";

const { TextArea } = Input;

function AnswerHeader({ item }: { item: ChatMessage }) {
  const tools = restoreToolCalls(item.extra_meta?.tool_calls);
  const agent = item.extra_meta?.agent_status || item.extra_meta?.run_id || tools?.length;
  return (
    <>
      <div className="chat-author"><img src="/brand.svg" alt="" />{agent ? "Agent 助手" : "知识助手"}</div>
      {tools && <AgentToolCalls calls={tools} />}
    </>
  );
}

export default function Chat() {
  const { message, modal } = App.useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const setSessionUrl = useCallback((id: number | null) => {
    setSearchParams(id ? { session_id: String(id) } : {}, { replace: true });
  }, [setSearchParams]);
  const closeSidebar = useCloseSidebar();

  const {
    sessions, currentSessionId, messages, isStreaming,
    setSessions, setCurrentSession, setMessages, addMessage,
    setIsStreaming, appendToLastMessage, patchLastMessage, reset,
  } = useChatStore();

  const [input, setInput] = useState("");
  const [kbOptions, setKbOptions] = useState<{ label: string; value: number }[]>([]);
  const [selectedKbIds, setSelectedKbIds] = useState<number[]>([]);
  const [loading, setLoading] = useState(false);
  const [isPreparingSession, setIsPreparingSession] = useState(false);
  const [editingSession, setEditingSession] = useState<ChatSession | null>(null);
  const [sessionTitleDraft, setSessionTitleDraft] = useState("");
  const [isRenamingSession, setIsRenamingSession] = useState(false);
  const [editingMessageId, setEditingMessageId] = useState<number | null>(null);
  const [messageDraft, setMessageDraft] = useState("");
  const [sessionsLoading, setSessionsLoading] = useState(true);
  // P2-4：模型选择（不选就用后端默认；选项来自 /chat/models 白名单）
  const [models, setModels] = useState<string[]>([]);
  const [modelName, setModelName] = useState<string | undefined>(undefined);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const mounted = useRef(false);
  const { connect, stop } = useSSE();
  // 本地消息用负数 ID。只有确认已落库的用户消息才能编辑或删除。
  const pendingId = useRef(0);
  // 本轮 RAG 引用：放 ref 里，因为 onDone 是连接建立那一刻的闭包（读 state 会拿到旧值）
  const citationsRef = useRef<Citation[]>([]);
  // 上一轮发的内容，用于"重试"
  const lastSentRef = useRef<{
    content: string;
    kbIds: number[];
    editMessageId?: number;
    completed: boolean;
  } | null>(null);

  const clearTurn = useCallback(() => {
    lastSentRef.current = null;
    setEditingMessageId(null);
    setMessageDraft("");
  }, []);

  // 加载会话列表 + 知识库列表
  useEffect(() => {
    mounted.current = true;
    const init = async () => {
      setSessionsLoading(true);
      try {
        const [sessionRes, kbRes, modelRes] = await Promise.all([
          getSessions(1, 50),
          getKnowledgeBases(1, 50),
          getModels(),
        ]);
        if (!mounted.current) return;
        setSessions(sessionRes.data.data.items);
        setModels(modelRes.data.data.models);
        setModelName(modelRes.data.data.default);
        setKbOptions(
          kbRes.data.data.items.map((kb) => ({
            label: kb.name,
            value: kb.id,
          }))
        );
      } catch {
        if (mounted.current) message.error("加载数据失败");
      } finally {
        if (mounted.current) setSessionsLoading(false);
      }
    };
    reset();
    setSessions([]);
    void init();
    return () => { mounted.current = false; };
  }, [message, reset, setSessions]);

  // 由地址栏驱动历史会话切换。刚创建的会话已在内存中，不能用空历史覆盖流式回答。
  useEffect(() => {
    const sid = Number(searchParams.get("session_id"));
    const current = useChatStore.getState();
    if (current.currentSessionId === sid) {
      setLoading(false);
      return;
    }
    if (current.isStreaming) {
      if (current.currentSessionId) setSessionUrl(current.currentSessionId);
      return;
    }
    if (!Number.isSafeInteger(sid) || sid <= 0) {
      clearTurn();
      reset();
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    getSessionDetail(sid).then(
      ({ data }) => {
        if (cancelled) return;
        clearTurn();
        setCurrentSession(sid);
        setMessages(data.data.messages);
        setLoading(false);
      },
      () => {
        if (cancelled) return;
        message.error("加载会话失败");
        setSessionUrl(current.currentSessionId);
        setLoading(false);
      },
    );
    return () => { cancelled = true; };
  }, [searchParams, clearTurn, message, reset, setCurrentSession, setMessages, setSessionUrl]);

  // 自动滚动到底部
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  const handleNewSession = async () => {
    closeSidebar();
    setIsPreparingSession(true);
    try {
      const res = await createSession("新对话");
      if (!mounted.current) return;
      clearTurn();
      setSessions([res.data.data, ...sessions]);
      setCurrentSession(res.data.data.id);
      setSessionUrl(res.data.data.id);
      setMessages([]);
    } catch {
      message.error("创建会话失败");
    } finally {
      setIsPreparingSession(false);
    }
  };

  const handleDeleteSession = (session: ChatSession) => {
    modal.confirm({
      title: "删除这条会话？",
      content: `将永久删除「${session.title}」及其全部消息。`,
      okText: "删除会话",
      okType: "danger",
      cancelText: "取消",
      onOk: async () => {
        try {
          await deleteSession(session.id);
          if (!mounted.current) return;
          const current = useChatStore.getState();
          setSessions(current.sessions.filter((s) => s.id !== session.id));
          if (current.currentSessionId === session.id) {
            clearTurn();
            reset();
            setSessionUrl(null);
          }
        } catch {
          message.error("删除失败");
        }
      },
    });
  };

  const handleStartRename = (session: ChatSession) => {
    setEditingSession(session);
    setSessionTitleDraft(session.title);
  };

  const handleRenameSession = async () => {
    if (!editingSession) return;
    const title = sessionTitleDraft.trim();
    if (!title) {
      message.warning("会话名称不能为空");
      return;
    }
    if (title.length > 100) {
      message.warning("会话名称不能超过 100 个字符");
      return;
    }

    setIsRenamingSession(true);
    try {
      const updated = (await updateSession(editingSession.id, title)).data.data;
      setSessions(
        useChatStore.getState().sessions.map((session) =>
          session.id === editingSession.id
            ? { ...session, ...updated, message_count: session.message_count }
            : session,
        ),
      );
      message.success("会话名称已更新");
      setEditingSession(null);
    } catch {
      message.error("修改会话名称失败");
    } finally {
      setIsRenamingSession(false);
    }
  };

  const handleDeleteMessage = (messageId: number) => {
    if (!currentSessionId || isStreaming) return;
    const sessionId = currentSessionId;
    modal.confirm({
      title: "删除这条消息及之后的对话？",
      content: "该消息之后的所有问题和回答也会一并删除，此操作无法撤销。",
      okText: "删除消息",
      okType: "danger",
      cancelText: "取消",
      onOk: async () => {
        try {
          await deleteMessage(sessionId, messageId);
          const current = useChatStore.getState();
          if (!mounted.current || current.currentSessionId !== sessionId) return;
          clearTurn();
          const index = current.messages.findIndex((item) => item.id === messageId);
          if (index >= 0) setMessages(current.messages.slice(0, index));
          refreshSessions();
          message.success("消息及后续对话已删除");
        } catch {
          message.error("删除消息失败");
        }
      },
    });
  };

  const refreshSessions = () =>
    getSessions(1, 50)
      .then((res) => { if (mounted.current) setSessions(res.data.data.items); })
      .catch(() => undefined);

  const refreshConversation = async (sessionId: number) => {
    const completedTurn = lastSentRef.current;
    try {
      const res = await getSessionDetail(sessionId);
      if (!mounted.current) return;
      const current = useChatStore.getState();
      if (current.currentSessionId === sessionId && lastSentRef.current === completedTurn) {
        setMessages(reconcileChatTurn(current.messages, res.data.data));
      }
    } catch {
      // Keep the streamed UI if refresh fails; the user can retry or reopen the session.
    }
    refreshSessions();
  };

  const streamMessage = (
    sessionId: number,
    userContent: string,
    kbIds: number[],
    editMessageId?: number,
  ) => {
    lastSentRef.current = { content: userContent, kbIds, editMessageId, completed: false };
    citationsRef.current = [];
    setIsStreaming(true);

    const url = editMessageId
      ? editMessageStreamUrl(sessionId, editMessageId)
      : `${API_BASE}/chat/sessions/${sessionId}/messages/stream`;

    connect(
      url,
      {
        onToken: (token) => {
          appendToLastMessage(token);
        },
        onRag: (data) => {
          citationsRef.current = data?.citations ?? [];
        },
        onRefusal: (data) => {
          // 拒答只有 refusal 和 done 两帧，不会再收到 token。
          appendToLastMessage(data?.message || "资料不足，无法基于所选知识库回答。");
        },
        onError: (msg) => {
          // 错误不能只弹个 toast 就消失：写进当前气泡，用户回头还能看到"这轮失败了"
          const failureText = `\n\n（回答失败：${msg}）`;
          appendToLastMessage(failureText);
          message.error(msg);
          setIsStreaming(false);
          // 本轮可能已回滚，覆盖消息会丢失部分回答，甚至把错误提示挂到上一轮。
          void refreshSessions();
        },
        onAborted: () => {
          // 用户主动停止：保留已收到的内容，明确标注，不当成失败
          const stoppedText = "\n\n（已停止生成）";
          appendToLastMessage(stoppedText);
          setIsStreaming(false);
          void refreshSessions();
        },
        onDone: () => {
          if (lastSentRef.current) lastSentRef.current.completed = true;
          // 把本轮引用挂到最后一条回答上，渲染成引用卡片
          if (citationsRef.current.length > 0) {
            patchLastMessage({ citations: [...citationsRef.current] });
          }
          setIsStreaming(false);
          void refreshConversation(sessionId);
        },
      },
      {
        // 消息内容走 body，不放进 URL
        method: "POST",
        body: {
          content: userContent,
          knowledge_base_ids: kbIds,
          // P2-4：这一轮用哪个模型（后端会按白名单校验）
          model_name: modelName,
        },
      }
    );
  };

  const sendMessage = (sessionId: number, userContent: string, kbIds: number[]) => {
    const createdAt = new Date().toISOString();
    addMessage({
      id: --pendingId.current,
      session_id: sessionId,
      role: "user",
      content: userContent,
      created_at: createdAt,
    });
    addMessage({
      id: --pendingId.current,
      session_id: sessionId,
      role: "assistant",
      content: "",
      created_at: createdAt,
    });
    streamMessage(sessionId, userContent, kbIds);
  };

  const handleSend = () => {
    if (!input.trim() || isStreaming || isPreparingSession || sessionsLoading || loading) return;
    const userContent = input.trim();
    const start = async () => {
      let sessionId = currentSessionId;
      if (!sessionId) {
        setIsPreparingSession(true);
        try {
          const created = (await createSession(getChatSessionTitle(userContent))).data.data;
          if (!mounted.current) return;
          sessionId = created.id;
          setCurrentSession(sessionId);
          setSessionUrl(sessionId);
          const currentSessions = useChatStore.getState().sessions;
          setSessions([
            created,
            ...currentSessions.filter((session) => session.id !== created.id),
          ]);
        } catch {
          message.error("创建会话失败，请重试");
          return;
        } finally {
          setIsPreparingSession(false);
        }
      } else {
        const currentSession = useChatStore.getState().sessions.find(
          (session) => session.id === sessionId,
        );
        if (currentSession?.title === "新对话" && currentSession.message_count === 0) {
          setIsPreparingSession(true);
          try {
            const updated = (
              await updateSession(sessionId, getChatSessionTitle(userContent))
            ).data.data;
            if (!mounted.current) return;
            setSessions(
              useChatStore.getState().sessions.map((session) =>
                session.id === sessionId
                  ? { ...session, ...updated, message_count: session.message_count }
                  : session,
              ),
            );
          } catch {
            message.error("自动命名失败，可以稍后手动修改标题");
          } finally {
            setIsPreparingSession(false);
          }
        }
      }
      if (!mounted.current || !sessionId) return;

      setInput("");
      sendMessage(sessionId, userContent, selectedKbIds);
    };
    void start();
  };

  /** 重试只替换本地未完成的回答。已保存的普通问答保留在历史中。 */
  const handleRetry = () => {
    const last = lastSentRef.current;
    if (!last || isStreaming || !currentSessionId) return;
    const currentMessages = useChatStore.getState().messages;
    const question = currentMessages.at(-2);
    const answer = currentMessages.at(-1);
    if (question?.role !== "user" || question.content !== last.content || answer?.role !== "assistant") return;
    if (!last.completed || last.editMessageId) {
      setMessages([
        ...currentMessages.slice(0, -1),
        {
          id: --pendingId.current,
          session_id: currentSessionId,
          role: "assistant",
          content: "",
          created_at: new Date().toISOString(),
        },
      ]);
      streamMessage(currentSessionId, last.content, last.kbIds, last.editMessageId);
      return;
    }
    sendMessage(currentSessionId, last.content, last.kbIds);
  };

  const handleStartEditMessage = (chatMessage: ChatMessage) => {
    if (isStreaming) return;
    setEditingMessageId(chatMessage.id);
    setMessageDraft(chatMessage.content);
  };

  const handleConfirmEditMessage = () => {
    if (!editingMessageId || !currentSessionId || isStreaming) return;
    const content = messageDraft.trim();
    if (!content) {
      message.warning("消息内容不能为空");
      return;
    }
    const targetMessageId = editingMessageId;
    modal.confirm({
      title: "编辑并重新生成回答？",
      content: "该消息之后的所有问题和回答也会一并删除，然后从这条消息重新生成。",
      okText: "编辑并重答",
      okType: "primary",
      cancelText: "取消",
      onOk: () => {
        const currentMessages = useChatStore.getState().messages;
        const targetIndex = currentMessages.findIndex(
          (item) => item.id === targetMessageId && item.role === "user",
        );
        if (targetIndex < 0) {
          message.error("找不到要编辑的消息，请刷新会话后重试");
          return;
        }
        const updatedMessage = { ...currentMessages[targetIndex], content };
        setMessages([
          ...currentMessages.slice(0, targetIndex),
          updatedMessage,
          {
            id: --pendingId.current,
            session_id: currentSessionId,
            role: "assistant",
            content: "",
            created_at: new Date().toISOString(),
          },
        ]);
        setEditingMessageId(null);
        setMessageDraft("");
        streamMessage(currentSessionId, content, selectedKbIds, targetMessageId);
      },
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };

  const busy = isStreaming || isPreparingSession || loading || sessionsLoading;
  const active = sessions.find((item) => item.id === currentSessionId);
  const title = active?.title || (currentSessionId ? `会话 #${currentSessionId}` : "智能对话");

  const sessionMenu = (session: ChatSession) => (
    <Dropdown
      disabled={busy}
      trigger={["click"]}
      menu={{
        items: [
          { key: "rename", label: "重命名会话", icon: <EditOutlined />, onClick: () => handleStartRename(session) },
          { key: "delete", label: "删除会话", icon: <DeleteOutlined />, danger: true, onClick: () => handleDeleteSession(session) },
        ],
      }}
    >
      <Button
        type="text"
        className="chat-options"
        aria-label={`会话选项 ${session.title}`}
        icon={<EllipsisOutlined />}
        disabled={busy}
      />
    </Dropdown>
  );

  return (
    <div className="chat-page">
      <SidebarSlot>
        <div className="chat-history-heading">
          历史会话
          <Button
            type="text"
            icon={<PlusOutlined />}
            aria-label="新建会话"
            disabled={busy}
            onClick={handleNewSession}
          />
        </div>
        <div className="chat-history">
          {sessionsLoading ? <Spin size="small" /> : sessions.length === 0 ? (
            <p>暂无会话</p>
          ) : sessions.map((session) => (
            <div key={session.id} className={`chat-history-row${currentSessionId === session.id ? " active" : ""}`}>
              <button
                type="button"
                className="chat-history-link"
                aria-current={currentSessionId === session.id ? "page" : undefined}
                title={`${session.title} · ${session.message_count} 条消息`}
                disabled={busy}
                onClick={() => { closeSidebar(); setSessionUrl(session.id); }}
              >
                <MessageOutlined />
                <span className="ellipsis">{session.title || "新对话"}</span>
              </button>
              {sessionMenu(session)}
            </div>
          ))}
        </div>
      </SidebarSlot>

      <header className="chat-topbar">
        <h1 className="ellipsis" title={title}>{title}</h1>
        {active && sessionMenu(active)}
        <Button icon={<PlusOutlined />} aria-label="新建对话" disabled={busy} onClick={handleNewSession}>
          新建对话
        </Button>
      </header>

      <div className="chat-scroll">
        <div className="chat-thread">
          {loading ? (
            <div className="chat-welcome"><Spin /></div>
          ) : messages.length === 0 ? (
            <div className="chat-welcome">
              <img src="/brand.svg" alt="" />
              <h2>从一个问题开始</h2>
              <p>直接提问，或选择知识库，从你的资料中查找答案。</p>
            </div>
          ) : messages.map((msg) => msg.role === "user" ? (
            <div className="chat-question" key={msg.id}>
              {editingMessageId === msg.id ? (
                <div className="chat-edit">
                  <TextArea
                    value={messageDraft}
                    onChange={(event) => setMessageDraft(event.target.value)}
                    autoSize={{ minRows: 2, maxRows: 8 }}
                    aria-label="编辑消息内容"
                  />
                  <Space>
                    <Button size="small" onClick={() => setEditingMessageId(null)}>取消编辑</Button>
                    <Button size="small" type="primary" onClick={handleConfirmEditMessage} disabled={busy || !messageDraft.trim()}>
                      编辑并重答
                    </Button>
                  </Space>
                </div>
              ) : (
                <>
                  {!busy && msg.id > 0 && (
                    <div className="chat-message-tools">
                      <Tooltip title="编辑并重新生成回答">
                        <Button type="text" icon={<EditOutlined />} aria-label="编辑此消息" onClick={() => handleStartEditMessage(msg)} />
                      </Tooltip>
                      <Tooltip title="删除此消息及之后的对话">
                        <Button type="text" danger icon={<DeleteOutlined />} aria-label="删除此消息及之后的对话" onClick={() => handleDeleteMessage(msg.id)} />
                      </Tooltip>
                    </div>
                  )}
                  <div className="chat-bubble">{msg.content}</div>
                </>
              )}
            </div>
          ) : (
            <div className="chat-answer" key={msg.id}>
              <AnswerHeader item={msg} />
              {msg.content ? <MarkdownMessage content={msg.content} sources={msg} /> : isStreaming && <Spin size="small" />}
              {!busy && (
                <div className="chat-message-tools">
                  {msg.content && (
                    <Tooltip title="复制回答">
                      <Button type="text" icon={<CopyOutlined />} aria-label="复制回答" onClick={() => copyAnswer(msg.content, message)} />
                    </Tooltip>
                  )}
                  {lastSentRef.current && msg === messages.at(-1) && (
                    <Tooltip title="重新发送上一轮问题">
                      <Button type="text" icon={<ReloadOutlined />} aria-label="重试" onClick={handleRetry} />
                    </Tooltip>
                  )}
                  {msg === messages.at(-1) && (msg.extra_meta?.agent_status || msg.extra_meta?.run_id) && (
                    <Link className="continue-agent" to={"/agent?session_id=" + msg.session_id}>在 Agent 中继续</Link>
                  )}
                </div>
              )}
            </div>
          ))}
          <div ref={messagesEndRef} />
        </div>
      </div>

      <div className="chat-dock">
        <div className="chat-composer">
          <TextArea
            variant="borderless"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            aria-label="输入消息"
            placeholder={messages.length ? "继续追问…" : "输入消息，Enter 发送，Shift+Enter 换行"}
            autoSize={{ minRows: 2, maxRows: 6 }}
            disabled={isStreaming || isPreparingSession}
          />
          <div className="chat-actions">
            <Select
              className="chat-kb-select"
              aria-label="选择知识库"
              mode="multiple"
              prefix={<BookOutlined />}
              variant="filled"
              placeholder="选择知识库（可选）"
              options={kbOptions}
              value={selectedKbIds}
              onChange={setSelectedKbIds}
              maxTagCount="responsive"
              popupMatchSelectWidth={260}
              allowClear
            />
            <Select
              className="chat-model-select"
              aria-label="选择模型"
              prefix={<ApiOutlined />}
              variant="filled"
              value={modelName}
              onChange={setModelName}
              options={models.map((m) => ({ label: m, value: m }))}
              placeholder="默认模型"
              popupMatchSelectWidth={230}
              disabled={isStreaming}
            />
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
                loading={isPreparingSession}
                disabled={busy || !input.trim()}
              />
            )}
          </div>
        </div>
      </div>
      <Modal
        title="重命名会话"
        open={editingSession !== null}
        okText="保存"
        cancelText="取消"
        confirmLoading={isRenamingSession}
        onOk={() => void handleRenameSession()}
        onCancel={() => setEditingSession(null)}
      >
        <Input
          value={sessionTitleDraft}
          maxLength={100}
          onChange={(event) => setSessionTitleDraft(event.target.value)}
          onPressEnter={() => void handleRenameSession()}
          aria-label="会话名称"
          autoFocus
        />
      </Modal>
    </div>
  );
}
