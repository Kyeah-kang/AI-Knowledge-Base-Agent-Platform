import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { expect, it } from "vitest";
import AgentToolStatus from "./AgentToolStatus";
import type { ToolStatus } from "../lib/agentStreamState";

it.each<[ToolStatus, string]>([
  ["done", "完成"], ["error", "失败"], ["waiting_approval", "待审批"], ["running", "执行中"],
])("renders the actual %s status in both live and saved tool lists", (status, text) => {
  const html = renderToString(createElement(AgentToolStatus, { status }));
  expect(html).toContain(text);
  if (status !== "done") expect(html).not.toContain(">完成<");
});
