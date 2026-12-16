"""FastAPI entrypoint: `uv run uvicorn app.main:app --reload`."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import router
from app.auth import router as auth_router
from app.config import get_settings
from app.db import ping_db

app = FastAPI(title="What Is Going On API")
if get_settings().fake_providers:
    logging.getLogger(__name__).warning(
        "FAKE_PROVIDERS=1: using deterministic fake embedder/answer model "
        "(dev only — never enable in production)"
    )
if not get_settings().google_configured:
    logging.getLogger(__name__).info("Google sign-in not configured; guest-only mode")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(auth_router)


@app.get("/health")
def health() -> JSONResponse:
    """Readiness probe: 200 only when the database answers."""
    if ping_db():
        return JSONResponse(content={"status": "ok", "db": "ok"})
    return JSONResponse(
        status_code=503,
        content={"status": "error", "db": "unavailable"},
    )
