import { describe, expect, it } from "vitest";
import { applyToolResult, finishAgentTurn, restoreToolCalls, type ToolCallItem } from "./agentStreamState";

const items = (): ToolCallItem[] => [
  { tool_call_id: "one", name: "calculator", arguments: "{}", status: "running" },
  { tool_call_id: "two", name: "calculator", arguments: "{}", status: "running" },
];

describe("Agent tool event state", () => {
  it("matches IDs so same-named calls may finish out of order", () => {
    const result = applyToolResult(items(), { name: "calculator", tool_call_id: "two", status: "failed", error_type: "invalid_arguments", result: "truncated JSON" });
    expect(result.map((item) => item.status)).toEqual(["running", "error"]);
    expect(result[1].result).toBe("truncated JSON");
    expect(applyToolResult(result, { name: "calculator", tool_call_id: "unknown", status: "completed" })).toEqual(result);
  });

  it("matches only the first pending legacy call", () => {
    const first = applyToolResult(items(), { name: "calculator", result: "5" });
    expect(first.map((item) => item.status)).toEqual(["done", "running"]);
    const second = applyToolResult(first, { name: "calculator", result: "8" });
    expect(second.map((item) => item.result)).toEqual(["5", "8"]);
  });

  it("preserves approval state through the result and terminal event", () => {
    const pending = applyToolResult(items(), { name: "calculator", tool_call_id: "one", status: "waiting_approval", error_type: "approval_required" });
    const final = finishAgentTurn("", pending, "waiting_approval");
    expect(final.content).toContain("等待人工审批");
    expect(final.toolCalls.map((item) => item.status)).toEqual(["waiting_approval", "error"]);
  });

  it("keeps partial output and supplies readable terminal text without duplicating it", () => {
    expect(finishAgentTurn("部分回答", items(), "failed").content).toBe("部分回答\n\nAgent 执行失败。");
    expect(finishAgentTurn("工具调用等待人工审批。", [], "waiting_approval").content).toBe("工具调用等待人工审批。");
    expect(finishAgentTurn("资料不足，无法回答。", [], "completed").content).toBe("资料不足，无法回答。");
    expect(finishAgentTurn("", [], "completed").content).not.toBe("");
  });

  it("restores persisted states and tolerates older messages without metadata", () => {
    expect(restoreToolCalls(undefined)).toBeUndefined();
    const result = restoreToolCalls([
      null, {}, { name: "calculator", status: "failed", error_type: "invalid_arguments" },
      { name: "calculator", status: "waiting_approval" },
      { name: "calculator", status: "completed", result: "5" },
    ]);
    expect(result?.map((item) => item.status)).toEqual(["error", "waiting_approval", "done"]);
  });
});
