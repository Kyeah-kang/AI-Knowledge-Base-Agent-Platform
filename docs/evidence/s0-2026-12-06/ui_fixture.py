"""Local-only deterministic API for reviewing the real S0 frontend. No real accounts or models."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MESSAGES = []
USER = {
    "id": 1,
    "username": "s0-review",
    "email": "fixture@example.invalid",
    "is_admin": False,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def headers_for(self, content_type="application/json; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:55473")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def respond(self, data):
        self.headers_for()
        self.wfile.write(
            json.dumps(
                {"code": 200, "message": "fixture", "data": data}, ensure_ascii=False
            ).encode()
        )

    def do_OPTIONS(self):
        self.headers_for()

    def do_GET(self):
        if self.path.startswith("/api/v1/agent/tools"):
            self.respond(
                [
                    {
                        "id": 1,
                        "name": "calculator",
                        "display_name": "计算器",
                        "description": "S0 页面复核：本地模拟数据",
                        "enabled": True,
                    }
                ]
            )
        elif (
            self.path.startswith("/api/v1/knowledge-bases")
            or self.path == "/api/v1/chat/sessions"
        ):
            self.respond({"items": [], "total": 0})
        elif self.path.startswith("/api/v1/chat/sessions/1"):
            self.respond({"id": 1, "title": "S0 页面复核", "messages": MESSAGES[:]})
        elif self.path.startswith("/api/v1/auth/me"):
            self.respond(USER)
        else:
            self.respond({"items": [], "total": 0})

    def do_POST(self):
        data = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"
        )
        if self.path.endswith("/auth/login"):
            return self.respond(
                {
                    "access_token": "s0-fake-access",
                    "refresh_token": "s0-fake-refresh",
                    "user": USER,
                }
            )
        if self.path == "/__stop":
            self.respond({"stopping": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if not self.path.endswith("/agent/chat/stream"):
            return self.respond({})
        self.headers_for("text/event-stream; charset=utf-8")
        content = data.get("content", "")
        run_id = "s0-ui-run-" + str(len(MESSAGES) + 1)
        MESSAGES.append({"role": "user", "content": content})

        def emit(event, payload):
            self.wfile.write(
                (
                    "event: "
                    + event
                    + "\ndata: "
                    + json.dumps(payload, ensure_ascii=False)
                    + "\n\n"
                ).encode()
            )
            self.wfile.flush()

        def start(call_id, expression):
            emit(
                "tool_call",
                {
                    "name": "calculator",
                    "arguments": json.dumps({"expression": expression}),
                    "tool_call_id": call_id,
                },
            )

        try:
            emit("session", {"session_id": 1})
            emit("run", {"run_id": run_id})
            results, status = [], "completed"
            if "拒答" in content:
                answer = "资料不足，无法基于所选知识库回答。没有召回到相关资料。"
                emit("refusal", {"message": answer, "reason": "no_candidates"})
            elif "审批" in content:
                start("approval-call", "2+3")
                emit(
                    "approval_required",
                    {
                        "name": "calculator",
                        "tool_call_id": "approval-call",
                        "approval_id": "s0-ui-approval",
                        "run_id": run_id,
                    },
                )
                results = [
                    {
                        "name": "calculator",
                        "tool_call_id": "approval-call",
                        "result": "工具需要人工确认",
                        "status": "waiting_approval",
                        "error_type": "approval_required",
                    }
                ]
                status, answer = "waiting_approval", "工具调用等待人工审批。"
            elif "停止" in content:
                answer = ""
                for _ in range(400):
                    answer += "部分回答。"
                    emit("token", {"token": "部分回答。"})
                    time.sleep(0.25)
            else:
                start("failed-call", "1/0")
                start("success-call", "2+3")
                results = [
                    {
                        "name": "calculator",
                        "tool_call_id": "success-call",
                        "result": "2+3 = 5",
                        "status": "completed",
                        "error_type": None,
                    },
                    {
                        "name": "calculator",
                        "tool_call_id": "failed-call",
                        "result": "截断后的错误显示文本",
                        "status": "failed",
                        "error_type": "invalid_arguments",
                    },
                ]
                answer = "第一个计算失败；第二个计算结果为 5。"
            for result in results:
                emit("tool_result", result)
            if (
                "拒答" not in content
                and "审批" not in content
                and "停止" not in content
            ):
                emit("token", {"token": answer})
            MESSAGES.append(
                {
                    "role": "assistant",
                    "content": answer,
                    "extra_meta": {
                        "run_id": run_id,
                        "agent_status": status,
                        "tool_calls": results,
                    },
                }
            )
            emit("done", {"status": status, "run_id": run_id})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


if __name__ == "__main__":
    print("S0 fixture API: http://127.0.0.1:55474 (fake data only)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 55474), Handler).serve_forever()
