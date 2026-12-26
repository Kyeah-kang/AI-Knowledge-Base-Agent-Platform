import type { MessageInstance } from "antd/es/message/interface";

export async function copyAnswer(content: string, notify: MessageInstance) {
  try {
    await navigator.clipboard.writeText(content);
    notify.success("回答已复制");
  } catch {
    notify.error("复制失败，请手动选择文本复制");
  }
}
