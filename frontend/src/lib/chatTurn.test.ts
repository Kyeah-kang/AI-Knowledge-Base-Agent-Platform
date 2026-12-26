import { expect, it } from "vitest";
import type { ChatMessage } from "../api/chat";
import { reconcileChatTurn } from "./chatTurn";

function pair(id: number, question: string, answer: string): ChatMessage[] {
  const fields = { session_id: 1, created_at: "2026-01-01T00:00:00Z" };
  return [
    { ...fields, id, role: "user", content: question },
    { ...fields, id: id + 1, role: "assistant", content: answer },
  ];
}

const previous = pair(1, "第一问", "第一答");
const pending = pair(-2, "第二问", "第二答");
const local = [...previous, ...pending];
const saved = pair(3, "第二问", "第二答");

it("keeps the current answer when the read precedes commit or ends at the user message", () => {
  expect(reconcileChatTurn(local, { messages: previous })).toBe(local);
  expect(reconcileChatTurn(local, { messages: [...previous, saved[0]] })).toBe(local);
});

it("does not restore a stale identical pair or a truncated history", () => {
  const repeated = [...previous, ...pair(-2, "第一问", "第一答")];
  expect(reconcileChatTurn(repeated, { messages: previous })).toBe(repeated);
  expect(reconcileChatTurn(local, { messages: [...previous, ...saved], message_total: 6 })).toBe(local);
});

it("keeps the refusal text when the server returns a different reply or session", () => {
  const refused = [...previous, ...pair(-2, "第二问", "资料不足，无法基于所选知识库回答。")];
  expect(reconcileChatTurn(refused, { messages: saved })).toBe(refused);
  const other = saved.map((item) => ({ ...item, session_id: 2 }));
  expect(reconcileChatTurn(local, { messages: other })).toBe(local);
});

it("attaches saved IDs and keeps streamed sources and earlier interrupted turns", () => {
  const citations = [{ document_id: 6, document_name: "手册", snippet: "节选" }];
  const interrupted = pair(-4, "未完成的问题", "部分回答（已停止生成）");
  const shown = [...interrupted, pending[0], { ...pending[1], citations }];
  expect(reconcileChatTurn(shown, { messages: saved, message_total: 2 })).toEqual([
    ...interrupted, saved[0], { ...saved[1], citations },
  ]);
});

it("matches the original question ID on edit and restores its server citations", () => {
  const citations = [{ document_id: 7, document_name: "报告", snippet: "节选" }];
  const edited = [saved[0], pending[1]];
  expect(reconcileChatTurn(edited, { messages: pair(5, "第二问", "第二答") })).toBe(edited);
  const synced = reconcileChatTurn(edited, {
    messages: [saved[0], { ...saved[1], extra_meta: { citations } }],
  });
  expect(synced[1]).toMatchObject({ id: 4, citations });
});
