// SSE 流式读取 Hook —— 薄封装（P2-11）
//
// 真正的解析与断流/重试逻辑在 `lib/sseParser.ts` 与 `lib/sseClient.ts`（已单测）。
// 这里只做三件事：拿 token、把帧翻译成业务回调、把最终结果翻译成 onDone/onError/onAborted。

import { useCallback, useEffect, useRef } from "react";
import { parseSSEData } from "../lib/sseParser";
import { streamSSE } from "../lib/sseClient";

export type SSEOptions = {
  /** 默认 POST：消息内容走 body，不再放进 URL（P1-12） */
  method?: "GET" | "POST";
  /** POST 时的 JSON 请求体 */
  body?: unknown;
  /** 仅只读 GET 支持显式重试；POST 不自动重发。 */
  retries?: number;
};

type SSEEventHandler = {
  onToken?: (token: string) => void;
  onToolCall?: (data: any) => void;
  onToolResult?: (data: any) => void;
  onRag?: (data: any) => void;
  onSession?: (data: any) => void;
  onRun?: (data: { run_id?: string }) => void;
  onRefusal?: (data: { message?: string; reason?: string }) => void;
  onApprovalRequired?: (data: { name?: string; tool_call_id?: string; approval_id?: string; run_id?: string }) => void;
  onError?: (msg: string) => void;
  onDone?: (data: any) => void;
  /** 用户主动停止（与 onError 区分：停止不算失败） */
  onAborted?: () => void;
};

export function useSSE() {
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  const connect = useCallback(
    async (url: string, handlers: SSEEventHandler, options: SSEOptions = {}) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const accessToken = localStorage.getItem("access_token");
      let donePayload: any = null;

      const outcome = await streamSSE({
        url,
        method: options.method ?? "POST",
        headers: { Authorization: `Bearer ${accessToken}` },
        body: options.body,
        retries: options.retries,
        signal: controller.signal,
        onFrame: (frame) => {
          if (abortRef.current !== controller) return;
          const payload = parseSSEData(frame.data) as Record<string, any>;

          switch (frame.event) {
            case "token":
              handlers.onToken?.(payload?.token ?? "");
              break;
            case "tool_call":
              handlers.onToolCall?.(payload);
              break;
            case "tool_result":
              handlers.onToolResult?.(payload);
              break;
            case "rag":
              handlers.onRag?.(payload);
              break;
            case "session":
              handlers.onSession?.(payload);
              break;
            case "run":
              handlers.onRun?.(payload);
              break;
            case "refusal":
              handlers.onRefusal?.(payload);
              break;
            case "approval_required":
              handlers.onApprovalRequired?.(payload);
              break;
            case "error":
              // The final outcome invokes onError exactly once.
              break;
            case "done":
              donePayload = payload;
              break;
            default:
              // 普通聊天用"无事件名 + {token, done}"的格式
              if (payload?.token !== undefined) {
                handlers.onToken?.(payload.token);
              }
              if (payload?.done === true) {
                donePayload = payload;
              }
              break;
          }
        },
      });

      if (abortRef.current !== controller) return outcome;
      abortRef.current = null;
      if (outcome.status === "aborted") {
        handlers.onAborted?.();
        return outcome;
      }
      if (outcome.status === "done") {
        handlers.onDone?.(donePayload);
        return outcome;
      }
      if (outcome.status === "error" || outcome.status === "http_error") {
        handlers.onError?.(outcome.message ?? "请求失败");
      }
      return outcome;
    },
    []
  );

  /** 用户点"停止生成" */
  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  /** 兼容旧调用名 */
  const disconnect = stop;

  return { connect, stop, disconnect };
}
