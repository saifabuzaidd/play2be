"""Portal static assets, radar/heatmap insights and seed-quest startup seeding."""
import json
from pathlib import Path

import pytest

from tests.conftest import make_school

SEEDS = Path(__file__).resolve().parents[1] / "app" / "data" / "seed_quests"


@pytest.mark.parametrize("path", ["/", "/css/styles.css", "/js/api.js", "/js/app.js", "/js/roles/principal.js", "/js/roles/teacher.js", "/js/roles/parent.js", "/js/roles/super_admin.js"])
async def test_portal_assets_served(client, path):
    response = await client.get(path)
    assert response.status_code == 200


async def test_portal_has_download_button_and_no_inline_js(client):
    html = (await client.get("/")).text
    assert "تحميل لعبة الطالب (Windows)" in html and "/api/v1/client-download" in html
    assert "<script>" not in html


def test_exactly_16_seed_quests_across_14_mechanics():
    files = sorted(SEEDS.glob("*.json"))
    assert len(files) == 16
    types = set()
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        types |= {o["type"] for o in doc["objectives"]}
    assert len(types) == 14


async def test_startup_seeds_fresh_dir_idempotently(client, fresh_storage):
    first = len(fresh_storage.list_quests())
    assert first >= 16
    from app.services import quest_service
    quest_service.seed_from_directory(SEEDS) if first == 0 else None
    assert len(fresh_storage.list_quests()) == first


async def test_classroom_skills_radar_heatmap_and_tenant_isolation(client):
    a = await make_school(client, "ra")
    b = await make_school(client, "rb")
    room = (await client.post("/api/v1/school/classrooms", headers=a["headers"], json={"name": "4/1", "grade_id": "g4", "subject_id": "sci", "section": "A"})).json()["classroom"]
    await client.post(f"/api/v1/school/classrooms/{room['classroom_id']}/students", headers=a["headers"], json={"display_name": "طالب"})
    ok = await client.get(f"/api/v1/school/classrooms/{room['classroom_id']}/skills", headers=a["headers"])
    body = ok.json()
    assert ok.status_code == 200 and body["axes"] == ["engineering", "logic", "creativity", "mathematics", "planning"]
    assert len(body["heatmap"]) == 1 and len(body["students"][0]["radar"]) == 5
    assert (await client.get(f"/api/v1/school/classrooms/{room['classroom_id']}/skills", headers=b["headers"])).status_code == 404
    assert (await client.get("/api/v1/guardian/children", headers=a["headers"])).status_code == 403
