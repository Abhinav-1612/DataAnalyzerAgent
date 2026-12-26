"""Bound request bodies before multipart parsing and JSON validation."""

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings


class RequestLimits:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        upload = scope["path"] == "/api/datasets/upload"
        limit = 1024 * 1024 + (settings.max_upload_size_bytes if upload else 0)
        length = Headers(scope=scope).get("content-length")
        if length and length.isdecimal() and (len(length) > 12 or int(length) > limit):
            await JSONResponse({"detail": "Request body exceeds the configured limit."}, status_code=413)(scope, receive, send)
            return

        size = 0

        async def capped_receive():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                raise HTTPException(413, "Request body exceeds the configured limit.")
            return message

        await self.app(scope, capped_receive, send)
