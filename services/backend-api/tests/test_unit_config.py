"""Unit tests: SQL dialect translation, DB-seeded configuration, quotas and curriculum enforcement."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.db import parse_database_url, translate_sql
from app.services import config_store
from app.services.contracts import ENGINE_OBJECTIVE_TYPES
from app.services.platform_service import PlatformService
from app.services.storage import ConflictError, Storage


@pytest.fixture()
def svc(tmp_path):
    storage = Storage(tmp_path / "unit.db")
    service = PlatformService(storage, code_pepper=b"p" * 48, device_secret=b"d" * 48, super_admin_password="test-admin-password-strong")
    yield storage, service
    storage.close()


def _school(service, suffix="1"):
    created = service.create_school(
        school_name=f"مدرسة {suffix}", governorate="الجيزة", city="الجيزة", school_type="government",
        principal_name="مدير", login_name=f"principal{suffix}", password="school-password-123",
    )
    auth = service.principal_login(f"principal{suffix}", "school-password-123")
    return created, service.resolve_session(auth["access_token"])


# ---- dialect translation ---------------------------------------------------------------------------------

def test_sqlite_is_identity_for_placeholders():
    sql = "SELECT * FROM students WHERE student_id = ?"
    assert translate_sql(sql, "sqlite") == sql


def test_mysql_and_postgres_placeholders():
    assert translate_sql("SELECT * FROM t WHERE a = ? AND b = ?", "mysql").count("%s") == 2
    assert translate_sql("SELECT * FROM t WHERE a = ? AND b = ?", "postgresql").count("%s") == 2


def test_insert_or_ignore_translation():
    sql = "INSERT OR IGNORE INTO world_catalog(world_id) VALUES(?)"
    assert translate_sql(sql, "mysql").upper().startswith("INSERT IGNORE INTO")
    assert "ON CONFLICT" in translate_sql(sql, "postgresql").upper()


def test_autoincrement_translation():
    ddl = "CREATE TABLE x (id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)"
    assert "AUTO_INCREMENT" in translate_sql(ddl, "mysql").upper()
    assert "SERIAL" in translate_sql(ddl, "postgresql").upper() or "GENERATED" in translate_sql(ddl, "postgresql").upper()
    assert "AUTOINCREMENT" not in translate_sql(ddl, "postgresql").upper()


def test_database_url_parsing():
    mysql = parse_database_url("mysql://play2be:secret@db.internal:3307/play2be")
    assert (mysql.dialect, mysql.host, mysql.port, mysql.database) == ("mysql", "db.internal", 3307, "play2be")
    pg = parse_database_url("postgresql://u:p@host/dbname")
    assert pg.dialect == "postgresql" and pg.database == "dbname"
    lite = parse_database_url("sqlite:///" + "tmp.db")
    assert lite.dialect == "sqlite"


def test_unknown_database_scheme_rejected():
    with pytest.raises(ValueError):
        parse_database_url("oracle://u:p@h/d")


# ---- DB-seeded configuration -----------------------------------------------------------------------------

def test_plans_are_seeded_from_json_not_code(svc):
    storage, _ = svc
    plans = {p["plan_id"]: p for p in config_store.list_plans(storage)}
    assert set(plans) == {"FREE_TRIAL", "SCHOOL_BASIC", "SCHOOL_PRO", "ENTERPRISE"}
    seed = json.loads(((Path(config_store.__file__).resolve().parents[1] / "data" / "seed_config" / "subscription_plans.json")).read_text(encoding="utf-8-sig"))
    for entry in seed["plans"]:
        assert plans[entry["plan_id"]]["max_classrooms"] == entry["max_classrooms"]
    assert plans["FREE_TRIAL"]["custom_audio_enabled"] in (0, False)
    assert plans["SCHOOL_PRO"]["custom_audio_enabled"] in (1, True)


def test_seeding_is_idempotent_and_keeps_operator_edits(svc):
    storage, _ = svc
    config_store.update_plan(storage, "SCHOOL_BASIC", {"max_students": 777})
    config_store.ensure_config(storage)
    config_store.ensure_config(storage)
    assert config_store.get_plan(storage, "SCHOOL_BASIC")["max_students"] == 777
    assert len(config_store.list_plans(storage, active_only=False)) == 4


def test_worlds_seeded_from_dlc_manifest(svc):
    storage, _ = svc
    worlds = config_store.list_worlds(storage)
    assert [w["status"] for w in worlds].count("active") == 1
    assert [w["status"] for w in worlds].count("coming_soon") == 3


def test_cannot_activate_world_without_scene(svc):
    storage, _ = svc
    soon = next(w for w in config_store.list_worlds(storage) if w["status"] == "coming_soon")
    with pytest.raises(Exception):
        config_store.set_world_status(storage, soon["world_id"], "active")


def test_ai_mode_roundtrip_and_validation(svc):
    storage, _ = svc
    assert config_store.get_ai_mode(storage) == "HYBRID_AUTO"
    assert config_store.set_ai_mode(storage, "LOCAL_ONLY") == "LOCAL_ONLY"
    with pytest.raises(ValueError):
        config_store.set_ai_mode(storage, "ANYTHING")


def test_engine_types_come_from_manifest():
    manifest = json.loads((config_store.get_settings().contracts_dir / "capabilities_manifest.json").read_text(encoding="utf-8-sig"))
    assert ENGINE_OBJECTIVE_TYPES == {m["type"] for m in manifest["modes"]}
    assert len(ENGINE_OBJECTIVE_TYPES) == 14


# ---- quotas ----------------------------------------------------------------------------------------------

def test_classroom_quota_is_enforced(svc):
    storage, service = svc
    _, principal = _school(service)
    limit = config_store.get_plan(storage, "FREE_TRIAL")["max_classrooms"]
    for i in range(limit):
        service.create_classroom(principal, name=f"فصل {i}", grade_id="g4", subject_id="sci", section="A")
    with pytest.raises(ConflictError):
        service.create_classroom(principal, name="فصل زائد", grade_id="g4", subject_id="sci", section="B")


def test_student_quota_is_enforced_school_wide(svc):
    storage, service = svc
    school, principal = _school(service)
    config_store.update_plan(storage, "FREE_TRIAL", {"max_students": 2})
    room = service.create_classroom(principal, name="فصل", grade_id="g4", subject_id="sci", section="A")["classroom"]["classroom_id"]
    service.issue_student_credentials(principal, room, "طالب ١")
    service.issue_student_credentials(principal, room, "طالب ٢")
    with pytest.raises(ConflictError):
        service.issue_student_credentials(principal, room, "طالب ٣")


def test_concurrent_lab_quota_is_enforced(svc):
    storage, service = svc
    _, principal = _school(service)
    room = service.create_classroom(principal, name="معمل", grade_id="g4", subject_id="ict", section="A")["classroom"]["classroom_id"]
    service.start_lab_session(principal, room)
    with pytest.raises(ConflictError):
        service.start_lab_session(principal, room)


def test_ai_quota_reserve_release_and_expiry(svc):
    storage, service = svc
    school, _ = _school(service)
    school_id = school["school"]["school_id"]
    limit = config_store.get_plan(storage, "FREE_TRIAL")["monthly_ai_quests"]
    for _ in range(limit):
        service.consume_ai_credit(school_id)
    with pytest.raises(ConflictError):
        service.consume_ai_credit(school_id)
    service.release_ai_credit(school_id)
    service.consume_ai_credit(school_id)
    service.admin_update_school(school_id, expires_at=1.0)
    with pytest.raises(PermissionError):
        service.consume_ai_credit(school_id)
    assert service.entitlements(school_id)["expired"] is True


def test_upgrading_plan_raises_limits(svc):
    storage, service = svc
    school, principal = _school(service)
    school_id = school["school"]["school_id"]
    service.admin_update_school(school_id, plan="SCHOOL_PRO")
    ent = service.entitlements(school_id)
    assert ent["plan"] == "SCHOOL_PRO" and ent["custom_audio_enabled"] is True
    assert ent["max_classrooms"] == config_store.get_plan(storage, "SCHOOL_PRO")["max_classrooms"]
    with pytest.raises(ValueError):
        service.admin_update_school(school_id, plan="NOT_A_PLAN")


# ---- curriculum enforcement ------------------------------------------------------------------------------

def _quest(types, landmark="tent_spawn", time_limit=None):
    doc = {
        "quest_id": "unit_quest",
        "meta": {"title": "اختبار"},
        "environment_setup": {"landmark_id": landmark},
        "objectives": [{"type": t, "payload": {}} for t in types],
    }
    if time_limit is not None:
        doc["constraints"] = {"time_limit_sec": time_limit}
    return doc


def test_enforce_curriculum_accepts_in_grade_quest(svc):
    storage, _ = svc
    config_store.enforce_curriculum(_quest(["DISCOVER_SIGN", "HARVEST"]), "g4", storage=storage, subject_id="sci")


def test_enforce_curriculum_rejects_unknown_type(svc):
    storage, _ = svc
    with pytest.raises(config_store.CurriculumViolation) as error:
        config_store.enforce_curriculum(_quest(["TELEPORT"]), "g4", storage=storage)
    assert any("TELEPORT" in p for p in error.value.problems)


def test_enforce_curriculum_rejects_unknown_grade(svc):
    storage, _ = svc
    with pytest.raises(config_store.CurriculumViolation):
        config_store.enforce_curriculum(_quest(["HARVEST"]), "g99", storage=storage)


def test_enforce_curriculum_rejects_excess_objectives_and_time(svc):
    storage, _ = svc
    rules = config_store.curriculum_rules(storage, "g4", "sci")
    cap = max(r["max_objectives_per_quest"] for r in rules)
    with pytest.raises(config_store.CurriculumViolation):
        config_store.enforce_curriculum(_quest(["HARVEST"] * (cap + 3)), "g4", storage=storage, subject_id="sci")
    with pytest.raises(config_store.CurriculumViolation):
        config_store.enforce_curriculum(_quest(["HARVEST"], time_limit=10**6), "g4", storage=storage, subject_id="sci")


def test_enforce_curriculum_rejects_foreign_landmark(svc):
    storage, _ = svc
    with pytest.raises(config_store.CurriculumViolation):
        config_store.enforce_curriculum(_quest(["HARVEST"], landmark="not_a_landmark"), "g4", storage=storage, subject_id="sci")
