"""FastAPI application entrypoint with security headers, auth guard, and safe error handling."""

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

import app.models
from app.api.phase2_routes import router as phase2_router
from app.api.phase3_routes import router as phase3_router
from app.api.phase4_routes import router as phase4_router
from app.api.routes import router as api_v1_router
from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize logging and verify schema availability on startup."""
    configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)
    logger.info("RepoAnalytics API started (env=%s)", settings.app_env)
    yield


def create_app() -> FastAPI:
    """Create configured FastAPI application instance."""
    settings = get_settings()
    app = FastAPI(
        title="Software Repository Analytics & Predictive Maintenance Intelligence Platform",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_and_access_middleware(request: Request, call_next):
        cfg = get_settings()
        if cfg.api_access_key is not None and request.method in MUTATING_METHODS:
            expected = cfg.api_access_key.get_secret_value()
            provided = request.headers.get("X-API-Key", "")
            if expected and not hmac.compare_digest(provided, expected):
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"detail": "Missing or invalid X-API-Key header."},
                )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(SQLAlchemyError)
    async def sqlalchemy_exception_handler(_request: Request, exc: SQLAlchemyError):
        logger.exception("Database error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Database operation failed. Please retry."},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled server error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    app.include_router(api_v1_router)
    app.include_router(phase2_router)
    app.include_router(phase3_router)
    app.include_router(phase4_router)
    return app


app = create_app()
