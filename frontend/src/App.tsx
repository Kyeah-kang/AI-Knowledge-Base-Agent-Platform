// 应用入口

import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { App as AntApp, ConfigProvider, Spin, type ThemeConfig } from "antd";
import zhCN from "antd/locale/zh_CN";

import Layout from "./components/Layout";
import ProtectedRoute from "./components/ProtectedRoute";
import AdminRoute from "./components/AdminRoute";
import Dashboard from "./pages/Dashboard";

const Login = lazy(() => import("./pages/Login"));
const Register = lazy(() => import("./pages/Register"));
const Chat = lazy(() => import("./pages/Chat"));
const AgentChat = lazy(() => import("./pages/AgentChat"));
const KnowledgeBaseList = lazy(() => import("./pages/KnowledgeBaseList"));
const DocumentList = lazy(() => import("./pages/DocumentList"));
const Profile = lazy(() => import("./pages/Profile"));
const UserManage = lazy(() => import("./pages/admin/UserManage"));
const ToolManage = lazy(() => import("./pages/admin/ToolManage"));

const theme: ThemeConfig = {
  token: {
    colorPrimary: "#365ff0",
    colorInfo: "#365ff0",
    colorText: "#19223d",
    colorTextSecondary: "#53617b",
    colorTextTertiary: "#70809b",
    colorBorder: "#d9e2f3",
    colorBorderSecondary: "#e6ebf4",
    colorBgLayout: "#f5f8fe",
    fontFamily: '"Segoe UI", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif',
    borderRadius: 10,
    borderRadiusLG: 16,
    controlHeight: 36,
    controlHeightLG: 44,
  },
  components: {
    Button: { primaryShadow: "0 6px 16px #365ff02b", fontWeight: 550, borderRadiusLG: 11 },
    Table: { headerBg: "#f6f8fc", headerColor: "#53617b", rowHoverBg: "#f7faff" },
    Input: { borderRadiusLG: 11 },
  },
};

function App() {
  return (
    <ConfigProvider locale={zhCN} theme={theme}>
      <AntApp className="workspace-app">
        <Suspense fallback={<Spin fullscreen delay={180} />}>
          <BrowserRouter>
            <Routes>
              {/* 公开路由 */}
              <Route path="/login" element={<Login />} />
              <Route path="/register" element={<Register />} />

              {/* 需要登录的路由 */}
              <Route element={<ProtectedRoute />}>
                <Route element={<Layout />}>
                  <Route path="/dashboard" element={<Dashboard />} />
                  <Route path="/chat" element={<Chat />} />
                  <Route path="/agent" element={<AgentChat />} />
                  <Route path="/knowledge-bases" element={<KnowledgeBaseList />} />
                  <Route path="/knowledge-bases/:kbId/documents" element={<DocumentList />} />
                  <Route path="/profile" element={<Profile />} />

                  {/* 管理员路由 */}
                  <Route element={<AdminRoute />}>
                    <Route path="/admin/users" element={<UserManage />} />
                    <Route path="/admin/tools" element={<ToolManage />} />
                    <Route path="/admin" element={<Navigate to="/admin/users" replace />} />
                  </Route>

                  {/* 默认重定向 */}
                  <Route path="/" element={<Navigate to="/dashboard" replace />} />
                  <Route path="*" element={<Navigate to="/dashboard" replace />} />
                </Route>
              </Route>
            </Routes>
          </BrowserRouter>
        </Suspense>
      </AntApp>
    </ConfigProvider>
  );
}

export default App;
