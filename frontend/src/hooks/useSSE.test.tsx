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
