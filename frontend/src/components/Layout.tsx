import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Button, Drawer, Dropdown, Spin } from "antd";
import {
  AppstoreOutlined, BookOutlined, CloseOutlined, DownOutlined, LogoutOutlined,
  MenuFoldOutlined, MenuOutlined, MenuUnfoldOutlined, MessageOutlined, RobotOutlined,
  SettingOutlined, TeamOutlined, ToolOutlined, UserOutlined,
} from "@ant-design/icons";
import { useAuthStore } from "../store/authStore";
import Brand from "./Brand";
import LibraryLinks from "./LibraryLinks";
import { RefreshLibrariesContext } from "./LibraryShortcuts";
import { SidebarContext } from "./SidebarSlot";
import "./Layout.css";

const navigation = [
  { to: "/dashboard", icon: <AppstoreOutlined />, label: "工作台" },
  { to: "/chat", icon: <MessageOutlined />, label: "智能对话", short: "对话" },
  { to: "/agent", icon: <RobotOutlined />, label: "Agent 对话", short: "Agent" },
  { to: "/knowledge-bases", icon: <BookOutlined />, label: "知识库" },
];

function Navigation({ compact = false, mobile = false }) {
  return (
    <nav aria-label="主导航" className={mobile ? "mobile-tabs" : "side-nav"}>
      {navigation.map(({ to, label, icon, short }) => (
        <NavLink key={to} to={to} title={label} aria-label={label}>
          {icon}{!compact && (mobile ? short ?? label : label)}
        </NavLink>
      ))}
    </nav>
  );
}

function Account({ compact = false }: { compact?: boolean }) {
  const navigate = useNavigate();
  const { user, logout } = useAuthStore();
  const name = user?.nickname || user?.username || "用户";
  const items = [
    { key: "profile", icon: <UserOutlined />, label: "个人中心", onClick: () => navigate("/profile") },
    { key: "logout", icon: <LogoutOutlined />, label: "退出登录", onClick: () => { logout(); navigate("/login"); } },
  ];
  return (
    <Dropdown menu={{ items }} trigger={["click"]} placement="topLeft">
      <button className="account-button" aria-label={name + "的账户菜单"} title={name}>
        <span className="user-monogram">{Array.from(name)[0].toUpperCase()}</span>
        {!compact && <><span className="ellipsis">{name}</span><DownOutlined /></>}
      </button>
    </Dropdown>
  );
}

export default function Layout() {
  const [mobile, setMobile] = useState(() => window.matchMedia("(max-width: 768px)").matches);
  const [collapsed, setCollapsed] = useState(false);
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState<HTMLDivElement | null>(null);
  const [revision, setRevision] = useState(0);
  const refreshLibraries = useCallback(() => setRevision((v) => v + 1), []);
  const close = useCallback(() => setOpen(false), []);
  const content = useRef<HTMLElement>(null);
  const isAdmin = useAuthStore((s) => s.isAdmin);
  const { pathname, key, state } = useLocation();
  const compact = !mobile && collapsed;
  const conversation = pathname === "/chat" || pathname === "/agent";
  const admin = pathname.startsWith("/admin");

  useEffect(() => {
    const media = window.matchMedia("(max-width: 768px)");
    const update = () => { setMobile(media.matches); close(); };
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [close]);

  useEffect(() => {
    if (pathname === "/chat" && state?.showHistory) {
      if (window.matchMedia("(max-width: 768px)").matches) setOpen(true);
      else setCollapsed(false);
    } else close();
  }, [key, pathname, state, close]);
  useEffect(() => { content.current?.scrollTo(0, 0); }, [pathname]);

  const sidebar = (
    <aside className={compact ? "workspace-sidebar compact" : "workspace-sidebar"}>
      <div className="side-brand">
        <Link to="/dashboard"><Brand compact={compact} /></Link>
        {mobile && <Button type="text" aria-label="关闭导航" onClick={close} icon={<CloseOutlined />} />}
      </div>
      <div className="side-navigation">
        <Navigation compact={compact} />
        {isAdmin && (
          <nav className="side-nav admin-nav" aria-label="管理后台">
            <NavLink to="/admin" title="管理后台" aria-label="管理后台">
              <SettingOutlined />{!compact && "管理后台"}
            </NavLink>
            {admin && <>
              <NavLink to="/admin/users" title="用户管理" aria-label="用户管理"><TeamOutlined />{!compact && "用户管理"}</NavLink>
              <NavLink to="/admin/tools" title="工具管理" aria-label="工具管理"><ToolOutlined />{!compact && "工具管理"}</NavLink>
            </>}
          </nav>
        )}
      </div>
      <div className="sidebar-extra" ref={setTarget}>
        {!conversation && !compact && <LibraryLinks revision={revision} />}
      </div>
      <div className="side-footer">
        <Account compact={compact} />
        {!mobile && (
          <Button type="text" title={compact ? "展开侧栏" : "收起侧栏"} aria-label={compact ? "展开侧栏" : "收起侧栏"}
            icon={compact ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />} onClick={() => setCollapsed(!collapsed)} />
        )}
      </div>
    </aside>
  );

  return (
    <RefreshLibrariesContext.Provider value={refreshLibraries}>
      <SidebarContext.Provider value={{ target, close }}>
        <div className="workspace-shell">
          {mobile ? (
            <header className="mobile-header">
              <div className="mobile-bar">
                <Button type="text" aria-label="打开导航" icon={<MenuOutlined />} onClick={() => setOpen(true)} />
                <Link to="/dashboard"><Brand /></Link>
                <Account compact />
              </div>
              {!conversation && <Navigation mobile />}
              <Drawer placement="left" open={open} onClose={close} closable={false} destroyOnHidden size={272}
                styles={{ body: { padding: 0 } }} aria-label="导航栏">
                {sidebar}
              </Drawer>
            </header>
          ) : sidebar}
          <main ref={content} className={conversation ? "workspace-content conversation" : "workspace-content"}>
            <Suspense fallback={<Spin className="page-spinner" delay={180} aria-label="加载页面" />}>
              <Outlet />
            </Suspense>
          </main>
        </div>
      </SidebarContext.Provider>
    </RefreshLibrariesContext.Provider>
  );
}
