"""Application factory."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import Settings, get_settings
from app.db import make_session_factory
from app.errors import install_handlers
from app.routers import admin, analytics, applications, assessments, auth, health
from app.services.runtime import ModelRuntime

LOGGER = logging.getLogger("cri.request")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    settings.check_secrets()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = FastAPI(
        title="CreditRisk Intelligence API",
        version=__version__,
        description=(
            "Credit-analysis backend. Estimates are produced by two classical models trained on a public "
            "competition dataset and are not validated for real lending decisions."
        ),
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.session_factory = make_session_factory(settings.database_url)
    app.state.runtime = ModelRuntime(settings.bundle_dir)
    install_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if not request.url.path.startswith("/api/v1/health"):
            # Method, path, status and timing only: never bodies, query values or tokens.
            LOGGER.info(
                "%s %s %s %.0fms request_id=%s",
                request.method,
                request.url.path,
                response.status_code,
                (time.perf_counter() - started) * 1000,
                request_id,
            )
        return response

    prefix = "/api/v1"
    for module in (auth, applications, assessments, analytics, admin, health):
        app.include_router(module.router, prefix=prefix)
    return app
