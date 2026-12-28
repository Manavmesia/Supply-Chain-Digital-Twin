"""
RabbitMQ connection management — shared infrastructure for Phase 3.

Provides:
  - ``get_rabbitmq_publisher`` — FastAPI dependency that yields a connected
    EventPublisher and disconnects on teardown.
  - ``BaseConsumer`` — async base class for agent event consumers.
  - ``connect_rabbitmq`` / ``disconnect_rabbitmq`` — app lifespan helpers.
"""

from __future__ import annotations


import structlog

from app.core.config import settings
from app.events.publisher import EventPublisher

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Module-level publisher singleton (owned by the FastAPI lifespan)
# ---------------------------------------------------------------------------

_publisher: EventPublisher | None = None


async def connect_rabbitmq() -> None:
    """Connect the module-level publisher.  Called from app lifespan startup."""
    global _publisher  # noqa: PLW0603
    _publisher = EventPublisher(rabbitmq_url=settings.RABBITMQ_URL)
    await _publisher.connect()
    logger.info("RabbitMQ publisher connected")


async def disconnect_rabbitmq() -> None:
    """Disconnect the module-level publisher.  Called from app lifespan shutdown."""
    global _publisher  # noqa: PLW0603
    if _publisher is not None:
        await _publisher.disconnect()
        _publisher = None
        logger.info("RabbitMQ publisher disconnected")


async def get_rabbitmq_publisher() -> EventPublisher:
    """FastAPI dependency — returns the shared connected publisher.

    Usage::

        @router.post("/orders")
        async def create_order(publisher: EventPublisher = Depends(get_rabbitmq_publisher)):
            await publisher.publish(event_type="OrderCreated", ...)
    """
    if _publisher is None:
        raise RuntimeError(
            "RabbitMQ publisher is not connected. "
            "Ensure connect_rabbitmq() is called during application startup."
        )
    return _publisher


# ---------------------------------------------------------------------------
# Base consumer — agents extend this to subscribe to events
# ---------------------------------------------------------------------------
