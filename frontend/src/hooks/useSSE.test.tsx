import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import { useSSE } from "./useSSE";

function consumer() {
  let api!: ReturnType<typeof useSSE>;
  function Consumer() { api = useSSE(); return null; }
  renderToString(createElement(Consumer));
  vi.stubGlobal("localStorage", { getItem: () => "access" });
  return api;
}
afterEach(() => vi.unstubAllGlobals());

it.each([
  'event: error\ndata: {"message":"failed"}\n\n',
  'event: error\ndata: {"message":"failed"}\n\nevent: done\ndata: {}\n\n',
  'data: {"error":"failed","done":true}\n\n',
])("delivers one error and no completion for %s", async (frame) => {
  const api = consumer();
  const onError = vi.fn(), onDone = vi.fn(), onAborted = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async () => new Response(frame)));
  await api.connect("/x", { onError, onDone, onAborted });
  expect(onError).toHaveBeenCalledTimes(1);
  expect(onDone).not.toHaveBeenCalled();
  expect(onAborted).not.toHaveBeenCalled();
});

it("delivers one completion even when the server sends repeated terminal frames", async () => {
  const api = consumer(), onDone = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async () => new Response('event: done\ndata: {}\n\nevent: done\ndata: {}\n\n')));
  await api.connect("/x", { onDone });
  expect(onDone).toHaveBeenCalledTimes(1);
});

it("stops once and permits sending the next request", async () => {
  const api = consumer(), onAborted = vi.fn(), onDone = vi.fn(), onError = vi.fn();
  vi.stubGlobal("fetch", vi.fn((_url, options) => new Promise((_resolve, reject) => {
    options.signal.addEventListener("abort", () => reject(Object.assign(new Error("stopped"), { name: "AbortError" })));
  })));
  const first = api.connect("/x", { onAborted, onError });
  api.stop();
  await first;
  expect(onAborted).toHaveBeenCalledTimes(1);
  expect(onError).not.toHaveBeenCalled();
  vi.stubGlobal("fetch", vi.fn(async () => new Response('event: done\ndata: {}\n\n')));
  await api.connect("/x", { onDone });
  expect(onDone).toHaveBeenCalledTimes(1);
});

it("delivers run, refusal and approval events before one terminal callback", async () => {
  const api = consumer();
  const onRun = vi.fn(), onRefusal = vi.fn(), onApprovalRequired = vi.fn(), onDone = vi.fn();
  const frames = [
    'event: run\ndata: {"run_id":"run-1"}\n\n',
    'event: refusal\ndata: {"message":"资料不足","reason":"no_candidates"}\n\n',
    'event: approval_required\ndata: {"name":"calculator","tool_call_id":"c1","approval_id":"a1"}\n\n',
    'event: done\ndata: {"status":"waiting_approval"}\n\n',
  ].join("");
  vi.stubGlobal("fetch", vi.fn(async () => new Response(frames)));
  await api.connect("/x", { onRun, onRefusal, onApprovalRequired, onDone });
  expect(onRun).toHaveBeenCalledWith({ run_id: "run-1" });
  expect(onRefusal).toHaveBeenCalledWith({ message: "资料不足", reason: "no_candidates" });
  expect(onApprovalRequired).toHaveBeenCalledWith({ name: "calculator", tool_call_id: "c1", approval_id: "a1" });
  expect(onDone).toHaveBeenCalledExactlyOnceWith({ status: "waiting_approval" });
});

it("isolates a replaced connection and does not replay POST", async () => {
  const api = consumer(), onOldDone = vi.fn(), onOldRun = vi.fn(), onNewRun = vi.fn(), onNewDone = vi.fn();
  let releaseOld!: (response: Response) => void;
  const fetchMock = vi.fn()
    .mockImplementationOnce(() => new Promise<Response>((resolve) => { releaseOld = resolve; }))
    .mockResolvedValueOnce(new Response('event: run\ndata: {"run_id":"new"}\n\nevent: done\ndata: {}\n\n'));
  vi.stubGlobal("fetch", fetchMock);
  const old = api.connect("/x", { onRun: onOldRun, onDone: onOldDone }, { retries: 5 });
  await api.connect("/x", { onRun: onNewRun, onDone: onNewDone });
  releaseOld(new Response('event: run\ndata: {"run_id":"old"}\n\nevent: done\ndata: {}\n\n'));
  await old;
  expect(onOldRun).not.toHaveBeenCalled();
  expect(onOldDone).not.toHaveBeenCalled();
  expect(onNewRun).toHaveBeenCalledExactlyOnceWith({ run_id: "new" });
  expect(onNewDone).toHaveBeenCalledTimes(1);
  expect(fetchMock).toHaveBeenCalledTimes(2);
});
