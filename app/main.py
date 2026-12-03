"""App entry point: `from app.main import app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.health import router as health_router
from app.api.tasks import router as tasks_router
from app.db.migrations import run_migrations
from app.db.session import engine


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Run the database migrations once when the app starts."""
    run_migrations(engine)
    yield


def create_app() -> FastAPI:
    """Build the FastAPI object with debug off, routes and error handlers."""
    application = FastAPI(title="Forge Tasks", debug=False, lifespan=lifespan)
    application.include_router(health_router)
    application.include_router(tasks_router)
    register_error_handlers(application)
    return application


app = create_app()
