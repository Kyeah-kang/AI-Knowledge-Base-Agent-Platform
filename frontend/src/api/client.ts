// Axios 实例 — 自动携带 Token + 自动刷新

import axios from "axios";
import type { InternalAxiosRequestConfig } from "axios";
import { getAccessToken, getRefreshToken, getAuthGeneration, rotateTokens, setUserInfo, clearAuth } from "../utils/token";

/**
 * 后端 API 前缀（唯一来源）。
 *
 * 两种部署形态都兼容：
 *   - 本机开发：默认走 Vite `/api` 代理；也可在 `.env` 显式设置完整 API 地址
 *   - 容器/生产：构建时传 VITE_API_BASE_URL=/api/v1，由 nginx 同源反代（无 CORS）
 *
 * 默认值刻意用相对路径 `/api/v1`：同源部署时不需要配置任何环境变量。
 */
export const API_BASE =
  import.meta.env.DEV
    ? "/api/v1"
    : import.meta.env.VITE_API_BASE_URL || "/api/v1";

const client = axios.create({
  baseURL: API_BASE,
  timeout: 30000,
  headers: { "Content-Type": "application/json" },
});

type AuthRequest = InternalAxiosRequestConfig & { _retry?: boolean; _authGeneration?: number };
let refreshing: { generation: number; token: string; promise: Promise<string> } | null = null;
const isAuthEndpoint = (url = "") => /\/auth\/(login|register|refresh|logout)(?:[/?#]|$)/.test(url);

function refreshAccess(generation: number, token: string): Promise<string> {
  if (refreshing?.generation === generation && refreshing.token === token) return refreshing.promise;
  const promise = (async () => {
    try {
      const res = await axios.post(`${API_BASE}/auth/refresh`, { refresh_token: token });
      if (getAuthGeneration() !== generation || getRefreshToken() !== token) {
        throw new Error("登录状态已变更，请重新发送请求");
      }
      const data = res.data.data;
      if (typeof data?.access_token !== "string" || !data.access_token ||
          typeof data?.refresh_token !== "string" || !data.refresh_token) {
        throw new Error("刷新令牌响应不完整");
      }
      rotateTokens(data.access_token, data.refresh_token);
      if (data.user) setUserInfo(data.user);
      return data.access_token as string;
    } catch (error) {
      if (getAuthGeneration() === generation && getRefreshToken() === token &&
          axios.isAxiosError(error) && [401, 403].includes(error.response?.status ?? 0)) {
        clearAuth();
        window.location.href = "/login";
      }
      throw error;
    }
  })().finally(() => {
    if (refreshing?.promise === promise) refreshing = null;
  });
  refreshing = { generation, token, promise };
  return promise;
}

// 请求拦截器：自动带 Token
client.interceptors.request.use((config) => {
  const request = config as AuthRequest;
  if (request._retry && request._authGeneration !== getAuthGeneration()) {
    throw new Error("登录状态已变更，请重新发送请求");
  }
  request._authGeneration = getAuthGeneration();
  const token = getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// 响应拦截器：401 时自动用 refresh_token 刷新
client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config as AuthRequest | undefined;
    if (
      error.response?.status === 401 &&
      originalRequest &&
      !originalRequest._retry &&
      !isAuthEndpoint(originalRequest.url) &&
      originalRequest._authGeneration === getAuthGeneration()
    ) {
      originalRequest._retry = true;
      const generation = getAuthGeneration();
      const current = getAccessToken();
      const token = getRefreshToken();
      if (!token) {
        clearAuth();
        window.location.href = "/login";
        throw error;
      }
      const access = current && originalRequest.headers.Authorization !== `Bearer ${current}`
        ? current : await refreshAccess(generation, token);
      if (getAuthGeneration() !== generation) throw new Error("登录状态已变更");
      originalRequest.headers.Authorization = `Bearer ${access}`;
      return client(originalRequest);
    }
    return Promise.reject(error);
  }
);

export default client;
