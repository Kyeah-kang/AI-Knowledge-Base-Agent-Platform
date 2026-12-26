import {
  BookOutlined, CalculatorOutlined, CheckCircleOutlined, ClockCircleOutlined,
  CloseCircleOutlined, GlobalOutlined, LoadingOutlined, RightOutlined, RobotOutlined,
} from "@ant-design/icons";
import type { ToolCallItem, ToolStatus } from "../lib/agentStreamState";

const presentations = {
  running: { Icon: LoadingOutlined, text: "执行中" },
  done: { Icon: CheckCircleOutlined, text: "已完成" },
  error: { Icon: CloseCircleOutlined, text: "失败" },
  waiting_approval: { Icon: ClockCircleOutlined, text: "待审批" },
};

export default function AgentToolStatus({ status }: { status: ToolStatus }) {
  const { Icon, text } = presentations[status];
  return <span className={"agent-status " + status}><Icon />{text}</span>;
}

const toolLabels = new Map([
  ["web_search", { Icon: GlobalOutlined, text: "联网搜索" }],
  ["calculator", { Icon: CalculatorOutlined, text: "计算器" }],
  ["knowledge_retrieval", { Icon: BookOutlined, text: "知识库检索" }],
]);

export function AgentToolLabel({ name, label }: { name: string; label?: string }) {
  const { Icon, text } = toolLabels.get(name) ?? { Icon: RobotOutlined, text: name };
  return <span className="agent-tool-name"><Icon />{label || text}</span>;
}

/** 实时和历史结果共用展示逻辑。工具参数不展示，结果只作为纯文本摘要。 */
export function AgentToolCalls({ calls }: { calls: ToolCallItem[] }) {
  if (!calls.length) return null;
  return (
    <section className="agent-calls" aria-label="工具调用">
      <div className="agent-call-heading">工具调用<span>{calls.length} 次</span></div>
      {calls.map((call, index) => {
        const key = call.tool_call_id || index;
        const row = (
          <>
            <AgentToolLabel name={call.name} />
            <AgentToolStatus status={call.status} />
          </>
        );
        if (!call.result || typeof call.result !== "string") {
          return <div className="agent-call-line" key={key}>{row}</div>;
        }
        return (
          <details key={key}>
            <summary className="agent-call-line">{row}<RightOutlined /></summary>
            <div className="agent-tool-result">
              {call.result.length > 200 ? call.result.slice(0, 200) + "…" : call.result}
            </div>
          </details>
        );
      })}
    </section>
  );
}
