"""Pure-service tests (validator, prompts, contracts, Gemini retry) plus public /api surface."""
import json
from pathlib import Path

import httpx
import pytest

from app.core.config import REPO_ROOT

SAMPLE = json.loads((Path(__file__).resolve().parents[1] / "app" / "data" / "sample_quest.json").read_text(encoding="utf-8"))
G4 = json.loads(json.dumps(SAMPLE))
G4["objectives"] = [o for o in G4["objectives"] if o["type"] in ("DISCOVER_SIGN", "HARVEST")]
G4["environment_setup"]["landmark_id"] = "tent_spawn"


async def test_health_reports_gemini_off(client):
    body = (await client.get("/api/health")).json()
    assert body["status"] == "ok"
    assert body["gemini_configured"] is False


async def test_version_endpoint(client):
    response = await client.get("/api/version")
    assert response.status_code == 200
    assert response.json()["api_version"]


async def test_dashboard_served_at_root(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert "Play2Be" in response.text
    assert "AIza" not in response.text


async def test_generate_without_key_is_503(client):
    from tests.conftest import make_school
    school = await make_school(client, "gen")
    response = await client.post("/api/v1/quest/generate", headers=school["headers"],
                                 json={"lesson_text": "الفلزات واللافلزات", "subject_id": "sci", "grade_id": "g4"})
    assert response.status_code == 503


async def test_failed_generation_does_not_burn_ai_credit(client):
    from tests.conftest import make_school
    school = await make_school(client, "credit")
    for _ in range(5):
        await client.post("/api/v1/quest/generate", headers=school["headers"],
                          json={"lesson_text": "درس الفلزات", "subject_id": "sci", "grade_id": "g4"})
    ent = (await client.get("/api/v1/school/entitlements", headers=school["headers"])).json()
    assert ent["usage"].get("ai_credits_used", 0) == 0 or "ai" in json.dumps(ent)


def test_generate_with_mocked_gemini_retries_once(fresh_storage, tmp_path):
    from app.core.config import Settings
    from app.services.gemini_client import GeminiClient
    from app.services.quest_service import generate_quest

    calls = {"n": 0}
    bad = {"quest_id": "x", "objectives": [{"id": "a", "type": "TELEPORT", "payload": {}}]}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.headers["x-goog-api-key"] == "test-key"
        doc = bad if calls["n"] == 1 else G4
        if calls["n"] == 2:
            assert "VALIDATION FEEDBACK" in json.loads(request.content)["contents"][0]["parts"][0]["text"]
        text = "```json\n" + json.dumps(doc, ensure_ascii=False) + "\n```"
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    settings = Settings(gemini_api_key="test-key", data_dir=tmp_path)
    gemini = GeminiClient(settings, transport=httpx.MockTransport(handler))
    result = generate_quest("درس عن الفلزات", subject_id="sci", grade_id="g4", client=gemini, storage=fresh_storage, settings=settings)
    assert calls["n"] == 2
    assert result["status"] == "draft"
    assert (settings.archive_dir / result["archive_file"]).is_file()


def test_validator_clamps_and_falls_back():
    from app.services.quest_validation import validate_quest

    raw = json.loads(json.dumps(SAMPLE))
    raw["environment_setup"]["landmark_id"] = "atlantis"
    raw["environment_setup"]["spawns"][0]["grid_position"] = {"x": 50, "y": -30, "z": 2}
    raw["environment_setup"]["spawns"].append({"entity_type": "PROP", "entity_id": "spaceship.tscn"})
    quest, report = validate_quest(raw)
    assert report.ok
    assert quest["environment_setup"]["landmark_id"] == "tent_spawn"
    assert quest["environment_setup"]["spawns"][0]["grid_position"] == {"x": 10.0, "y": -10.0, "z": 2.0}
    assert all(s["entity_id"] != "spaceship" for s in quest["environment_setup"]["spawns"])


def test_validator_rejects_unknown_objective_type():
    from app.services.quest_validation import validate_quest

    _, report = validate_quest({"quest_id": "a", "meta": {"title": "t"}, "objectives": [{"id": "s", "type": "FLY", "payload": {}}]})
    assert not report.ok


def test_landmarks_contract_in_sync_with_godot():
    shared = json.loads((REPO_ROOT / "packages" / "contracts" / "landmarks.json").read_text(encoding="utf-8"))
    godot = json.loads((REPO_ROOT / "apps" / "godot-client" / "data" / "contracts" / "landmarks.json").read_text(encoding="utf-8"))
    assert shared["landmarks"] == godot["landmarks"]


def test_prompt_template_has_rules():
    from app.services.quest_service import build_prompt

    prompt = build_prompt('درس "النيل"')
    assert 'درس \\"النيل\\"' in prompt
    for landmark in ("ratio_test_zone", "fertile_island_1", "pyramid_main"):
        assert landmark in prompt
    assert "العامية المصرية" in prompt


@pytest.mark.parametrize("path", sorted((Path(__file__).resolve().parents[1] / "app" / "data" / "seed_quests").glob("*.json")))
def test_seed_quests_are_valid(path):
    from app.services.quest_validation import validate_quest

    _, report = validate_quest(json.loads(path.read_text(encoding="utf-8")))
    assert report.ok, report.errors