"""DB-driven configuration: subscription plans, curriculum rules, world catalog and AI governance tables.

Every table is created with portable SQL (see ``app.core.db``) and seeded idempotently from versioned
files (``app/data/seed_config``, ``packages/curriculum``, ``packages/contracts/dlc_manifest.json``).
Seeding uses ``INSERT OR IGNORE`` so values later edited by the super-admin are never overwritten.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from app.core.config import REPO_ROOT, SERVICE_DIR, get_settings
from app.services.storage import ConflictError, Storage

SEED_CONFIG_DIR = SERVICE_DIR / "app" / "data" / "seed_config"
CURRICULUM_DIR = REPO_ROOT / "packages" / "curriculum"
AI_MODES = ("HYBRID_AUTO", "LOCAL_ONLY", "ZERO_AI_EMERGENCY")
WORLD_STATUSES = ("active", "coming_soon")

CONFIG_SCHEMA = """
CREATE TABLE IF NOT EXISTS subscription_plans (
 plan_id TEXT PRIMARY KEY, name_ar TEXT NOT NULL, price_egp_monthly REAL NOT NULL DEFAULT 0,
 max_classrooms INTEGER NOT NULL, max_students INTEGER NOT NULL, monthly_ai_quests INTEGER NOT NULL,
 max_concurrent_labs INTEGER NOT NULL, custom_audio_enabled INTEGER NOT NULL DEFAULT 0,
 is_active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS curriculum_rules (
 grade_id TEXT NOT NULL, subject_id TEXT NOT NULL, name_ar TEXT NOT NULL, difficulty_min INTEGER NOT NULL,
 difficulty_max INTEGER NOT NULL, time_limit_minutes INTEGER NOT NULL, max_objectives_per_quest INTEGER NOT NULL,
 allowed_objective_types TEXT NOT NULL, landmark_ids TEXT NOT NULL, asset_ids TEXT NOT NULL, units TEXT NOT NULL,
 PRIMARY KEY(grade_id, subject_id)
);
CREATE TABLE IF NOT EXISTS world_catalog (
 world_id TEXT PRIMARY KEY, entitlement_key TEXT NOT NULL, name_ar TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'coming_soon',
 supported_grades TEXT NOT NULL, scene TEXT, sort_order INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_provider_config (
 provider_id TEXT PRIMARY KEY, kind TEXT NOT NULL, display_name TEXT NOT NULL, base_url TEXT NOT NULL, model TEXT NOT NULL,
 api_key_env TEXT, priority INTEGER NOT NULL DEFAULT 10, max_concurrency INTEGER NOT NULL DEFAULT 2,
 monthly_usd_cap REAL NOT NULL DEFAULT 0, timeout_sec REAL NOT NULL DEFAULT 60, is_enabled INTEGER NOT NULL DEFAULT 1,
 updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_model_pricing (
 provider_id TEXT NOT NULL, model TEXT NOT NULL, usd_per_1m_input REAL NOT NULL DEFAULT 0,
 usd_per_1m_output REAL NOT NULL DEFAULT 0, PRIMARY KEY(provider_id, model)
);
CREATE TABLE IF NOT EXISTS global_ai_mode (
 slot INTEGER PRIMARY KEY, mode TEXT NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_usage_ledger (
 id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL, month_key TEXT NOT NULL, provider_id TEXT NOT NULL,
 model TEXT, school_id TEXT, request_kind TEXT NOT NULL, status TEXT NOT NULL, input_tokens INTEGER NOT NULL DEFAULT 0,
 output_tokens INTEGER NOT NULL DEFAULT 0, usd_cost REAL NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0,
 error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_ledger_month ON ai_usage_ledger(month_key, provider_id);
CREATE INDEX IF NOT EXISTS idx_ai_ledger_school ON ai_usage_ledger(school_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ai_ledger_created ON ai_usage_ledger(created_at);
"""

# Indexes on platform tables; created only when those tables exist (a bare Storage has no platform schema yet).
PLATFORM_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_classrooms_school ON classrooms(school_id)",
    "CREATE INDEX IF NOT EXISTS idx_students_classroom ON students(classroom_id)",
    "CREATE INDEX IF NOT EXISTS idx_telemetry_received ON telemetry(received_at)",
    "CREATE INDEX IF NOT EXISTS idx_lab_sessions_class ON lab_sessions(classroom_id, status)",
)


class CurriculumViolation(ValueError):
    """The quest does not fit the grade's curriculum rules (HTTP 422)."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def ensure_config(storage: Storage) -> dict[str, int]:
    """Create the configuration tables and seed them idempotently. Returns per-table row counts."""
    storage._conn.executescript(CONFIG_SCHEMA)
    for statement in PLATFORM_INDEXES:
        try:
            storage._conn.execute(statement)
        except Exception:
            continue  # platform tables not created yet; PlatformService re-runs ensure_config after its schema
    now = time.time()
    plans = _json(SEED_CONFIG_DIR / "subscription_plans.json")
    providers = _json(SEED_CONFIG_DIR / "ai_providers.json")
    manifest = _json(get_settings().contracts_dir / "dlc_manifest.json")
    with storage._tx() as conn:
        for plan in plans["plans"]:
            conn.execute(
                "INSERT OR IGNORE INTO subscription_plans(plan_id,name_ar,price_egp_monthly,max_classrooms,max_students,"
                "monthly_ai_quests,max_concurrent_labs,custom_audio_enabled,is_active,sort_order) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (plan["plan_id"], plan["name_ar"], plan["price_egp_monthly"], plan["max_classrooms"], plan["max_students"],
                 plan["monthly_ai_quests"], plan["max_concurrent_labs"], plan["custom_audio_enabled"], plan["is_active"], plan["sort_order"]),
            )
        has_schools = storage._one("SELECT name FROM sqlite_master WHERE type='table' AND name='schools'") is not None if storage.dialect == "sqlite" else True
        for legacy, current in plans["legacy_plan_map"].items():
            if has_schools:
                conn.execute("UPDATE schools SET plan=? WHERE plan=?", (current, legacy))
        for grade_file in sorted(CURRICULUM_DIR.glob("g*.json")):
            doc = _json(grade_file)
            for subject in doc.get("subjects", []):
                conn.execute(
                    "INSERT OR IGNORE INTO curriculum_rules(grade_id,subject_id,name_ar,difficulty_min,difficulty_max,time_limit_minutes,"
                    "max_objectives_per_quest,allowed_objective_types,landmark_ids,asset_ids,units) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (doc["grade_id"], subject["subject_id"], subject["name_ar"], subject["difficulty"]["min"], subject["difficulty"]["max"],
                     subject["time_limit_minutes"], subject["max_objectives_per_quest"],
                     json.dumps(subject["allowed_objective_types"]), json.dumps(subject["landmark_ids"]),
                     json.dumps(subject["asset_ids"]), json.dumps(subject["units"], ensure_ascii=False)),
                )
        for order, world in enumerate(manifest["worlds"], 1):
            conn.execute(
                "INSERT OR IGNORE INTO world_catalog(world_id,entitlement_key,name_ar,status,supported_grades,scene,sort_order,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (world["world_id"], world["entitlement_key"], world["name_ar"], world["status"],
                 json.dumps(world.get("supported_grades", [])), world.get("scene", ""), order, now),
            )
        for provider in providers["providers"]:
            conn.execute(
                "INSERT OR IGNORE INTO ai_provider_config(provider_id,kind,display_name,base_url,model,api_key_env,priority,max_concurrency,"
                "monthly_usd_cap,timeout_sec,is_enabled,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (provider["provider_id"], provider["kind"], provider["display_name"], provider["base_url"], provider["model"],
                 provider.get("api_key_env", ""), provider["priority"], provider["max_concurrency"], provider["monthly_usd_cap"],
                 provider["timeout_sec"], provider["is_enabled"], now),
            )
        for price in providers["pricing"]:
            conn.execute(
                "INSERT OR IGNORE INTO ai_model_pricing(provider_id,model,usd_per_1m_input,usd_per_1m_output) VALUES(?,?,?,?)",
                (price["provider_id"], price["model"], price["usd_per_1m_input"], price["usd_per_1m_output"]),
            )
        conn.execute("INSERT OR IGNORE INTO global_ai_mode(slot,mode,updated_at) VALUES(1,?,?)", (providers["default_mode"], now))
    return {
        table: int(storage._one(f"SELECT COUNT(*) AS n FROM {table}")["n"])
        for table in ("subscription_plans", "curriculum_rules", "world_catalog", "ai_provider_config", "ai_model_pricing", "global_ai_mode")
    }


# ---- plans -----------------------------------------------------------------------------------------------

def _plan_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["custom_audio_enabled"] = bool(out["custom_audio_enabled"])
    out["is_active"] = bool(out["is_active"])
    return out


def list_plans(storage: Storage, *, active_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM subscription_plans" + (" WHERE is_active=1" if active_only else "") + " ORDER BY sort_order, plan_id"
    return [_plan_row(r) for r in storage._all(sql)]


def get_plan(storage: Storage, plan_id: str) -> dict[str, Any] | None:
    row = storage._one("SELECT * FROM subscription_plans WHERE plan_id=?", (str(plan_id).upper(),))
    return _plan_row(row) if row else None


def default_plan_id() -> str:
    return str(_json(SEED_CONFIG_DIR / "subscription_plans.json")["default_plan_id"])


def plan_for_school(storage: Storage, school: dict[str, Any]) -> dict[str, Any]:
    plan = get_plan(storage, school["plan"])
    if plan is None:
        plan = get_plan(storage, default_plan_id())
    if plan is None:
        raise KeyError("subscription plan catalog is empty")
    return plan


def update_plan(storage: Storage, plan_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    allowed = {"name_ar", "price_egp_monthly", "max_classrooms", "max_students", "monthly_ai_quests",
               "max_concurrent_labs", "custom_audio_enabled", "is_active"}
    changes = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not get_plan(storage, plan_id):
        raise KeyError("plan")
    if changes:
        for key in ("custom_audio_enabled", "is_active"):
            if key in changes:
                changes[key] = 1 if changes[key] else 0
        assignments = ", ".join(f"{k}=?" for k in changes)
        with storage._tx() as conn:
            conn.execute(f"UPDATE subscription_plans SET {assignments} WHERE plan_id=?", (*changes.values(), plan_id.upper()))
    return get_plan(storage, plan_id) or {}


# ---- worlds ----------------------------------------------------------------------------------------------

def list_worlds(storage: Storage) -> list[dict[str, Any]]:
    manifest = {w["world_id"]: w for w in _json(get_settings().contracts_dir / "dlc_manifest.json")["worlds"]}
    out = []
    for row in storage._all("SELECT * FROM world_catalog ORDER BY sort_order, world_id"):
        base = manifest.get(row["world_id"], {})
        out.append({
            "world_id": row["world_id"], "entitlement_key": row["entitlement_key"], "name_ar": row["name_ar"],
            "status": row["status"], "supported_grades": json.loads(row["supported_grades"] or "[]"),
            "scene": row["scene"] if row["status"] == "active" else "", "future_badge_ar": base.get("future_badge_ar", ""),
        })
    return out


def set_world_status(storage: Storage, world_id: str, status: str) -> dict[str, Any]:
    if status not in WORLD_STATUSES:
        raise ValueError("status must be active or coming_soon")
    row = storage._one("SELECT * FROM world_catalog WHERE world_id=?", (world_id,))
    if not row:
        raise KeyError("world")
    if status == "active" and not row["scene"]:
        raise ConflictError("a world without a built scene cannot be activated")
    with storage._tx() as conn:
        conn.execute("UPDATE world_catalog SET status=?, updated_at=? WHERE world_id=?", (status, time.time(), world_id))
    return next(w for w in list_worlds(storage) if w["world_id"] == world_id)


def active_world_keys(storage: Storage) -> list[str]:
    return [r["entitlement_key"] for r in storage._all("SELECT entitlement_key FROM world_catalog WHERE status='active' ORDER BY sort_order")]


# ---- curriculum ------------------------------------------------------------------------------------------

def curriculum_rules(storage: Storage, grade_id: str, subject_id: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM curriculum_rules WHERE grade_id=?", [grade_id]
    if subject_id:
        sql += " AND subject_id=?"
        args.append(subject_id)
    rules = []
    for row in storage._all(sql + " ORDER BY subject_id", tuple(args)):
        rules.append({
            **{k: row[k] for k in ("grade_id", "subject_id", "name_ar", "difficulty_min", "difficulty_max", "time_limit_minutes", "max_objectives_per_quest")},
            "allowed_objective_types": json.loads(row["allowed_objective_types"]), "landmark_ids": json.loads(row["landmark_ids"]),
            "asset_ids": json.loads(row["asset_ids"]), "units": json.loads(row["units"]),
        })
    return rules


def enforce_curriculum(quest: dict[str, Any], grade_id: str, *, storage: Storage | None = None, subject_id: str | None = None) -> None:
    """Reject quests that fall outside the grade's DB-held curriculum rules. Runs before ``validate_quest``."""
    from app.services.storage import get_storage

    storage = storage or get_storage()
    ensure_config(storage)
    grade = storage.get_grade(grade_id)
    if grade is None:
        raise CurriculumViolation(["grade_id is not an active permitted grade level"])
    rules = curriculum_rules(storage, grade_id, subject_id)
    if not rules:
        raise CurriculumViolation([f"no curriculum rules are defined for grade {grade_id}"])
    allowed_types = {t for r in rules for t in r["allowed_objective_types"]}
    allowed_landmarks = {l for r in rules for l in r["landmark_ids"]}
    max_objectives = max(r["max_objectives_per_quest"] for r in rules)
    time_limit_sec = max(r["time_limit_minutes"] for r in rules) * 60
    problems: list[str] = []
    objectives = [o for o in quest.get("objectives", []) if isinstance(o, dict)]
    gameplay = [o for o in objectives if str(o.get("type", "")) != "DISCOVER_SIGN" or len(objectives) == 1]
    if len(gameplay) > max_objectives + 1:
        problems.append(f"quest has {len(gameplay)} objectives; grade {grade_id} allows at most {max_objectives} (+1 intro sign)")
    for obj in objectives:
        if str(obj.get("type", "")) not in allowed_types:
            problems.append(f"objective type {obj.get('type')} is not part of the {grade_id} curriculum")
    landmark = (quest.get("environment_setup") or {}).get("landmark_id")
    if landmark and allowed_landmarks and landmark not in allowed_landmarks:
        problems.append(f"landmark {landmark} is not allowed for grade {grade_id}")
    limit = (quest.get("constraints") or {}).get("time_limit_sec")
    if isinstance(limit, (int, float)) and limit > time_limit_sec:
        problems.append(f"time_limit_sec {int(limit)} exceeds the {time_limit_sec}s grade limit")
    if problems:
        raise CurriculumViolation(problems)


# ---- AI mode ---------------------------------------------------------------------------------------------

def get_ai_mode(storage: Storage) -> str:
    row = storage._one("SELECT mode FROM global_ai_mode WHERE slot=1")
    return row["mode"] if row else "HYBRID_AUTO"


def set_ai_mode(storage: Storage, mode: str) -> str:
    if mode not in AI_MODES:
        raise ValueError(f"mode must be one of {', '.join(AI_MODES)}")
    with storage._tx() as conn:
        conn.execute("INSERT OR REPLACE INTO global_ai_mode(slot,mode,updated_at) VALUES(1,?,?)", (mode, time.time()))
    return mode
