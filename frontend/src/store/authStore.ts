// 认证状态管理

import { create } from "zustand";
import {
  getAccessToken,
  getRefreshToken,
  setAccessToken,
  setRefreshToken,
  setUserInfo,
  clearAuth,
  getUserInfo,
} from "../utils/token";
import { logout as logoutRequest } from "../api/auth";

interface User {
  id: number;
  username: string;
  email: string;
  is_admin: boolean;
}

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  login: (tokenData: {
    access_token: string;
    refresh_token: string;
    user: User;
  }) => void;
  setUser: (user: User) => void;
  logout: () => void;
  init: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  isAuthenticated: !!getAccessToken(),
  isAdmin: false,

  login: (tokenData) => {
    setAccessToken(tokenData.access_token);
    setRefreshToken(tokenData.refresh_token);
    setUserInfo(tokenData.user);
    set({
      user: tokenData.user,
      isAuthenticated: true,
      isAdmin: tokenData.user.is_admin,
    });
  },

  setUser: (user) => {
    setUserInfo(user);
    set({ user, isAdmin: user.is_admin });
  },

  logout: () => {
    // 在清理本地凭据前固定传入两张 token，避免请求拦截器读取不到 access token。
    const refresh = getRefreshToken();
    const access = getAccessToken();
    if (refresh) {
      void logoutRequest(refresh, access ?? undefined).catch(() => {
        /* 服务端不可用时仍然清理本地登录状态。 */
      });
    }
    clearAuth();
    set({ user: null, isAuthenticated: false, isAdmin: false });
  },

  init: () => {
    const user = getUserInfo();
    if (user) {
      set({ user, isAuthenticated: true, isAdmin: user.is_admin });
    }
  },
}));
