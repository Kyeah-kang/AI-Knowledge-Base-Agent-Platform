// 后端 MySQL DATETIME 存储 UTC，序列化时可能不带时区。已有偏移量的时间保持原意。
export function apiDate(timestamp: string) {
  const naive = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(timestamp);
  return new Date(naive ? timestamp + "Z" : timestamp);
}

export function localTime(timestamp: string) {
  const date = apiDate(timestamp);
  return Number.isFinite(date.getTime()) ? date.toLocaleString("zh-CN") : "时间未知";
}
