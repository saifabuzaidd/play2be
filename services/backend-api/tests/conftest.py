"""Test harness: every test runs against an isolated temp PLAY2BE_DATA_DIR; the real play2be.db and .env are never touched."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

SERVICE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_DIR))

_TMP = tempfile.mkdtemp(prefix="play2be_tests_")
os.environ["PLAY2BE_DATA_DIR"] = _TMP
os.environ["GEMINI_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
# Stops ensure_bootstrap_secrets() from appending secrets to the real services/backend-api/.env.
os.environ["SUPER_ADMIN_PASSWORD"] = "Test-Admin-Pass-123"
os.environ["PLAY2BE_ACCESS_CODE_PEPPER"] = "pepper-for-tests-0123456789abcdef"
os.environ["PLAY2BE_DEVICE_SECRET"] = "device-secret-for-tests-0123456789"

import httpx  # noqa: E402

ADMIN_PASSWORD = os.environ["SUPER_ADMIN_PASSWORD"]


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture()
def fresh_storage(tmp_path):
    from app.api.routes import platform as platform_routes
    from app.services import quest_service
    from app.services.code_service import failed_attempt_limiter
    from app.services.storage import reset_storage

    storage = reset_storage(tmp_path / "test.db")
    platform_routes._platform = None
    quest_service.active_cache.clear()
    failed_attempt_limiter._failures.clear()
    yield storage


@pytest.fixture()
async def client(fresh_storage):
    from app.main import app

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as test_client:
            yield test_client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def admin_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post("/api/v1/super-admin/login", json={"password": ADMIN_PASSWORD})
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


async def make_school(client: httpx.AsyncClient, tag: str = "a") -> dict:
    """Signs a school up and logs its principal in; returns ids and headers."""
    body = {
        "school_name": f"مدرسة النور {tag}",
        "governorate": "القاهرة",
        "city": "مدينة نصر",
        "school_type": "government",
        "principal_name": f"أ. محمد {tag}",
        "login_name": f"principal_{tag}",
        "password": "Principal-Pass-2026!",
    }
    signup = await client.post("/api/v1/schools/signup", json=body)
    assert signup.status_code == 201, signup.text
    login = await client.post("/api/v1/auth/principal/login", json={"login_name": body["login_name"], "password": body["password"]})
    assert login.status_code == 200, login.text
    data = login.json()
    return {"signup": signup.json(), "login": data, "headers": bearer(data["access_token"]), "login_name": body["login_name"], "password": body["password"]}
