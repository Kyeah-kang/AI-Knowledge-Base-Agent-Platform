import { createContext, useContext, type ReactNode } from "react";
import { createPortal } from "react-dom";

export const SidebarContext = createContext<{
  target: HTMLElement | null;
  close: () => void;
}>({ target: null, close: () => {} });

// 保留会话和工具列表的页面状态，只把显示位置移到当前导航栏。
export function SidebarSlot({ children }: { children: ReactNode }) {
  const { target } = useContext(SidebarContext);
  return target ? createPortal(children, target) : null;
}

export function useCloseSidebar() {
  return useContext(SidebarContext).close;
}
