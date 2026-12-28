"""
AI Supply Chain Digital Twin — FastAPI Application

Lifespan:
  startup  → check DB / Redis / RabbitMQ connections
  shutdown → gracefully disconnect all infrastructure

Health endpoint returns real probe results for every dependency.
"""

from __future__ import annotations

import logging
import re
import sys
import uuid
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import analytics as analytics_router
from app.api.v1 import auth as auth_router
from app.api.v1.auth import require_authenticated_role
from app.api.v1 import events as events_router
from app.api.v1 import inventory as inventory_router
from app.api.v1 import orders as orders_router
from app.api.v1 import procurement as procurement_router
from app.api.v1 import reports as reports_router
from app.api.v1 import shipments as shipments_router
from app.api.v1 import simulate as simulate_router
from app.api.v1 import suppliers as suppliers_router
from app.api.v1 import workflows as workflows_router
from app.core.config import settings

# ── Logging setup ────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(message)s",
    stream=sys.stdout,
    level=logging.INFO,
)

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.dev.set_exc_info,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.JSONRenderer()
        if settings.ENVIRONMENT == "production"
        else structlog.dev.ConsoleRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger()


# ── Dependency health probes ─────────────────────────────────────────────────

_IS_PRODUCTION = settings.ENVIRONMENT.lower() == "production"
# Any localhost port is convenient in development but must not be trusted in production.
_LOCAL_ORIGIN_REGEX = None if _IS_PRODUCTION else r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$"


def _probe_error(name: str, exc: Exception) -> str:
    """Health is unauthenticated, so production responses carry no connection details."""
    logger.warning("Dependency probe failed", dependency=name, error=str(exc))
    return "error" if _IS_PRODUCTION else f"error: {exc}"


def _origin_allowed(origin: str) -> bool:
    return origin in settings.ALLOWED_ORIGINS or bool(
        _LOCAL_ORIGIN_REGEX and re.fullmatch(_LOCAL_ORIGIN_REGEX, origin)
    )

async def _probe_db() -> str:
    """Return 'connected' or an error string."""
    try:
        from app.core.database import engine
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return "connected"
    except Exception as exc:  # noqa: BLE001
        return _probe_error("db", exc)


async def _probe_redis() -> str:
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
        await r.ping()
        await r.aclose()
        return "connected"
    except Exception as exc:  # noqa: BLE001
        return _probe_error("redis", exc)


async def _probe_rabbitmq() -> str:
    try:
        import aio_pika
        conn = await aio_pika.connect(settings.RABBITMQ_URL, timeout=3)
        await conn.close()
        return "connected"
    except Exception as exc:  # noqa: BLE001
        return _probe_error("rabbitmq", exc)


async def _seed_demo_data() -> None:
    try:
        from app.core.database import AsyncSessionLocal
        from scripts.seed_rich import seed_all

        async with AsyncSessionLocal() as session:
            added = await seed_all(session)
            await session.commit()
        logger.info("Demo data checked", rows_added=added)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not seed demo data", error=str(exc))


# ── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting AI Supply Chain Digital Twin", version=settings.APP_VERSION)

    # Probe all dependencies at startup (non-blocking — just log)
    db_status = await _probe_db()
    redis_status = await _probe_redis()
    mq_status = await _probe_rabbitmq()

    logger.info(
        "Infrastructure probes complete",
        db=db_status,
        redis=redis_status,
        rabbitmq=mq_status,
    )

    # Development convenience: add the demo records the UI offers if they are missing
    if db_status == "connected" and settings.ENVIRONMENT.lower() == "development":
        await _seed_demo_data()

    # Initialize shared RabbitMQ publisher (with graceful offline fallback)
    try:
        from app.core.rabbitmq import connect_rabbitmq
        await connect_rabbitmq()
    except Exception as exc:  # noqa: BLE001
        logger.warning("RabbitMQ publisher connection failed at startup (offline mode)", error=str(exc))

    yield

    try:
        from app.core.rabbitmq import disconnect_rabbitmq
        await disconnect_rabbitmq()
    except Exception as exc:  # noqa: BLE001
        logger.warning("RabbitMQ publisher disconnection error at shutdown", error=str(exc))

    logger.info("Shutting down AI Supply Chain Digital Twin")


# ── FastAPI application ───────────────────────────────────────────────────────

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Autonomous multi-agent supply chain digital twin with 18 AI agents.",
    version=settings.APP_VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json" if settings.is_docs_enabled else None,
    docs_url=f"{settings.API_V1_STR}/docs" if settings.is_docs_enabled else None,
    redoc_url=f"{settings.API_V1_STR}/redoc" if settings.is_docs_enabled else None,
    lifespan=lifespan,
)

# CORS — strictly validate origins when credentials are enabled
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_LOCAL_ORIGIN_REGEX,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if settings.ENVIRONMENT.lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    error_id = str(uuid.uuid4())
    logger.error("Unhandled server error", path=request.url.path, error=str(exc), error_id=error_id, exc_info=True)
    if settings.ENVIRONMENT.lower() == "production":
        error_msg = f"An internal server error occurred. Reference ID: {error_id}"
    else:
        error_msg = str(exc)
        # Sanitize sensitive database credentials/connection strings if present
        if "postgresql" in error_msg.lower() or "password" in error_msg.lower():
            error_msg = "Database communication error"

    # This handler runs outside CORSMiddleware, so trusted origins need the headers here.
    headers = {}
    origin = request.headers.get("origin")
    if origin and _origin_allowed(origin):
        headers = {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
        }

    return JSONResponse(
        status_code=500,
        content={"detail": error_msg, "error_id": error_id},
        headers=headers,
    )

# ── Register routers ─────────────────────────────────────────────────────────

_AUTH_DEPS = [Depends(require_authenticated_role("admin", "operator", "analyst", "viewer"))]

app.include_router(auth_router.router,       prefix=settings.API_V1_STR)
app.include_router(workflows_router.router,  prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(orders_router.router,     prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(shipments_router.router,  prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(procurement_router.router,prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(reports_router.router,    prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(analytics_router.router,  prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(inventory_router.router,  prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(suppliers_router.router,  prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(events_router.router,     prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)
app.include_router(simulate_router.router,   prefix=settings.API_V1_STR, dependencies=_AUTH_DEPS)


# ── Health endpoint ───────────────────────────────────────────────────────────

@app.get("/health", tags=["health"])
@app.get("/api/v1/health", tags=["health"])
async def health_check() -> dict[str, Any]:
    """
    Real dependency health probe — checks DB, Redis, and RabbitMQ.
    Returns 200 even if dependencies are degraded (so orchestrators don't
    restart the app on startup race conditions), but each status field
    clearly signals health.
    """
    db_status = await _probe_db()
    redis_status = await _probe_redis()
    mq_status = await _probe_rabbitmq()

    all_healthy = all(
        s == "connected" for s in [db_status, redis_status, mq_status]
    )

    logger.info(
        "Health check",
        db=db_status,
        redis=redis_status,
        rabbitmq=mq_status,
    )

    return {
        "status": "ok",
        "system_status": "ok" if all_healthy else "degraded",
        "version": settings.APP_VERSION,
        "project": settings.PROJECT_NAME,
        "dependencies": {
            "db": db_status,
            "redis": redis_status,
            "rabbitmq": mq_status,
        },
    }


@app.get("/", tags=["root"])
async def root() -> dict[str, str]:
    return {
        "message": "Welcome to the AI Supply Chain Digital Twin API"
    }

