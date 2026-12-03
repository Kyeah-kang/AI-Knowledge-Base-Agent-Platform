"""验证聊天 RAG：选会话 → 选知识库 → 提问 → 等回答（临时）。"""

import os
import sys

from playwright.sync_api import sync_playwright

E2E_USER = os.environ.get("E2E_USER", "admin")
E2E_PASSWORD = os.environ.get("E2E_PASSWORD", "")
if not E2E_PASSWORD:
    sys.exit("请先设置环境变量 E2E_PASSWORD（本地演示账号密码），不要把口令硬编码进脚本")

TMP = r"D:/python/AI Knowledge Base Agent Platform/.workbuddy/tmp"

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    page = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    page.goto("http://localhost", wait_until="networkidle")
    page.fill("#login_username", E2E_USER)
    page.fill("#login_password", E2E_PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url("**/dashboard", timeout=15000)

    page.get_by_text("智能对话", exact=True).first.click()
    page.wait_for_url("**/chat", timeout=10000)
    page.wait_for_timeout(1200)

    # 选一个已有会话（文本含"条消息"）
    try:
        page.get_by_text("条消息").first.click()
        page.wait_for_timeout(1200)
        print("session selected")
    except Exception as e:
        print("session click err:", type(e).__name__)

    # 选知识库（第一个 select）
    try:
        page.locator(".ant-select").nth(0).click()
        page.wait_for_timeout(800)
        opts = page.locator(".ant-select-dropdown .ant-select-item-option")
        print(
            "kb options:",
            opts.count(),
            [opts.nth(i).inner_text() for i in range(min(opts.count(), 5))],
        )
        page.get_by_text("验证测试库", exact=True).first.click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        print("kb selected")
    except Exception as e:
        print("kb select err:", type(e).__name__, str(e)[:100])

    # 提问
    page.fill("textarea", "公司年假有几天？")
    page.get_by_text("发送", exact=True).first.click()
    page.wait_for_timeout(18000)

    tail = page.inner_text("body")[-700:].replace("\n", "|")
    print("BODY_TAIL:", tail)
    page.screenshot(path=f"{TMP}/chat-answer.png")
    b.close()
