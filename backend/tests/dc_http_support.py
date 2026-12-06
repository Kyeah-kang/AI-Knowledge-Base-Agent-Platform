"""Local-only DC HTTP harness. No application routes or business services changed."""

import asyncio
import json
import socket
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI, Request
from starlette.responses import StreamingResponse


@asynccontextmanager
async def serve(app, *, lifespan="off"):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    listener.setblocking(False)
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, lifespan=lifespan, log_level="warning")
    )
    server.install_signal_handlers = lambda: None
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(10):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("test server failed to start")
                await asyncio.sleep(0.01)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        try:
            async with asyncio.timeout(10):
                await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            listener.close()


@dataclass
class ModelCase:
    mode: str
    entered: asyncio.Event = field(default_factory=asyncio.Event)
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)
    requests: int = 0


class LocalModel:
    def __init__(self):
        self.app = FastAPI()
        self.cases = {}
        self.app.post("/v1/chat/completions")(self.completions)

    def case(self, mode):
        key = "dc-" + uuid4().hex
        case = self.cases[key] = ModelCase(mode)
        return key, case

    async def completions(self, request: Request):
        body = await request.json()
        content = next(
            (m["content"] for m in reversed(body["messages"]) if m["role"] == "user"), ""
        )
        case = self.cases.get(content)
        if case is None:
            # UI smoke uses readable prompts; "慢速" selects a controllable long stream.
            case = self.cases[content] = ModelCase("partial" if "慢速" in content else "normal")
        case.requests += 1

        def chunk(delta, finish=None):
            return (
                "data: "
                + json.dumps(
                    {
                        "id": "dc",
                        "object": "chat.completion.chunk",
                        "model": body["model"],
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                    },
                    ensure_ascii=False,
                )
                + "\n\n"
            )

        async def events():
            try:
                case.entered.set()
                yield ": local stream ready\n\n"
                if case.mode == "before":
                    await case.release.wait()
                if case.mode == "tool":
                    yield chunk(
                        {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "dc-tool",
                                    "type": "function",
                                    "function": {
                                        "name": "calculator",
                                        "arguments": '{"expression":"2+3"}',
                                    },
                                }
                            ]
                        }
                    )
                else:
                    yield chunk({"content": "隔离测试回答。"})
                    if case.mode == "partial":
                        await case.release.wait()
                yield chunk({}, "stop")
                yield "data: [DONE]\n\n"
            finally:
                case.closed.set()

        return StreamingResponse(events(), media_type="text/event-stream")


async def wait_until(predicate):
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(0.01)


async def read_until(response, marker):
    async with asyncio.timeout(10):
        async for line in response.aiter_lines():
            if marker in line:
                return line
    raise AssertionError(f"stream ended without {marker}")


async def open_stream(client, kind, session_id, content, headers):
    path = (
        f"/api/v1/chat/sessions/{session_id}/messages/stream"
        if kind == "chat"
        else "/api/v1/agent/chat/stream"
    )
    body = {"content": content}
    if kind == "agent":
        body["session_id"] = session_id
    response = await client.send(
        client.build_request("POST", path, json=body, headers=headers), stream=True
    )
    if response.status_code != 200:
        payload = (await response.aread()).decode("utf-8", errors="replace")
        raise AssertionError(f"{kind} returned HTTP {response.status_code}: {payload}")
    return response


def http_client(url):
    return httpx.AsyncClient(base_url=url, timeout=10, trust_env=False)
