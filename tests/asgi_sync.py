"""A synchronous httpx transport over an ASGI app.

httpx 0.28 ships only an async ASGITransport, while the acceptance criteria are
written as plain synchronous pytest functions. This adapter runs each request
on a dedicated event loop, so the suite still exercises the real ASGI stack
(routing, dependencies, auth, exception handlers, file responses) rather than
calling the app in-process and skipping HTTP semantics.
"""

from __future__ import annotations

import asyncio

import httpx


class SyncASGITransport(httpx.BaseTransport):
    def __init__(self, app, raise_app_exceptions: bool = True) -> None:
        self.app = app
        self.raise_app_exceptions = raise_app_exceptions
        self._loop = asyncio.new_event_loop()
        self._transport = httpx.ASGITransport(
            app=app, raise_app_exceptions=raise_app_exceptions
        )

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._loop.run_until_complete(
            self._transport.handle_async_request(request)
        )
        body = self._loop.run_until_complete(response.aread())
        httpx.Response(200, request=request)
        return httpx.Response(
            status_code=response.status_code,
            headers=response.headers,
            content=body,
            request=request,
        )

    def close(self) -> None:
        if not self._loop.is_closed():
            self._loop.run_until_complete(self._transport.aclose())
            self._loop.close()
