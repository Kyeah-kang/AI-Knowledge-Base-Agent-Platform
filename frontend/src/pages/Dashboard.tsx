import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Skeleton } from "antd";
import {
  ArrowRightOutlined, BookOutlined, CommentOutlined, FileTextOutlined, MessageOutlined,
  PlusOutlined, ReloadOutlined, RightOutlined, RobotOutlined,
} from "@ant-design/icons";
import { getSessions } from "../api/chat";
import { getOverview } from "../api/stats";
import { useAuthStore } from "../store/authStore";
import { useResource } from "../hooks/useResource";
import { greeting, sessionTime } from "../lib/dashboardTime";
import "./Dashboard.css";

const metrics = [
  { label: "知识库", key: "kb_count", icon: BookOutlined, to: "/knowledge-bases", tone: "blue" },
  { label: "文档", key: "doc_count", icon: FileTextOutlined, to: "/knowledge-bases", tone: "jade" },
  { label: "对话", key: "session_count", icon: CommentOutlined, to: "/chat", tone: "violet" },
  { label: "消息", key: "message_count", icon: MessageOutlined, to: "/agent", tone: "orange" },
] as const;

const loadOverview = async () => (await getOverview()).data.data;
const loadRecent = async () => (await getSessions(1, 5)).data.data.items;

function GreetingIcon({ now }: { now: Date }) {
  if (now.getHours() < 5 || now.getHours() >= 18) {
    return (
      <svg viewBox="0 0 40 40" aria-hidden="true">
        <path d="M19 4a16 16 0 1 0 17 20A15 15 0 0 1 19 4" fill="#ffb52e" />
        <path d="M30 2q1 7 8 8-7 1-8 8-1-7-8-8 7-1 8-8" fill="#7496ff" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 40 40" aria-hidden="true">
      <circle cx="20" cy="20" r="10.6" fill="#ffb52e" />
      {Array.from({ length: 10 }, (_, i) => (
        <path key={i} d="M20 2V5.6" transform={"rotate(" + i * 36 + " 20 20)"}
          stroke="#ffa112" strokeWidth="2.9" strokeLinecap="round" />
      ))}
    </svg>
  );
}

function Retry({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <div className="dashboard-feedback" role="alert">
      {label}加载失败
      <Button icon={<ReloadOutlined />} onClick={onClick}>重试</Button>
    </div>
  );
}

export default function Dashboard() {
  const name = useAuthStore((s) => s.user?.nickname || s.user?.username || "用户");
  const stats = useResource(loadOverview);
  const recent = useResource(loadRecent);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <div className="dashboard">
      <div className="workspace-page dashboard-inner">
        <header className="dashboard-welcome">
          <h1><span className="ellipsis" title={name}>{greeting(now)}，{name}</span><GreetingIcon now={now} /></h1>
          <p>从知识库查找答案，或让 Agent 帮你完成任务。</p>
          <div className="dashboard-actions">
            <Link to="/chat"><PlusOutlined />新建对话</Link>
            <Link to="/agent"><RobotOutlined />Agent 对话</Link>
          </div>
        </header>
        <section aria-label="知识与会话统计" className="panel dashboard-stats">
          {stats.failed ? <Retry label="统计" onClick={stats.reload} /> :
            metrics.map(({ label, key, icon: Icon, to, tone }) => (
              <Link key={key} className="dashboard-metric" to={to}>
                <span className={"dashboard-icon " + tone}><Icon /></span>
                <div>
                  <span>{label}</span>
                  {stats.data ? <strong>{stats.data[key].toLocaleString("zh-CN")}</strong>
                    : <Skeleton.Input active size="small" />}
                  {key === "doc_count" && !!stats.data?.failed_doc_count && (
                    <small>{stats.data.failed_doc_count} 条处理失败</small>
                  )}
                </div>
              </Link>
            ))}
        </section>
        <section className="panel dashboard-recent">
          <header>
            <h2>最近对话</h2>
            <Link to="/chat" state={{ showHistory: true }}>全部对话 <ArrowRightOutlined /></Link>
          </header>
          {recent.failed ? <Retry label="最近对话" onClick={recent.reload} /> : !recent.data ? (
            <Skeleton active title={false} paragraph={{ rows: 5 }} />
          ) : recent.data.length === 0 ? (
            <div className="dashboard-feedback">暂无对话<Link to="/chat">开始第一次对话 <ArrowRightOutlined /></Link></div>
          ) : recent.data.map((item, index) => (
            <Link key={item.id} className="recent-session" to={"/chat?session_id=" + item.id}>
              <span className="recent-name">
                <span className={"dashboard-icon " + ["blue", "violet", "orange", "jade", "rose"][index]}><MessageOutlined /></span>
                <span className="ellipsis" title={item.title}>{item.title || "新对话"}</span>
              </span>
              <span className="recent-count">{item.message_count} 条消息</span>
              <time dateTime={item.updated_at}>{sessionTime(item.updated_at, now)}</time>
              <RightOutlined />
            </Link>
          ))}
        </section>
      </div>
    </div>
  );
}
