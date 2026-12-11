"""Play2Be backend: teacher portal host + quest authoring API (Gemini) + telemetry sink.

Gameplay never depends on this service in real time (option A): the Godot client fetches the
approved quest at startup / safe transitions and uploads buffered telemetry after a quest.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes.platform import get_platform_service
from app.api.v1 import v1_router
from app.api.v1.public import API_VERSION as V1_VERSION, version_router
from app.core.config import get_settings
from app.services.quest_service import seed_from_directory
from app.services.storage import get_storage

log = logging.getLogger("play2be")
API_VERSION = V1_VERSION


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage = get_storage()
    # Creates additive identity tables and persists strong first-start secrets in backend .env.
    get_platform_service()
    settings = get_settings()
    seed_dir = settings.sample_quest_path.parent / "seed_quests"
    if not storage.list_quests() and seed_dir.is_dir():
        summary = seed_from_directory(seed_dir, storage)
        log.info("seeded %d quest(s), rejected %d", len(summary["imported"]), len(summary["rejected"]))
    log.info("Play2Be API ready (db=%s, gemini=%s)", storage.db_path, "on" if settings.gemini_enabled else "off")
    yield


app = FastAPI(
    title="Play2Be Backend API",
    version=API_VERSION,
    description="Teacher-approved quest authoring (Gemini), activation, telemetry and talent map.",
    lifespan=lifespan,
)
_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_settings.cors_origins),
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)

# Everything functional lives under /api/v1 and requires a bearer session (except login, signup, plans, worlds,
# version and client-download). The former unauthenticated /api/{quests,school,teachers,classrooms,students,
# telemetry,platform} routes are intentionally no longer mounted and answer 404.
app.include_router(v1_router, prefix="/api/v1")
app.include_router(version_router, prefix="/api")


def _health() -> dict[str, Any]:
    settings = get_settings()
    storage = get_storage()
    return {
        "status": "ok",
        "version": API_VERSION,
        "gemini_configured": settings.gemini_enabled,
        "model": settings.gemini_model,
        "active_quest": storage.get_active_pointer(),
        "counts": {
            "classrooms": len(storage.classrooms()),
            "students": len(storage.roster()),
            "quests": len(storage.list_quests()),
        },
    }


@app.get("/api/health", tags=["health"])
def api_health() -> dict[str, Any]:
    return _health()


@app.get("/health", tags=["health"], include_in_schema=False)
def legacy_health() -> dict[str, Any]:
    return _health()


# Teacher portal at GET / (mounted last so /api/* routes win).
if _settings.dashboard_dir.is_dir():
    app.mount("/", StaticFiles(directory=str(_settings.dashboard_dir), html=True), name="dashboard")
