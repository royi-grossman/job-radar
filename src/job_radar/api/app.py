"""The FastAPI application: one engine on the API role, host and origin checks, JSON-only writes."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from job_radar.api.cursor import CursorError
from job_radar.api.routes import (
    companies,
    dashboard,
    events,
    jobs,
    labels,
    pipeline,
    profile,
    review,
    sources,
)
from job_radar.api.stream import EventHub
from job_radar.api.web import mount_web
from job_radar.companies.api import LogoIndex
from job_radar.db.api import AppUser, make_engine, require_current_schema
from job_radar.obs import api as obs
from job_radar.settings import ApiSettings

__all__ = ["create_app"]

log = logging.getLogger(__name__)

_WRITE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_FIRST_USER = select(AppUser.id).order_by(AppUser.id).limit(1)


class JsonOnlyWrites:
    """Refuses a write (POST, PUT, PATCH, DELETE) that is not sent as ``application/json``.

    A cross-site form cannot send that content type without a CORS preflight, so this stops
    forged form posts.
    """

    __slots__ = ("app",)

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in _WRITE_METHODS:
            headers = Headers(scope=scope)
            content_type = headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type != "application/json":
                response = JSONResponse({"detail": "send application/json"}, status_code=415)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app(settings: ApiSettings | None = None, *, warm_logos: bool = True) -> FastAPI:
    """Build the app. The engine and the Kafka reader start with it and stop at shutdown.

    With ``warm_logos`` the logo index is read on a background thread at startup.
    """
    settings = settings or ApiSettings.from_env()
    hub = EventHub(settings.events)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if warm_logos:
            logos.warm_in_background()
        engine = make_engine(settings.db_url)
        try:
            require_current_schema(engine)
            with engine.connect() as conn:
                user_id = conn.execute(_FIRST_USER).scalar_one_or_none()
            if user_id is None:
                raise RuntimeError("there is no app_user row; run the migrations")
            app.state.engine = engine
            app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
            app.state.user_id = int(user_id)
            app.state.hub = hub
            yield
        finally:
            hub.close()
            engine.dispose()
            obs.shutdown()

    app = FastAPI(title="Job radar API", version="1", lifespan=lifespan)
    app.state.hub = hub
    app.state.ping_seconds = settings.sse_ping_seconds
    app.state.logos = LogoIndex(settings.techmap_path)
    logos: LogoIndex = app.state.logos
    app.state.local_data_dir = settings.local_data_dir

    app.add_middleware(JsonOnlyWrites)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "PUT", "POST", "DELETE"],
        allow_headers=["content-type"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))

    @app.exception_handler(CursorError)
    async def bad_cursor(_: Request, exc: CursorError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    routers = (
        jobs.router,
        companies.router,
        dashboard.router,
        labels.router,
        sources.router,
        review.router,
        pipeline.router,
        profile.router,
        events.router,
    )
    for router in routers:
        app.include_router(router)
    # Last, so that it only answers what no API route did.
    mount_web(app, settings.web_dist)
    # Off unless an OTLP endpoint is set; then each request gets a span and a duration sample.
    obs.setup("api")
    obs.instrument_fastapi(app)
    return app
