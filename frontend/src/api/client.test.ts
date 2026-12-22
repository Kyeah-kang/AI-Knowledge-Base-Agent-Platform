import axios, { AxiosError, AxiosHeaders } from "axios";
import type { InternalAxiosRequestConfig } from "axios";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import client from "./client";
import { logout } from "./auth";
import { clearAuth, getAccessToken, getRefreshToken, setAccessToken, setRefreshToken } from "../utils/token";

const tokens = (n: number) => ({ access_token: `access-${n}`, refresh_token: `refresh-${n}`, user: { id: 7 } });
const response = (config: InternalAxiosRequestConfig, status = 200) => ({
  config, status, statusText: String(status), headers: new AxiosHeaders(), data: {},
});
const unauthorized = (config: InternalAxiosRequestConfig) =>
  new AxiosError("unauthorized", "ERR_BAD_REQUEST", config, undefined, response(config, 401));

beforeEach(() => {
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  });
  vi.stubGlobal("window", { location: { href: "" } });
  setAccessToken("access-0");
  setRefreshToken("refresh-0");
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("persists both tokens through two refresh rotations", async () => {
  const refresh = vi.spyOn(axios, "post")
    .mockResolvedValueOnce({ data: { data: tokens(1) } })
    .mockResolvedValueOnce({ data: { data: tokens(2) } });
  let calls = 0;
  client.defaults.adapter = async (config) => {
    if (++calls % 2) throw unauthorized(config);
    return response(config);
  };
  await client.get("/first");
  await client.get("/second");
  expect(getAccessToken()).toBe("access-2");
  expect(getRefreshToken()).toBe("refresh-2");
  expect(refresh.mock.calls[1][1]).toEqual({ refresh_token: "refresh-1" });
});

it("coalesces concurrent 401s and reuses rotated credentials", async () => {
  const refresh = vi.spyOn(axios, "post").mockResolvedValue({ data: { data: tokens(1) } });
  client.defaults.adapter = async (config) => {
    if (config.headers.Authorization === "Bearer access-0") throw unauthorized(config);
    return response(config);
  };
  await Promise.all(Array.from({ length: 20 }, () => client.get("/resource")));
  expect(refresh).toHaveBeenCalledTimes(1);
});

it("does not resurrect credentials after logout", async () => {
  let finish!: (value: unknown) => void;
  const refresh = vi.spyOn(axios, "post").mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
  client.defaults.adapter = async (config) => { throw unauthorized(config); };
  const request = client.get("/resource");
  await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  clearAuth();
  finish({ data: { data: tokens(1) } });
  await expect(request).rejects.toThrow();
  expect(getAccessToken()).toBeNull();
  expect(getRefreshToken()).toBeNull();
});

it("sends the captured access token with logout after local credentials are cleared", async () => {
  let sent: InternalAxiosRequestConfig | undefined;
  client.defaults.adapter = async (config) => {
    sent = config;
    return response(config);
  };
  const request = logout("refresh-0", getAccessToken() ?? undefined);
  clearAuth();
  await request;
  expect(sent?.headers.Authorization).toBe("Bearer access-0");
  expect(JSON.parse(sent?.data as string)).toEqual({ refresh_token: "refresh-0" });
});

it("keeps credentials on a transient refresh failure", async () => {
  vi.spyOn(axios, "post").mockRejectedValue(new Error("network unavailable"));
  client.defaults.adapter = async (config) => { throw unauthorized(config); };
  await expect(client.get("/resource")).rejects.toThrow();
  expect(getRefreshToken()).toBe("refresh-0");
  expect(window.location.href).toBe("");
});

it.each(["login", "register", "refresh", "logout"])("never refreshes auth/%s recursively", async (endpoint) => {
  const refresh = vi.spyOn(axios, "post");
  client.defaults.adapter = async (config) => { throw unauthorized(config); };
  await expect(client.post(`/auth/${endpoint}`, {})).rejects.toThrow();
  expect(refresh).not.toHaveBeenCalled();
});

it("a delayed 401 uses already rotated tokens without refreshing again", async () => {
  const refresh = vi.spyOn(axios, "post").mockResolvedValue({ data: { data: tokens(1) } });
  let release!: () => void;
  const delayed = new Promise<void>((resolve) => { release = resolve; });
  client.defaults.adapter = async (config) => {
    if (config.headers.Authorization === "Bearer access-0") {
      if (config.url === "/late") await delayed;
      throw unauthorized(config);
    }
    return response(config);
  };
  const late = client.get("/late");
  await client.get("/early");
  release();
  await late;
  expect(refresh).toHaveBeenCalledTimes(1);
});

it("a pending old refresh cannot replace a newly logged-in account", async () => {
  let finish!: (value: unknown) => void;
  const refresh = vi.spyOn(axios, "post").mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
  client.defaults.adapter = async (config) => { throw unauthorized(config); };
  const request = client.get("/resource");
  await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  setAccessToken("another-account");
  setRefreshToken("another-refresh");
  finish({ data: { data: tokens(1) } });
  await expect(request).rejects.toThrow();
  expect(getAccessToken()).toBe("another-account");
  expect(getRefreshToken()).toBe("another-refresh");
});

it("never replays an old account's request after an account switch at dispatch", async () => {
  vi.spyOn(axios, "post").mockResolvedValue({ data: { data: tokens(1) } });
  let calls = 0;
  client.defaults.adapter = async (config) => {
    calls += 1;
    throw unauthorized(config);
  };
  // Axios runs request interceptors in reverse order. Switch immediately before
  // the authentication interceptor handles the queued replay.
  const interceptor = client.interceptors.request.use((config) => {
    if ((config as InternalAxiosRequestConfig & { _retry?: boolean })._retry) {
      setAccessToken("another-account");
      setRefreshToken("another-refresh");
    }
    return config;
  });
  try {
    await expect(client.get("/old-account-write")).rejects.toThrow("登录状态已变更");
    expect(calls).toBe(1);
    expect(getAccessToken()).toBe("another-account");
  } finally {
    client.interceptors.request.eject(interceptor);
  }
});

it("rejects malformed refresh responses without saving partial credentials", async () => {
  vi.spyOn(axios, "post").mockResolvedValue({ data: { data: { access_token: "partial" } } });
  client.defaults.adapter = async (config) => { throw unauthorized(config); };
  await expect(client.get("/resource")).rejects.toThrow("响应不完整");
  expect(getAccessToken()).toBe("access-0");
});

it("clears authentication only on definitive refresh rejection", async () => {
  const rejected = unauthorized({ headers: new AxiosHeaders() } as InternalAxiosRequestConfig);
  vi.spyOn(axios, "post").mockRejectedValue(rejected);
  client.defaults.adapter = async (config) => { throw unauthorized(config); };
  await expect(client.get("/resource")).rejects.toThrow();
  expect(getAccessToken()).toBeNull();
  expect(window.location.href).toBe("/login");
});
