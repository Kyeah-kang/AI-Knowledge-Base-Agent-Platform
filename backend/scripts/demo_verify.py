"""Playwright 全流程录屏验证（临时演示脚本）。

录屏 + 每步截图：登录 → 知识库 → 上传 → 聊天问答 → Agent 计算。
各阶段互相 try/except，任何一步失败不中断录屏，便于定位问题。

凭据从环境变量读取，不写进仓库：
    E2E_USER（默认 admin）、E2E_PASSWORD（必填）
"""

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost"
TMP = Path(r"D:/python/AI Knowledge Base Agent Platform/.workbuddy/tmp")
VIDEO = TMP / "video"
VIDEO.mkdir(parents=True, exist_ok=True)

E2E_USER = os.environ.get("E2E_USER", "admin")
E2E_PASSWORD = os.environ.get("E2E_PASSWORD", "")
if not E2E_PASSWORD:
    sys.exit("请先设置环境变量 E2E_PASSWORD（本地演示账号密码），不要把口令硬编码进脚本")

(TMP / "upload_demo.txt").write_text(
    "员工报销制度：差旅费需在出差结束后 7 天内提交，住宿标准每晚不超过 500 元。",
    encoding="utf-8",
)


def shot(page, name: str) -> None:
    page.screenshot(path=str(TMP / name))


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(
            record_video_dir=str(VIDEO),
            record_video_size={"width": 1280, "height": 800},
            viewport={"width": 1280, "height": 800},
        )
        page = ctx.new_page()
        try:
            # 1. 登录
            page.goto(BASE, wait_until="networkidle")
            page.fill("#login_username", E2E_USER)
            page.fill("#login_password", E2E_PASSWORD)
            page.click("button[type=submit]")
            page.wait_for_url("**/dashboard", timeout=15000)
            shot(page, "f01-dashboard.png")

            # 2. 知识库 → 文档
            page.get_by_role("link", name="知识库", exact=True).click()
            page.wait_for_url("**/knowledge-bases", timeout=10000)
            page.locator(".library-card").first.get_by_role("link").click()
            page.wait_for_url("**/documents", timeout=10000)
            page.wait_for_timeout(1000)
            shot(page, "f02-doc-page.png")

            # 3. 上传文件（真实文件选择）+ 等后台处理
            page.set_input_files("input[type=file]", str(TMP / "upload_demo.txt"))
            page.wait_for_timeout(6000)
            shot(page, "f03-uploaded.png")

            # 4. 智能对话（选知识库 + 提问 + 等回答）
            try:
                page.get_by_text("智能对话", exact=True).first.click()
                page.wait_for_url("**/chat", timeout=10000)
                page.locator(".chat-topbar").get_by_text("新建对话", exact=True).click()
                page.wait_for_timeout(800)
                page.locator(".chat-kb-select").click()
                page.wait_for_timeout(600)
                page.locator(".ant-select-dropdown").get_by_text("验证测试库", exact=True).click()
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                page.fill("textarea", "公司年假有几天？")
                page.get_by_role("button", name="发送", exact=True).click()
                page.wait_for_timeout(15000)
                shot(page, "f04-chat.png")
            except Exception as exc:  # noqa: BLE001
                print("CHAT_STEP_ERROR:", type(exc).__name__, str(exc)[:120])

            # 5. Agent 计算器
            try:
                page.get_by_text("Agent 对话", exact=True).first.click()
                page.wait_for_url("**/agent", timeout=10000)
                page.wait_for_timeout(800)
                page.locator("textarea").first.fill("计算 1024*768")
                page.get_by_role("button", name="发送", exact=True).click()
                page.wait_for_timeout(12000)
                shot(page, "f05-agent.png")
            except Exception as exc:  # noqa: BLE001
                print("AGENT_STEP_ERROR:", type(exc).__name__, str(exc)[:120])
        finally:
            ctx.close()
            browser.close()

    vids = sorted(VIDEO.glob("*.webm"), key=lambda x: x.stat().st_mtime)
    print("VIDEO:", vids[-1] if vids else "none")


if __name__ == "__main__":
    main()
