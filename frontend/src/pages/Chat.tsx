// 智能对话页面 — SSE 流式输出 + 知识库选择

import { useCallback, useEffect, useState, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Input, Button, Card, List, Select, Space, Typography, message, Spin, Tooltip, Modal,
} from "antd";
import {
  SendOutlined, PlusOutlined, DeleteOutlined, EditOutlined, StopOutlined, ReloadOutlined,
} from "@ant-design/icons";
import MarkdownMessage from "../components/MarkdownMessage";
import CitationList from "../components/CitationList";
import type { ChatMessage, Citation } from "../api/chat";
import {
  getSessions, createSession, getSessionDetail, updateSession, deleteSession, deleteMessage,
  editMessageStreamUrl, getModels,
} from "../api/chat";
import { getKnowledgeBases } from "../api/knowledgeBase";
import { API_BASE } from "../api/client";
import type { ChatSession } from "../api/chat";
import { useChatStore } from "../store/chatStore";
import { useSSE } from "../hooks/useSSE";
import { getChatSessionTitle } from "../lib/chatSessionTitle";
import "./Chat.css";

const { TextArea } = Input;
const { Text } = Typography;

export default function Chat() {
  const [searchParams] = useSearchParams();

  const {
    sessions, currentSessionId, messages, isStreaming,
    setSessions, setCurrentSession, setMessages, addMessage,
    setIsStreaming, appendToLastMessage, patchLastMessage, removeLastMessage, reset,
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
  const [sessionsLoading, setSessionsLoading] = useState(false);
  // P2-4：模型选择（不选就用后端默认；选项来自 /chat/models 白名单）
  const [models, setModels] = useState<string[]>([]);
  const [modelName, setModelName] = useState<string | undefined>(undefined);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const { connect, stop } = useSSE();
  // 本轮 RAG 引用：放 ref 里，因为 onDone 是连接建立那一刻的闭包（读 state 会拿到旧值）
  const citationsRef = useRef<Citation[]>([]);
  // 上一轮发的内容，用于"重试"
  const lastSentRef = useRef<{
    content: string;
    kbIds: number[];
    editMessageId?: number;
  } | null>(null);

  const loadSession = useCallback(async (sessionId: number) => {
    setLoading(true);
    try {
      const res = await getSessionDetail(sessionId);
      setCurrentSession(sessionId);
      setMessages(res.data.data.messages);
    } catch {
      message.error("加载会话失败");
    } finally {
      setLoading(false);
    }
  }, [setCurrentSession, setMessages]);

  // 加载会话列表 + 知识库列表
  useEffect(() => {
    const init = async () => {
      setSessionsLoading(true);
      try {
        const [sessionRes, kbRes, modelRes] = await Promise.all([
          getSessions(1, 50),
          getKnowledgeBases(1, 50),
          getModels(),
        ]);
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
        message.error("加载数据失败");
      } finally {
        setSessionsLoading(false);
      }
    };
    init();
    reset();
  }, [reset, setSessions]);

  // URL 参数指定 session_id 时自动加载
  useEffect(() => {
    const sid = searchParams.get("session_id");
    if (sid) {
      loadSession(Number(sid));
    }
  }, [loadSession, searchParams]);

  // 自动滚动到底部
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleNewSession = async () => {
    try {
      const res = await createSession("新对话");
      setSessions([res.data.data, ...sessions]);
      setCurrentSession(res.data.data.id);
      setMessages([]);
    } catch {
      message.error("创建会话失败");
    }
  };

  const handleDeleteSession = async (sessionId: number, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await deleteSession(sessionId);
      setSessions(sessions.filter((s) => s.id !== sessionId));
      if (currentSessionId === sessionId) {
        setCurrentSession(0);
        setMessages([]);
      }
    } catch {
      message.error("删除失败");
    }
  };

  const handleStartRename = (session: ChatSession, e: React.MouseEvent) => {
    e.stopPropagation();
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
    Modal.confirm({
      title: "删除这条消息及之后的对话？",
      content: "该消息之后的所有问题和回答也会一并删除，此操作无法撤销。",
      okText: "删除消息",
      okType: "danger",
      cancelText: "取消",
      onOk: async () => {
        try {
          await deleteMessage(sessionId, messageId);
          setMessages(useChatStore.getState().messages.filter((item) => item.id < messageId));
          refreshSessions();
          message.success("消息及后续对话已删除");
        } catch {
          message.error("删除消息失败");
        }
      },
    });
  };

  /** 真正发送一轮（重试也走这里） */
  const refreshSessions = () =>
    getSessions(1, 50)
      .then((res) => setSessions(res.data.data.items))
      .catch(() => undefined);

  const refreshConversation = async (sessionId: number, transientAssistantText?: string) => {
    try {
      const res = await getSessionDetail(sessionId);
      if (useChatStore.getState().currentSessionId === sessionId) {
        const refreshedMessages = [...res.data.data.messages];
        if (transientAssistantText) {
          const lastMessage = refreshedMessages[refreshedMessages.length - 1];
          if (lastMessage?.role === "assistant") {
            lastMessage.content += transientAssistantText;
          } else {
            refreshedMessages.push({
              id: Date.now(),
              session_id: sessionId,
              role: "assistant",
              content: transientAssistantText.trim(),
              created_at: new Date().toISOString(),
            });
          }
        }
        setMessages(refreshedMessages);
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
    lastSentRef.current = { content: userContent, kbIds, editMessageId };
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
        onError: (msg) => {
          // 错误不能只弹个 toast 就消失：写进当前气泡，用户回头还能看到"这轮失败了"
          const failureText = `\n\n（回答失败：${msg}）`;
          appendToLastMessage(failureText);
          message.error(msg);
          setIsStreaming(false);
          void refreshConversation(sessionId, failureText);
        },
        onAborted: () => {
          // 用户主动停止：保留已收到的内容，明确标注，不当成失败
          const stoppedText = "\n\n（已停止生成）";
          appendToLastMessage(stoppedText);
          setIsStreaming(false);
          void refreshConversation(sessionId, stoppedText);
        },
        onDone: () => {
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
      id: Date.now(),
      session_id: sessionId,
      role: "user",
      content: userContent,
      created_at: createdAt,
    });
    addMessage({
      id: Date.now() + 1,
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
          sessionId = created.id;
          setCurrentSession(sessionId);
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
          try {
            const updated = (
              await updateSession(sessionId, getChatSessionTitle(userContent))
            ).data.data;
            setSessions(
              useChatStore.getState().sessions.map((session) =>
                session.id === sessionId
                  ? { ...session, ...updated, message_count: session.message_count }
                  : session,
              ),
            );
          } catch {
            message.error("自动命名失败，可以稍后手动修改标题");
          }
        }
      }
      if (!sessionId) return;

      setInput("");
      sendMessage(sessionId, userContent, selectedKbIds);
    };
    void start();
  };

  /** 重试上一轮：先去掉失败/停止的那条回答，再原样重发 */
  const handleRetry = () => {
    const last = lastSentRef.current;
    if (!last || isStreaming) return;
    if (last.editMessageId && currentSessionId) {
      const currentMessages = useChatStore.getState().messages;
      const targetIndex = currentMessages.findIndex(
        (item) => item.id === last.editMessageId,
      );
      if (targetIndex < 0) return;
      setMessages([
        ...currentMessages.slice(0, targetIndex + 1),
        {
          id: Date.now(),
          session_id: currentSessionId,
          role: "assistant",
          content: "",
          created_at: new Date().toISOString(),
        },
      ]);
      streamMessage(currentSessionId, last.content, last.kbIds, last.editMessageId);
      return;
    }
    removeLastMessage(); // 失败的回答
    removeLastMessage(); // 对应的提问（sendMessage 会重新加回来）
    if (currentSessionId) sendMessage(currentSessionId, last.content, last.kbIds);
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
    Modal.confirm({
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
            id: Date.now(),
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
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="chat-page">
      {/* 左侧会话列表 */}
      <Card
        className="chat-session-card"
        style={{
          minHeight: 0,
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          borderRadius: 12,
          boxShadow: "0 2px 10px rgba(15, 38, 73, 0.04)",
        }}
        styles={{
          body: {
            flex: 1,
            minHeight: 0,
            minWidth: 0,
            padding: 12,
            overflowY: "auto",
            overflowX: "hidden",
          },
        }}
      >
        <Button
          type="primary"
          block
          icon={<PlusOutlined />}
          onClick={handleNewSession}
          style={{ marginBottom: 12 }}
        >
          新对话
        </Button>
        <Text
          type="secondary"
          style={{ display: "block", margin: "2px 4px 8px", fontSize: 12 }}
        >
          历史会话
        </Text>
        <List
          size="small"
          loading={sessionsLoading}
          dataSource={sessions}
          renderItem={(session: ChatSession) => (
            <List.Item
              onClick={() => loadSession(session.id)}
              style={{
                cursor: "pointer",
                padding: "8px 4px",
                borderRadius: 6,
                background: currentSessionId === session.id ? "#e6f4ff" : "transparent",
                marginBottom: 4,
                minWidth: 0,
              }}
              actions={[
                <Button
                  key="rename"
                  type="text"
                  size="small"
                  aria-label={`重命名 ${session.title}`}
                  icon={<EditOutlined />}
                  onClick={(e) => handleStartRename(session, e)}
                  style={{ color: "#8c8c8c", height: 24, width: 24, padding: 0 }}
                />,
                <Button
                  key="delete"
                  type="text"
                  size="small"
                  aria-label={`删除会话 ${session.title}`}
                  icon={<DeleteOutlined />}
                  onClick={(e) => handleDeleteSession(session.id, e)}
                  style={{ color: "#8c8c8c", height: 24, width: 24, padding: 0 }}
                />,
              ]}
            >
              <List.Item.Meta
                style={{ flex: "1 1 0", minWidth: 0 }}
                title={
                  <Text ellipsis style={{ display: "block", maxWidth: "100%", minWidth: 0 }}>
                    {session.title}
                  </Text>
                }
                description={
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {session.message_count} 条消息
                  </Text>
                }
              />
            </List.Item>
          )}
          locale={{ emptyText: "暂无会话" }}
        />
      </Card>

      {/* 右侧对话区 */}
      <Card
        className="chat-main-card"
        style={{
          minWidth: 0,
          minHeight: 0,
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          borderRadius: 12,
          boxShadow: "0 2px 10px rgba(15, 38, 73, 0.04)",
        }}
        styles={{
          body: {
            flex: 1,
            minHeight: 0,
            display: "flex",
            flexDirection: "column",
            padding: 16,
          },
        }}
      >
        {/* 知识库选择 */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "auto minmax(0, 1fr)",
            alignItems: "center",
            gap: 8,
            marginBottom: 12,
          }}
        >
          <Text type="secondary" style={{ fontSize: 13, whiteSpace: "nowrap" }}>
            知识库
          </Text>
          <Select
            mode="multiple"
            placeholder="选择知识库（可选）"
            options={kbOptions}
            value={selectedKbIds}
            onChange={setSelectedKbIds}
            style={{ width: "100%", minWidth: 0 }}
            size="small"
            allowClear
          />
        </div>

        {/* 消息列表 */}
        <div
          style={{
            flex: 1,
            minHeight: 0,
            overflow: "auto",
            marginBottom: 12,
            padding: "0 4px",
          }}
        >
          {loading ? (
            <div style={{ textAlign: "center", padding: 40 }}>
              <Spin />
            </div>
          ) : messages.length === 0 ? (
            <div style={{ textAlign: "center", padding: 60, color: "#999" }}>
              <Text type="secondary">输入消息即可开始新对话，也可以从左侧继续历史会话</Text>
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                style={{
                  display: "flex",
                  justifyContent: msg.role === "user" ? "flex-end" : "flex-start",
                  marginBottom: 16,
                }}
              >
                <div
                  style={{
                    maxWidth: msg.role === "user" ? "70%" : "80%",
                    padding: "10px 14px",
                    borderRadius: 12,
                    background: msg.role === "user" ? "#1677ff" : "#f0f0f0",
                    color: msg.role === "user" ? "#fff" : "#333",
                    whiteSpace: msg.role === "user" ? "pre-wrap" : "normal",
                    wordBreak: "break-word",
                    fontSize: 14,
                    lineHeight: 1.6,
                    boxShadow:
                      msg.role === "user"
                        ? "0 2px 8px rgba(22, 119, 255, 0.16)"
                        : "0 1px 3px rgba(15, 38, 73, 0.06)",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      fontWeight: 500,
                      marginBottom: 4,
                      fontSize: 12,
                      opacity: 0.7,
                    }}
                  >
                    <span>{msg.role === "user" ? "你" : "AI"}</span>
                    {msg.role === "user" && !isStreaming && editingMessageId !== msg.id && (
                      <Space size={2}>
                        <Tooltip title="编辑并重新生成回答">
                          <Button
                            type="text"
                            size="small"
                            icon={<EditOutlined />}
                            aria-label="编辑此消息"
                            onClick={() => handleStartEditMessage(msg)}
                            style={{ color: "inherit", height: 22, width: 24, padding: 0 }}
                          />
                        </Tooltip>
                        <Tooltip title="删除此消息及之后的对话">
                          <Button
                            type="text"
                            size="small"
                            icon={<DeleteOutlined />}
                            aria-label="删除此消息及之后的对话"
                            onClick={() => handleDeleteMessage(msg.id)}
                            style={{ color: "inherit", height: 22, width: 24, padding: 0 }}
                          />
                        </Tooltip>
                      </Space>
                    )}
                  </div>
                  {msg.role === "user" && editingMessageId === msg.id ? (
                    <>
                      <TextArea
                        value={messageDraft}
                        onChange={(event) => setMessageDraft(event.target.value)}
                        autoSize={{ minRows: 2, maxRows: 8 }}
                        aria-label="编辑消息内容"
                      />
                      <Space style={{ marginTop: 8 }}>
                        <Button size="small" onClick={() => setEditingMessageId(null)}>
                          取消编辑
                        </Button>
                        <Button
                          size="small"
                          type="primary"
                          onClick={handleConfirmEditMessage}
                          disabled={!messageDraft.trim()}
                        >
                          编辑并重答
                        </Button>
                      </Space>
                    </>
                  ) : msg.role === "user" ? (
                    msg.content
                  ) : msg.content ? (
                    // P2-10：回答按 Markdown 渲染（列表/表格/代码块）
                    <MarkdownMessage content={msg.content} />
                  ) : isStreaming ? (
                    <Spin size="small" />
                  ) : null}
                  {/* P2-10：引用卡片（来自 SSE 的 event: rag） */}
                  {msg.role === "assistant" && (
                    <CitationList citations={msg.citations ?? []} />
                  )}
                </div>
              </div>
            ))
          )}
          <div ref={messagesEndRef} />
        </div>

        {/* 输入区 */}
        <div style={{ borderTop: "1px solid #f0f0f0", paddingTop: 12 }}>
          <div
            style={{
              marginBottom: 8,
              display: "grid",
              gridTemplateColumns: "auto minmax(0, 1fr)",
              alignItems: "center",
              gap: 8,
            }}
          >
            <Text type="secondary" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
              模型
            </Text>
            <Select
              size="small"
              style={{ width: "100%", minWidth: 0, maxWidth: 220 }}
              value={modelName}
              onChange={setModelName}
              options={models.map((m) => ({ label: m, value: m }))}
              placeholder="默认模型"
              disabled={isStreaming}
            />
          </div>
          <TextArea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="输入消息，Enter 发送，Shift+Enter 换行"
            rows={3}
            disabled={isStreaming || isPreparingSession}
          />
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 8,
              marginTop: 8,
            }}
          >
            <Text type="secondary" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
              {currentSessionId ? `会话 #${currentSessionId}` : "发送后自动创建会话"}
            </Text>
            <Space style={{ marginLeft: "auto", flexWrap: "wrap", justifyContent: "flex-end" }}>
              {lastSentRef.current && !isStreaming && (
                <Tooltip title="重新发送上一轮问题">
                  <Button icon={<ReloadOutlined />} onClick={handleRetry}>
                    重试
                  </Button>
                </Tooltip>
              )}
              {isStreaming ? (
                // P2-10：生成中可停止，已收到的内容会保留
                <Button danger icon={<StopOutlined />} onClick={stop}>
                  停止生成
                </Button>
              ) : (
                <Button
                  type="primary"
                  icon={<SendOutlined />}
                  onClick={handleSend}
                  loading={isPreparingSession}
                  disabled={sessionsLoading || loading || !input.trim()}
                >
                  发送
                </Button>
              )}
            </Space>
          </div>
        </div>
      </Card>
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
