"""
Request IDs, log formatting, /metrics, /ready and optional Sentry.

Privacy rule: nothing here ever records a student's words, the model's
reply or document text. Logs carry fixed event names and ids; JSON logs drop
the formatted message and the arguments altogether. Sentry gets no request
bodies, no message text and no exception messages.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from hmac import compare_digest

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.core import metrics

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def clean_request_id(value: str | None) -> str:
    """Keep a caller's id only if it is short and made of safe characters; otherwise make a new one."""

    if value and _SAFE_ID.match(value):
        return value

    return uuid.uuid4().hex


class RequestIdMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so streamed chat replies are not buffered. Also counts requests."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = None

        for name, value in scope.get("headers", []):
            if name == b"x-request-id":
                incoming = value.decode("latin-1")
                break

        request_id = clean_request_id(incoming)
        token = request_id_var.set(request_id)
        started = time.monotonic()
        status = {"code": 500}

        async def send_with_id(message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}

            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            route = scope.get("route")
            template = getattr(route, "path", None) or "unmatched"
            metrics.inc("cie_http_requests_total", method=scope["method"], route=template, status=str(status["code"]))
            metrics.observe("cie_http_request_seconds", time.monotonic() - started, route=template)
            request_id_var.reset(token)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: timestamp, level, logger, request_id, event. Never the formatted message."""

    def format(self, record: logging.LogRecord) -> str:
        template = record.msg if isinstance(record.msg, str) else type(record.msg).__name__
        data = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
            "event": getattr(record, "event", None) or template[:120],
        }

        if record.exc_info and record.exc_info[0] is not None:
            data["exc_type"] = record.exc_info[0].__name__

        return json.dumps(data)


def configure_logging() -> None:
    """Text logs by default; CIE_LOG_FORMAT=json for structured ones. Every record gets the request id."""

    json_mode = os.getenv("CIE_LOG_FORMAT", "text").lower() == "json"
    logging.basicConfig(level=logging.INFO)
    formatter = (
        JsonFormatter()
        if json_mode
        else logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s")
    )

    for handler in logging.getLogger().handlers:
        handler.setFormatter(formatter)

        if not any(isinstance(f, RequestIdFilter) for f in handler.filters):
            handler.addFilter(RequestIdFilter())


# ---- /metrics and /ready -------------------------------------------------

router = APIRouter()


def _metrics_allowed(request: Request) -> bool:
    """A token from CIE_METRICS_TOKEN if set; otherwise only direct localhost callers (no proxy headers)."""

    token = os.getenv("CIE_METRICS_TOKEN", "")

    if token:
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        return bool(given) and compare_digest(given, token)

    forwarded = request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip")
    host = request.client.host if request.client else ""
    return not forwarded and host in ("127.0.0.1", "::1")


async def queue_depth() -> float | None:
    try:
        from sqlalchemy import text

        from app.core.database import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            return float((await db.execute(text("SELECT count(*) FROM jobs WHERE status = 'queued'"))).scalar_one())
    except Exception:
        return None


@router.get("/metrics", include_in_schema=False)
async def metrics_endpoint(request: Request):
    if not _metrics_allowed(request):
        return JSONResponse({"detail": "Not found."}, status_code=404)

    depth = await queue_depth()
    gauges = {"cie_jobs_queued": depth} if depth is not None else {}
    return PlainTextResponse(metrics.render(gauges), media_type="text/plain; version=0.0.4")


async def check_db() -> bool:
    try:
        import asyncio

        from sqlalchemy import text

        from app.core.database import AsyncSessionLocal

        async def ping() -> None:
            async with AsyncSessionLocal() as db:
                await db.execute(text("SELECT 1"))

        await asyncio.wait_for(ping(), timeout=2.0)
        return True
    except Exception:
        return False


async def check_model() -> bool:
    try:
        from app.core.llm import VLLM_BASE_URL

        async with httpx.AsyncClient(timeout=2.0) as client:
            return (await client.get(f"{VLLM_BASE_URL}/health")).status_code == 200
    except Exception:
        return False


@router.get("/ready")
async def ready():
    """Readiness: the database and the model server both answer quickly. 503 names the part that failed."""

    parts = {"database": await check_db(), "model": await check_model()}
    failed = [name for name, ok in parts.items() if not ok]

    if failed:
        return JSONResponse({"status": "not ready", "failed": failed, "checks": parts}, status_code=503)

    return {"status": "ready", "checks": parts}


# ---- Sentry (optional) ---------------------------------------------------

def scrub_event(event: dict, hint: dict | None = None) -> dict:
    """Sentry before_send: keep where and what kind of error, drop anything a person wrote or the model said."""

    event.pop("request", None)
    event.pop("breadcrumbs", None)
    event.pop("logentry", None)
    event.pop("message", None)
    event.pop("extra", None)
    event.pop("user", None)

    for exc in (event.get("exception") or {}).get("values", []) or []:
        exc["value"] = ""

        for frame in (exc.get("stacktrace") or {}).get("frames", []) or []:
            frame.pop("vars", None)
            frame.pop("context_line", None)
            frame.pop("pre_context", None)
            frame.pop("post_context", None)

    return event


def init_sentry() -> bool:
    """Start Sentry only when CIE_SENTRY_DSN is set and sentry-sdk is installed."""

    dsn = os.getenv("CIE_SENTRY_DSN", "")

    if not dsn:
        return False

    try:
        import sentry_sdk
    except ImportError:
        logging.getLogger(__name__).warning("CIE_SENTRY_DSN is set but sentry-sdk is not installed; skipping")
        return False

    sentry_sdk.init(
        dsn=dsn,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        before_send=scrub_event,
        traces_sample_rate=0.0,
    )
    return True
