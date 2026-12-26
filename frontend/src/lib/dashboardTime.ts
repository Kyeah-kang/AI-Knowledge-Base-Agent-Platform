import { apiDate } from "./apiTime";

export function greeting(date: Date) {
  const hour = date.getHours();
  if (hour < 5 || hour >= 18) return "晚上好";
  if (hour < 11) return "早上好";
  if (hour < 13) return "中午好";
  return "下午好";
}

export function sessionTime(timestamp: string, now: Date) {
  const date = apiDate(timestamp);
  if (!Number.isFinite(date.getTime())) return "时间未知";
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  const time = date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (date.toDateString() === now.toDateString()) return "今天 " + time;
  if (date.toDateString() === yesterday.toDateString()) return "昨天 " + time;
  if (date.getFullYear() !== now.getFullYear()) return date.toLocaleDateString("zh-CN");
  return (date.getMonth() + 1) + " 月 " + date.getDate() + " 日";
}
