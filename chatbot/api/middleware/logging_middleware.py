"""Request logging middleware — injects request_id and logs start/end."""

from __future__ import annotations

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

log = logging.getLogger(__name__)


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = str(uuid.uuid4())[:8]
        request.state.request_id = request_id
        start = time.monotonic()

        log.info(f"[{request_id}] {request.method} {request.url.path}")

        try:
            response = await call_next(request)
            latency_ms = int((time.monotonic() - start) * 1000)
            log.info(f"[{request_id}] {response.status_code} {latency_ms}ms")
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception as e:
            latency_ms = int((time.monotonic() - start) * 1000)
            log.error(f"[{request_id}] ERROR {latency_ms}ms: {e}")
            raise
