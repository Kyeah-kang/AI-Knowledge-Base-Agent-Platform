"""验证 Agent 计算器（临时）。"""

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

    page.get_by_text("Agent 对话", exact=True).first.click()
    page.wait_for_url("**/agent", timeout=10000)
    page.wait_for_timeout(1500)
    print("textareas:", page.locator("textarea").count())
    page.locator("textarea").first.fill("计算 1024*768")
    page.get_by_text("发送", exact=True).first.click()
    page.wait_for_timeout(18000)
    print("BODY:", page.inner_text("body")[-700:].replace("\n", "|"))
    page.screenshot(path=f"{TMP}/agent-answer.png")
    b.close()
