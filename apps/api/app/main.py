from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import health, inspect, jobs, stateless
from app.services.job_manager import JobManager, sweep_expired_batches


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    if not hasattr(app.state, "job_manager"):
        app.state.job_manager = JobManager(settings)

    stop_event = asyncio.Event()

    async def _ttl_sweeper_loop() -> None:
        while not stop_event.is_set():
            try:
                sweep_expired_batches(settings, app.state.job_manager)
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=60.0)
            except TimeoutError:
                continue

    sweeper_task = asyncio.create_task(_ttl_sweeper_loop())
    try:
        yield
    finally:
        stop_event.set()
        sweeper_task.cancel()
        try:
            await sweeper_task
        except asyncio.CancelledError:
            pass


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="DocForge Office Engine",
        version="0.1.0",
        lifespan=lifespan,
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["Content-Disposition", "X-Docforge-Meta"],
        )

    app.state.job_manager = JobManager(settings)

    app.include_router(health.router, prefix="/api/engine")
    app.include_router(inspect.router, prefix="/api/engine")
    app.include_router(jobs.router, prefix="/api/engine")
    app.include_router(stateless.router, prefix="/api/engine")
    return app


app = create_app()
