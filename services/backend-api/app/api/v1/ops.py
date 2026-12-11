"""Student-facing quest list, school-scoped telemetry and operator (super-admin) configuration under /api/v1."""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.routes.platform import _map_error, super_admin_session
from app.api.v1.deps import staff_context, student_context
from app.services import ai_engine
from app.services import config_store, quest_service
from app.services.storage import get_storage

student_router = APIRouter(prefix="/student", tags=["student quests"])
telemetry_router = APIRouter(prefix="/telemetry", tags=["telemetry"])
admin_router = APIRouter(prefix="/super-admin", tags=["super-admin config"])


@student_router.get("/quests")
def my_quests(ctx=Depends(student_context)) -> dict[str, Any]:
    _, student = ctx
    return quest_service.student_quests(str(student["student_uuid"]))


@student_router.get("/quests/{quest_id}")
def my_quest(quest_id: str, ctx=Depends(student_context)) -> dict[str, Any]:
    _, student = ctx
    listing = quest_service.student_quests(str(student["student_uuid"]))
    for entry in listing["quests"]:
        if entry["quest_id"] == quest_id:
            return entry
    raise HTTPException(status_code=404, detail="quest not assigned to this student")


@telemetry_router.get("/recent")
def recent(limit: int = Query(50, ge=1, le=500), student_uuid: str | None = None, ctx=Depends(staff_context)) -> dict[str, Any]:
    _, school_id = ctx
    return {"events": get_storage().recent_events_for_school(school_id, limit, student_uuid)}


class PlanUpdate(BaseModel):
    name_ar: str | None = Field(default=None, min_length=2, max_length=80)
    price_egp_monthly: float | None = Field(default=None, ge=0)
    max_classrooms: int | None = Field(default=None, ge=1)
    max_students: int | None = Field(default=None, ge=1)
    monthly_ai_quests: int | None = Field(default=None, ge=0)
    max_concurrent_labs: int | None = Field(default=None, ge=0)
    custom_audio_enabled: bool | None = None
    is_active: bool | None = None


class WorldStatus(BaseModel):
    status: str = Field(pattern="^(active|coming_soon|disabled)$")


class AiMode(BaseModel):
    mode: str = Field(pattern="^(HYBRID_AUTO|LOCAL_ONLY|ZERO_AI_EMERGENCY)$")


class ProviderUpdate(BaseModel):
    is_enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=100)
    max_concurrency: int | None = Field(default=None, ge=1, le=64)
    monthly_usd_cap: float | None = Field(default=None, ge=0)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, min_length=1, max_length=300)
    timeout_sec: float | None = Field(default=None, gt=0, le=600)


@admin_router.get("/plans")
def admin_plans(_s=Depends(super_admin_session)) -> dict[str, Any]:
    return {"plans": config_store.list_plans(get_storage(), active_only=False)}


@admin_router.patch("/plans/{plan_id}")
def admin_update_plan(plan_id: str, body: PlanUpdate, _s=Depends(super_admin_session)) -> dict[str, Any]:
    fields = {k: (int(v) if isinstance(v, bool) else v) for k, v in body.model_dump().items() if v is not None}
    try:
        return {"plan": config_store.update_plan(get_storage(), plan_id, fields)}
    except Exception as exc:
        raise _map_error(exc) from exc


@admin_router.get("/worlds")
def admin_worlds(_s=Depends(super_admin_session)) -> dict[str, Any]:
    return {"worlds": config_store.list_worlds(get_storage())}


@admin_router.patch("/worlds/{world_id}")
def admin_world_status(world_id: str, body: WorldStatus, _s=Depends(super_admin_session)) -> dict[str, Any]:
    try:
        return {"world": config_store.set_world_status(get_storage(), world_id, body.status)}
    except Exception as exc:
        raise _map_error(exc) from exc


@admin_router.get("/ai/mode")
def admin_get_ai_mode(_s=Depends(super_admin_session)) -> dict[str, str]:
    return {"mode": config_store.get_ai_mode(get_storage())}


@admin_router.put("/ai/mode")
def admin_set_ai_mode(body: AiMode, _s=Depends(super_admin_session)) -> dict[str, str]:
    return {"mode": config_store.set_ai_mode(get_storage(), body.mode)}


@admin_router.get("/ai/providers")
def admin_providers(_s=Depends(super_admin_session)) -> dict[str, Any]:
    storage = get_storage()
    providers = storage._all("SELECT * FROM ai_provider_config ORDER BY priority, provider_id")
    pricing = storage._all("SELECT * FROM ai_model_pricing ORDER BY provider_id, model")
    for row in providers:
        row.pop("api_key", None)
    return {"providers": providers, "pricing": pricing}


@admin_router.patch("/ai/providers/{provider_id}")
def admin_update_provider(provider_id: str, body: ProviderUpdate, _s=Depends(super_admin_session)) -> dict[str, Any]:
    storage = get_storage()
    if storage._one("SELECT provider_id FROM ai_provider_config WHERE provider_id = ?", (provider_id,)) is None:
        raise HTTPException(status_code=404, detail="provider not found")
    changes = {k: (int(v) if isinstance(v, bool) else v) for k, v in body.model_dump().items() if v is not None}
    if changes:
        assignments = ", ".join(f"{column} = ?" for column in changes)
        with storage._tx() as conn:
            conn.execute(
                f"UPDATE ai_provider_config SET {assignments}, updated_at = ? WHERE provider_id = ?",
                (*changes.values(), time.time(), provider_id),
            )
    return {"provider": storage._one("SELECT * FROM ai_provider_config WHERE provider_id = ?", (provider_id,))}


@admin_router.get("/ai/usage")
def admin_ai_usage(limit: int = Query(100, ge=1, le=1000), school_id: str | None = None, _s=Depends(super_admin_session)) -> dict[str, Any]:
    storage = get_storage()
    if school_id:
        rows = storage._all("SELECT * FROM ai_usage_ledger WHERE school_id = ? ORDER BY id DESC LIMIT ?", (school_id, limit))
    else:
        rows = storage._all("SELECT * FROM ai_usage_ledger ORDER BY id DESC LIMIT ?", (limit,))
    totals = storage._all(
        "SELECT month_key, provider_id, COUNT(*) AS requests, SUM(usd_cost) AS usd_cost FROM ai_usage_ledger "
        "GROUP BY month_key, provider_id ORDER BY month_key DESC"
    )
    return {"entries": rows, "totals": totals}


class PricingUpdate(BaseModel):
    provider_id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    usd_per_1m_input: float = Field(ge=0)
    usd_per_1m_output: float = Field(ge=0)


@admin_router.put("/ai/pricing")
def admin_set_pricing(body: PricingUpdate, _s=Depends(super_admin_session)) -> dict[str, Any]:
    storage = get_storage()
    if storage._one("SELECT provider_id FROM ai_provider_config WHERE provider_id = ?", (body.provider_id,)) is None:
        raise HTTPException(status_code=404, detail="provider not found")
    with storage._tx() as conn:
        conn.execute("DELETE FROM ai_model_pricing WHERE provider_id = ? AND model = ?", (body.provider_id, body.model))
        conn.execute("INSERT INTO ai_model_pricing(provider_id,model,usd_per_1m_input,usd_per_1m_output) VALUES(?,?,?,?)",
                     (body.provider_id, body.model, body.usd_per_1m_input, body.usd_per_1m_output))
    return {"pricing": storage._one("SELECT * FROM ai_model_pricing WHERE provider_id = ? AND model = ?", (body.provider_id, body.model))}


@admin_router.post("/ai/providers/{provider_id}/test")
def admin_test_provider(provider_id: str, _s=Depends(super_admin_session)) -> dict[str, Any]:
    """Live health probe: one tiny JSON request straight to the provider (bypasses the breaker, recorded in the ledger)."""
    import time as _time
    storage = get_storage()
    provider = storage._one("SELECT * FROM ai_provider_config WHERE provider_id = ?", (provider_id,))
    if provider is None:
        raise HTTPException(status_code=404, detail="provider not found")
    router_ = ai_engine.get_router(storage)
    started = _time.monotonic()
    try:
        _doc, tin, tout = ai_engine.run_sync(router_._call(provider, 'أخرج كائن JSON فيه المفتاح ok بقيمة true فقط.', 0.0), timeout=provider["timeout_sec"] + 10)
    except Exception as exc:  # health probe reports any failure to the operator instead of raising
        ms = int((_time.monotonic() - started) * 1000)
        with storage._tx() as conn:
            conn.execute("INSERT INTO ai_usage_ledger(created_at,month_key,provider_id,model,school_id,request_kind,status,latency_ms,error_message) VALUES(?,?,?,?,?,?,?,?,?)",
                         (_time.time(), _time.strftime("%Y-%m", _time.gmtime()), provider_id, provider["model"], None, "health_test", "error", ms, str(exc)[:300]))
        return {"provider_id": provider_id, "healthy": False, "latency_ms": ms, "error": f"{exc.__class__.__name__}: {exc}"[:300]}
    ms = int((_time.monotonic() - started) * 1000)
    price = router_.pricing(provider_id, provider["model"])
    with storage._tx() as conn:
        conn.execute("INSERT INTO ai_usage_ledger(created_at,month_key,provider_id,model,school_id,request_kind,status,input_tokens,output_tokens,usd_cost,latency_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (_time.time(), _time.strftime("%Y-%m", _time.gmtime()), provider_id, provider["model"], None, "health_test", "ok", tin, tout, router_._cost(price, tin, tout), ms))
    return {"provider_id": provider_id, "healthy": True, "latency_ms": ms, "error": None}
