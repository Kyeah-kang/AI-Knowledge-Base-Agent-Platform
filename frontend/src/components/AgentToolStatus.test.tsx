import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { expect, it } from "vitest";
import AgentToolStatus, { AgentToolCalls } from "./AgentToolStatus";
import type { ToolStatus } from "../lib/agentStreamState";

it.each<[ToolStatus, string]>([
  ["done", "完成"], ["error", "失败"], ["waiting_approval", "待审批"], ["running", "执行中"],
])("renders the actual %s status in both live and saved tool lists", (status, text) => {
  const html = renderToString(createElement(AgentToolStatus, { status }));
  expect(html).toContain(text);
  if (status !== "done") expect(html).not.toContain(">完成<");
});

it("keeps tool status visible and limits each expandable result to an escaped preview", () => {
  const html = renderToString(<AgentToolCalls calls={[
    { name: "calculator", arguments: "hidden input", status: "done", result: "<b>5</b>" },
    { name: "calculator", arguments: "", status: "error", result: "x".repeat(200) + "hidden tail" },
    { name: "knowledge_retrieval", arguments: "", status: "waiting_approval" },
    { name: "custom tool", arguments: "", status: "running" },
  ]} />);
  expect(html.match(/<details>/g)).toHaveLength(2);
  expect(html).toContain("&lt;b&gt;5&lt;/b&gt;");
  expect(html).not.toContain("hidden input");
  expect(html).not.toContain("hidden tail");
  for (const text of ["计算器", "知识库检索", "custom tool", "已完成", "失败", "待审批", "执行中"]) {
    expect(html).toContain(text);
  }
});

it("omits the tool section for a reply without calls", () => {
  expect(renderToString(<AgentToolCalls calls={[]} />)).toBe("");
});
