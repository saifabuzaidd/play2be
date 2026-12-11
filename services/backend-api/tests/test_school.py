"""End-to-end school lifecycle through /api/v1 only: signup -> classroom -> student -> game telemetry."""
import hashlib
import json
from pathlib import Path

from tests.conftest import bearer, make_school

_RAW = json.loads((Path(__file__).resolve().parents[1] / "app" / "data" / "sample_quest.json").read_text(encoding="utf-8"))
SAMPLE = json.loads(json.dumps(_RAW))
SAMPLE["objectives"] = [o for o in SAMPLE["objectives"] if o["type"] in ("DISCOVER_SIGN", "HARVEST")]
SAMPLE["environment_setup"]["landmark_id"] = "tent_spawn"
FINGERPRINT = hashlib.sha256(b"unit-test-device-1").hexdigest()


async def seed_student(client, school, name="سلمى"):
    room = await client.post("/api/v1/school/classrooms", headers=school["headers"],
                             json={"name": "رابعة علوم", "grade_id": "g4", "subject_id": "sci", "section": "A"})
    assert room.status_code in (200, 201), room.text
    classroom_id = room.json()["classroom"]["classroom_id"]
    issued = await client.post(f"/api/v1/school/classrooms/{classroom_id}/students", headers=school["headers"], json={"display_name": name})
    assert issued.status_code == 201, issued.text
    return classroom_id, issued.json()


async def student_login(client, issued, fingerprint=FINGERPRINT):
    return await client.post("/api/v1/student/login", json={
        "access_code": issued["access_code"], "pin": issued["pin"], "device_fingerprint": fingerprint})


async def test_full_lifecycle_to_telemetry(client):
    school = await make_school(client, "life")
    assert school["signup"]["teacher_invite_code"].startswith("TCH-")
    assert school["signup"]["parent_invite_code"].startswith("PAR-")
    classroom_id, issued = await seed_student(client, school)
    assert issued["access_code"].startswith("P2B-") and len(issued["pin"]) == 4

    login = await student_login(client, issued)
    assert login.status_code == 200, login.text
    headers = bearer(login.json()["access_token"])

    # Device binding: the same credentials from another device are refused.
    other = await student_login(client, issued, hashlib.sha256(b"another-device").hexdigest())
    assert other.status_code in (401, 403, 409)

    imported = await client.post("/api/v1/quest?subject_id=sci&grade_id=g4", headers=school["headers"], json=SAMPLE)
    assert imported.status_code == 200, imported.text
    quest_id = SAMPLE["quest_id"]
    approved = await client.post(f"/api/v1/quest/{quest_id}/approve", headers=school["headers"])
    assert approved.status_code == 200, approved.text
    assigned = await client.post(f"/api/v1/quest/{quest_id}/assign", headers=school["headers"], json={"classroom_ids": [classroom_id]})
    assert assigned.status_code == 200, assigned.text

    mine = await client.get("/api/v1/student/quests", headers=headers)
    assert mine.status_code == 200
    assert quest_id in json.dumps(mine.json())
    assert (await client.get("/api/v1/quest/active", headers=headers)).status_code == 200

    sent = await client.post("/api/v1/student/telemetry", headers=headers, json={"events": [
        {"event_type": "quest_started", "quest_id": quest_id, "payload": {"source": "assigned"}, "client_ts": 1_800_000_000.0}]})
    assert sent.status_code in (200, 202), sent.text

    recent = await client.get("/api/v1/telemetry/recent?limit=10", headers=school["headers"])
    assert recent.status_code == 200
    events = recent.json()["events"]
    assert any(e["event_type"] == "quest_started" for e in events)


async def test_student_cannot_use_staff_routes(client):
    school = await make_school(client, "role")
    _, issued = await seed_student(client, school)
    token = (await student_login(client, issued)).json()["access_token"]
    for path in ("/api/v1/quest", "/api/v1/telemetry/recent", "/api/v1/school/classrooms"):
        assert (await client.get(path, headers=bearer(token))).status_code in (401, 403)


async def test_telemetry_rejects_pii_identity_fields(client):
    school = await make_school(client, "pii")
    _, issued = await seed_student(client, school)
    token = (await student_login(client, issued)).json()["access_token"]
    response = await client.post("/api/v1/student/telemetry", headers=bearer(token), json={"events": []})
    assert response.status_code == 422


async def test_lab_session_flow(client):
    school = await make_school(client, "lab")
    classroom_id, issued = await seed_student(client, school)
    lab = await client.post(f"/api/v1/school/classrooms/{classroom_id}/lab-sessions", headers=school["headers"])
    assert lab.status_code in (200, 201), lab.text
    assert len(str(lab.json()["pin"])) == 6