"""Lockdown, tenant isolation, brute-force throttling and public catalog endpoints."""
import json
from pathlib import Path

import pytest

from tests.conftest import ADMIN_PASSWORD, admin_headers, bearer, make_school
from tests.test_school import SAMPLE, seed_student

LEGACY = ["/api/quests", "/api/quests/active", "/api/school", "/api/teachers", "/api/classrooms",
          "/api/students", "/api/telemetry/recent", "/api/platform/schools"]


@pytest.mark.parametrize("path", LEGACY)
async def test_legacy_routes_are_not_served(client, path):
    assert (await client.get(path)).status_code in (401, 403, 404, 405)


@pytest.mark.parametrize("path", ["/api/v1/quest", "/api/v1/telemetry/recent", "/api/v1/school/classrooms", "/api/v1/super-admin/overview", "/api/v1/student/quests"])
async def test_v1_requires_auth(client, path):
    assert (await client.get(path)).status_code in (401, 403)


async def test_plans_and_worlds_are_db_driven(client):
    plans = (await client.get("/api/v1/plans")).json()
    ids = {p["plan_id"] for p in (plans["plans"] if isinstance(plans, dict) else plans)}
    assert ids == {"FREE_TRIAL", "SCHOOL_BASIC", "SCHOOL_PRO", "ENTERPRISE"}
    worlds = (await client.get("/api/v1/worlds")).json()
    items = worlds["worlds"] if isinstance(worlds, dict) else worlds
    assert [w["status"] for w in items].count("active") == 1
    assert len(items) == 4


async def test_client_download_reports_availability(client):
    response = await client.get("/api/v1/client-download")
    assert response.status_code == 200


async def test_super_admin_can_edit_plan_and_world(client):
    headers = await admin_headers(client)
    patched = await client.patch("/api/v1/super-admin/plans/SCHOOL_BASIC", headers=headers, json={"max_students": 321})
    assert patched.status_code == 200, patched.text
    plans = (await client.get("/api/v1/plans")).json()
    items = plans["plans"] if isinstance(plans, dict) else plans
    assert next(p for p in items if p["plan_id"] == "SCHOOL_BASIC")["max_students"] == 321
    assert (await client.get("/api/v1/super-admin/ai/mode", headers=headers)).status_code == 200


async def test_cross_school_isolation(client):
    a = await make_school(client, "iso_a")
    b = await make_school(client, "iso_b")
    class_a, _ = await seed_student(client, a)
    imported = await client.post("/api/v1/quest?subject_id=sci&grade_id=g4", headers=a["headers"], json=SAMPLE)
    assert imported.status_code == 200, imported.text
    quest_id = SAMPLE["quest_id"]

    assert (await client.get(f"/api/v1/quest/{quest_id}", headers=a["headers"])).status_code == 200
    assert (await client.get(f"/api/v1/quest/{quest_id}", headers=b["headers"])).status_code == 404
    assert (await client.delete(f"/api/v1/quest/{quest_id}", headers=b["headers"])).status_code == 404
    assert (await client.post(f"/api/v1/quest/{quest_id}/assign", headers=b["headers"], json={"classroom_ids": [class_a]})).status_code in (403, 404)
    assert quest_id not in json.dumps((await client.get("/api/v1/quest", headers=b["headers"])).json())
    assert (await client.get(f"/api/v1/school/classrooms/{class_a}/students", headers=b["headers"])).status_code in (403, 404)
    assert (await client.post(f"/api/v1/school/classrooms/{class_a}/students", headers=b["headers"], json={"display_name": "متسلل"})).status_code in (403, 404)


async def test_principal_cannot_make_quest_global(client):
    a = await make_school(client, "glob")
    imported = await client.post("/api/v1/quest?subject_id=sci&grade_id=g4", headers=a["headers"], json=SAMPLE)
    quest_id = SAMPLE["quest_id"]
    response = await client.post(f"/api/v1/quest/{quest_id}/assign", headers=a["headers"], json={"make_global_active": True})
    assert response.status_code == 403


async def test_principal_login_bruteforce_throttled(client):
    await make_school(client, "brute")
    codes = []
    for _ in range(8):
        r = await client.post("/api/v1/auth/principal/login", json={"login_name": "principal_brute", "password": "wrong-password-1"})
        codes.append(r.status_code)
    assert codes[0] == 401 and 429 in codes
    good = await client.post("/api/v1/auth/principal/login", json={"login_name": "principal_brute", "password": "Principal-Pass-2026!"})
    assert good.status_code == 429


async def test_super_admin_bruteforce_throttled(client):
    codes = [(await client.post("/api/v1/super-admin/login", json={"password": f"wrong-password-{i}"})).status_code for i in range(8)]
    assert 429 in codes


async def test_student_pin_bruteforce_throttled(client):
    school = await make_school(client, "pin")
    _, issued = await seed_student(client, school)
    fp = "a" * 64
    wrong = "0000" if issued["pin"] != "0000" else "1111"
    codes = [(await client.post("/api/v1/student/login", json={"access_code": issued["access_code"], "pin": wrong, "device_fingerprint": fp})).status_code for _ in range(10)]
    assert 429 in codes
    ok = await client.post("/api/v1/student/login", json={"access_code": issued["access_code"], "pin": issued["pin"], "device_fingerprint": fp})
    assert ok.status_code == 429


async def test_suspended_school_is_locked_out(client):
    a = await make_school(client, "susp")
    sa = await admin_headers(client)
    school_id = a["signup"]["school"]["school_id"]
    assert (await client.patch(f"/api/v1/super-admin/schools/{school_id}", headers=sa, json={"status": "SUSPENDED"})).status_code == 200
    assert (await client.get("/api/v1/quest", headers=a["headers"])).status_code in (402, 403)


async def test_curriculum_violation_is_422(client):
    a = await make_school(client, "curr")
    bad = json.loads(json.dumps(SAMPLE))
    bad["objectives"][0]["type"] = "TELEPORT"
    response = await client.post("/api/v1/quest?subject_id=sci&grade_id=g4", headers=a["headers"], json=bad)
    assert response.status_code == 422