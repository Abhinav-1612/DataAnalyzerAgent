"""FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.health import router as health_router
from app.api.auth import router as auth_router
from app.api.datasets import router as datasets_router
from app.api.cleaning import router as cleaning_router
from app.api.semantic import router as semantic_router
from app.api.ai import router as ai_router
from app.api.workflows import router as workflows_router
from app.api.analytics import router as analytics_router
from app.api.analytics import history_router as analytics_history_router
from app.config import settings
from app.core.request_limits import RequestLimits
from app.database.init_db import initialize_database
from app.utils.logging import configure_logging

configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title=settings.application_name,
    description="A workspace for trusted, evidence-based data analytics.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(RequestLimits)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(health_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(datasets_router, prefix="/api")
app.include_router(cleaning_router, prefix="/api")
app.include_router(semantic_router, prefix="/api")
app.include_router(ai_router, prefix="/api")
app.include_router(workflows_router, prefix="/api")
app.include_router(analytics_router, prefix="/api")
app.include_router(analytics_history_router, prefix="/api")


@app.exception_handler(RequestValidationError)
async def safe_validation_errors(_: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": [
        {key: item[key] for key in ("loc", "type", "msg")} for item in error.errors()
    ]})
