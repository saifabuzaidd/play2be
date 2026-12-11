"""Game-facing contract: the Godot client talks only to /api/v1 with Zero-Trust student sessions."""
import hashlib

from tests.conftest import bearer, make_school
from tests.test_school import seed_student, student_login


async def test_game_contract_anonymous_identity(client):
    school = await make_school(client, "game")
    _, issued = await seed_student(client, school)
    login = await student_login(client, issued, hashlib.sha256(b"godot-os-unique-id").hexdigest())
    body = login.json()
    assert login.status_code == 200
    assert "access_token" in body
    assert "@" not in str(body.get("student", {}).get("student_uuid", ""))


async def test_game_cannot_fetch_without_token(client):
    assert (await client.get("/api/v1/quest/active")).status_code == 401
    assert (await client.post("/api/v1/student/telemetry", json={"events": [{"event_type": "x"}]})).status_code == 401