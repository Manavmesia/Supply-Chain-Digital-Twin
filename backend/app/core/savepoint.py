from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession


@asynccontextmanager
async def savepoint(session):
    """
    Isolate an optional write: if it fails, only that write is rolled back and
    the session stays usable for the rest of the workflow.
    """
    if isinstance(session, AsyncSession):
        async with session.begin_nested():
            yield
    else:  # standby session used when PostgreSQL is offline
        yield
