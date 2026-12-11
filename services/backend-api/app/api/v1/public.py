"""Unauthenticated catalog endpoints: version, subscription plans, worlds, client download."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

from app.core.config import REPO_ROOT
from app.services import config_store
from app.services.storage import get_storage

API_VERSION = "2.2.0"
CLIENT_ZIP = REPO_ROOT / "dist" / "client" / "Play2Be_Client_Win64.zip"

version_router = APIRouter(tags=["meta"])
public_router = APIRouter(tags=["catalog"])


@version_router.get("/version")
def api_version() -> dict[str, Any]:
    return {"name": "Play2Be", "api_version": API_VERSION, "api_prefix": "/api/v1"}


@public_router.get("/plans")
def plans() -> dict[str, Any]:
    return {"plans": config_store.list_plans(get_storage())}


@public_router.get("/worlds")
def worlds() -> dict[str, Any]:
    return {"worlds": config_store.list_worlds(get_storage())}


@public_router.get("/client-download")
def client_download():
    if CLIENT_ZIP.is_file():
        return FileResponse(str(CLIENT_ZIP), media_type="application/zip", filename=CLIENT_ZIP.name)
    return JSONResponse(
        status_code=200,
        content={
            "available": False,
            "file": CLIENT_ZIP.name,
            "message": "The Windows client package has not been published yet.",
            "message_ar": "نسخة ويندوز من اللعبة لم تُنشر بعد. تواصل مع إدارة المنصة.",
        },
    )
