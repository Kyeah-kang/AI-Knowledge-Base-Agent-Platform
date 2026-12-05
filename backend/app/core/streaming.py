"""Streaming responses that explicitly close their owned async body iterator."""

import asyncio

import anyio
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send


class ClosingStreamingResponse(StreamingResponse):
    async def stream_response(self, send: Send) -> None:
        # Starlette's disconnect task group uses level cancellation. A DB driver
        # interrupted by it can be cancelled again while invalidating a connection.
        # Own a native task so disconnect is delivered once, then join all cleanup
        # before FastAPI exits its yield dependencies.
        task = asyncio.create_task(super().stream_response(send))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # A deadline or explicit cancellation may already be unwinding this
            # task. A second cancel would interrupt its terminal DB cleanup even
            # inside an AnyIO shield. Join that cleanup without cancelling again.
            if not task.cancelling():
                task.cancel()
            with anyio.CancelScope(shield=True):
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            raise

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            close = getattr(self.body_iterator, "aclose", None)
            if close is not None:
                with anyio.CancelScope(shield=True):
                    await close()
