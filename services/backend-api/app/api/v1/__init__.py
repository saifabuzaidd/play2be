"""The /api/v1 surface: auth, school, quest, telemetry, student and super-admin plus public catalog endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.routes.platform import router as platform_router
from app.api.v1.insights import router as insights_router
from app.api.v1.ops import admin_router, student_router, telemetry_router
from app.api.v1.public import public_router
from app.api.v1.quest import router as quest_router

v1_router = APIRouter()
# platform_router already carries /auth, /school, /student (login, telemetry, lab check-in) and /super-admin.
v1_router.include_router(platform_router)
v1_router.include_router(quest_router)
v1_router.include_router(student_router)
v1_router.include_router(telemetry_router)
v1_router.include_router(admin_router)
v1_router.include_router(public_router)
v1_router.include_router(insights_router)
