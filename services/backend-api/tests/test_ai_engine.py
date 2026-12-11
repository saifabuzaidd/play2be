"""Tests for the sovereign 3-layer AI engine and its API surface."""
import asyncio
import json
import time

import httpx
import pytest

from app.services import ai_engine, config_store
from tests.conftest import admin_headers, make_school

router_mod = ai_engine.router_mod
author_mod = ai_engine.author_mod
synth_mod = ai_engine.synth_mod


def _only_local_provider(storage, base_url="http://llm.test", cap=0.0, price=(0.0, 0.0), pid="ollama_t", priority=1):
    config_store.ensure_config(storage)
    with storage._tx() as conn:
        conn.execute("UPDATE ai_provider_config SET is_enabled = 0")
        conn.execute("DELETE FROM ai_provider_config WHERE provider_id = ?", (pid,))
        conn.execute(
            "INSERT INTO ai_provider_config(provider_id,kind,display_name,base_url,model,api_key_env,priority,max_concurrency,"
            "monthly_usd_cap,timeout_sec,is_enabled,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, "openai_compatible", "Test LLM", base_url, "m1", "", priority, 2, cap, 10, 1, time.time()))
        conn.execute("DELETE FROM ai_model_pricing WHERE provider_id = ?", (pid,))
        conn.execute("INSERT INTO ai_model_pricing(provider_id,model,usd_per_1m_input,usd_per_1m_output) VALUES(?,?,?,?)", (pid, "m1", *price))


def _transport(payload_fn, counter=None, delay=0.0, fail=False):
    async def handler(request: httpx.Request) -> httpx.Response:
        if counter is not None:
            counter.append(1)
        if delay:
            await asyncio.sleep(delay)
        if fail:
            return httpx.Response(500, text="boom")
        body = json.dumps(payload_fn(), ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": body}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50}})
    return httpx.MockTransport(handler)


def _ledger(storage):
    return storage._all("SELECT * FROM ai_usage_ledger ORDER BY id")


# ---------------------------------------------------------------- Layer 1
def test_layer1_deterministic_fast_and_valid(fresh_storage):
    config_store.ensure_config(fresh_storage)
    first = synth_mod.synthesize(fresh_storage, "g5", "math", variant=2)
    start = time.perf_counter()
    second = synth_mod.synthesize(fresh_storage, "g5", "math", variant=2)
    assert (time.perf_counter() - start) < 0.05
    assert first == second
    config_store.enforce_curriculum(first, "g5", storage=fresh_storage, subject_id="math")


@pytest.mark.parametrize("grade", ["g4", "g5", "g6", "g7"])
@pytest.mark.parametrize("subject", ["sci", "math", "soc", "ict"])
def test_layer1_all_units_pass_contract(fresh_storage, grade, subject):
    from app.services.quest_validation import validate_quest
    config_store.ensure_config(fresh_storage)
    for unit in config_store.curriculum_rules(fresh_storage, grade, subject)[0]["units"]:
        raw = synth_mod.synthesize(fresh_storage, grade, subject, unit["unit_id"])
        config_store.enforce_curriculum(raw, grade, storage=fresh_storage, subject_id=subject)
        _quest, report = validate_quest(raw)
        assert report.ok, report.errors


async def test_synthesize_endpoint_costs_no_ai_credit(client):
    school = await make_school(client, "syn")
    before = (await client.get("/api/v1/school/entitlements", headers=school["headers"])).json()
    response = await client.post("/api/v1/quest/synthesize", headers=school["headers"], json={"grade_id": "g4", "subject_id": "sci"})
    assert response.status_code == 200, response.text
    assert response.json()["quest"]["objectives"]
    after = (await client.get("/api/v1/school/entitlements", headers=school["headers"])).json()
    assert before == after


# ---------------------------------------------------------------- Layer 2
def test_auto_repair_enforces_socratic_and_limits(fresh_storage):
    config_store.ensure_config(fresh_storage)
    ctx = author_mod.curriculum_context(fresh_storage, "g4", "sci")
    quest = synth_mod.synthesize(fresh_storage, "g4", "sci")
    quest["environment_setup"]["landmark_id"] = "river_zone_3"
    quest["constraints"]["time_limit_sec"] = 99999
    quest["constraints"]["forbidden_items"] = []
    quest["pedagogical_feedback"]["misconceptions_map"] = {}
    quest["hints"] = []
    notes = author_mod.auto_repair(quest, ctx)
    assert notes
    assert quest["environment_setup"]["landmark_id"] in ctx["landmarks"]
    assert quest["constraints"]["time_limit_sec"] <= ctx["time_limit_sec"]
    assert quest["constraints"]["forbidden_items"]
    for item in quest["constraints"]["forbidden_items"]:
        assert quest["pedagogical_feedback"]["misconceptions_map"][item].strip()
    assert len(quest["hints"]) >= 2


async def test_author_repairs_bad_first_answer_with_one_retry(fresh_storage):
    _only_local_provider(fresh_storage)
    good = synth_mod.synthesize(fresh_storage, "g4", "sci")
    bad = json.loads(json.dumps(good))
    bad["objectives"][0]["type"] = "RATIO_BALANCE"  # not allowed for g4 science
    answers = [bad, good]
    calls = []
    router = router_mod.AIRouter(fresh_storage, transport=_transport(lambda: answers[len(calls) - 1], calls))
    result = await author_mod.author_quest(router, fresh_storage, "الفلزات توصل الكهرباء", grade_id="g4", subject_id="sci")
    assert len(calls) == 2 and len(result["attempts"]) == 2 and result["attempts"][0]["errors"]
    kinds = [row["request_kind"] for row in _ledger(fresh_storage)]
    assert kinds == ["quest_author", "quest_repair"]


async def test_author_fails_after_single_retry(fresh_storage):
    _only_local_provider(fresh_storage)
    bad = synth_mod.synthesize(fresh_storage, "g4", "sci")
    bad["objectives"][0]["type"] = "RATIO_BALANCE"
    calls = []
    router = router_mod.AIRouter(fresh_storage, transport=_transport(lambda: bad, calls))
    with pytest.raises(author_mod.AuthorFailure):
        await author_mod.author_quest(router, fresh_storage, "درس", grade_id="g4", subject_id="sci")
    assert len(calls) == 2


# ---------------------------------------------------------------- Layer 3
async def test_modes(fresh_storage):
    config_store.ensure_config(fresh_storage)
    with fresh_storage._tx() as conn:
        conn.execute("UPDATE ai_provider_config SET is_enabled = 0")
    _only_local_provider(fresh_storage)
    quest = synth_mod.synthesize(fresh_storage, "g4", "sci")
    router = router_mod.AIRouter(fresh_storage, transport=_transport(lambda: quest))
    config_store.set_ai_mode(fresh_storage, "LOCAL_ONLY")
    assert (await router.complete("p1"))["provider_id"] == "ollama_t"
    config_store.set_ai_mode(fresh_storage, "ZERO_AI_EMERGENCY")
    with pytest.raises(router_mod.AIDisabled):
        await router.complete("p2")
    config_store.set_ai_mode(fresh_storage, "HYBRID_AUTO")
    assert (await router.complete("p3"))["provider_id"] == "ollama_t"


async def test_singleflight_coalesces_duplicates(fresh_storage):
    _only_local_provider(fresh_storage)
    calls = []
    router = router_mod.AIRouter(fresh_storage, transport=_transport(lambda: {"a": 1}, calls, delay=0.2))
    results = await asyncio.gather(*[router.complete("same prompt", school_id="s1") for _ in range(5)])
    assert len(calls) == 1 and router.coalesced == 4
    assert all(r["json"] == {"a": 1} for r in results)
    assert len([r for r in _ledger(fresh_storage) if r["status"] == "ok"]) == 1


async def test_circuit_breaker_opens_and_fails_over(fresh_storage):
    _only_local_provider(fresh_storage, pid="primary", priority=1)
    _add = fresh_storage
    with _add._tx() as conn:
        conn.execute("INSERT INTO ai_provider_config(provider_id,kind,display_name,base_url,model,api_key_env,priority,max_concurrency,"
                     "monthly_usd_cap,timeout_sec,is_enabled,updated_at) VALUES('backup','openai_compatible','B','http://backup.test','m2','',2,2,0,10,1,?)", (time.time(),))
        conn.execute("INSERT INTO ai_model_pricing(provider_id,model,usd_per_1m_input,usd_per_1m_output) VALUES('backup','m2',0,0)")
    hits = {"primary": 0, "backup": 0}

    async def handler(request):
        who = "primary" if "llm.test" in str(request.url) else "backup"
        hits[who] += 1
        if who == "primary":
            return httpx.Response(500, text="down")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})
    breaker = router_mod.CircuitBreaker(threshold=2, window=60, cooldown=30)
    router = router_mod.AIRouter(fresh_storage, transport=httpx.MockTransport(handler), breaker=breaker)
    for i in range(4):
        out = await router.complete(f"prompt {i}")
        assert out["provider_id"] == "backup"
    assert hits["primary"] == 2  # breaker opened after 2 failures, later calls skip primary
    assert breaker.is_open("primary")
    statuses = [r["status"] for r in _ledger(fresh_storage) if r["provider_id"] == "primary"]
    assert statuses and set(statuses) == {"error"}


def test_breaker_half_open_after_cooldown():
    now = [0.0]
    breaker = router_mod.CircuitBreaker(threshold=2, window=10, cooldown=5, clock=lambda: now[0])
    breaker.record_failure("p"); breaker.record_failure("p")
    assert not breaker.allow("p")
    now[0] = 6
    assert breaker.allow("p")
    breaker.record_success("p")
    assert breaker.allow("p")


async def test_budget_cap_and_ledger_cost(fresh_storage):
    _only_local_provider(fresh_storage, cap=0.0001, price=(1000.0, 1000.0))
    router = router_mod.AIRouter(fresh_storage, transport=_transport(lambda: {"a": 1}))
    with pytest.raises((router_mod.BudgetExceeded, router_mod.NoProviderAvailable)):
        await router.complete("x" * 4000)
    _only_local_provider(fresh_storage, cap=5.0, price=(1.0, 2.0))
    router = router_mod.AIRouter(fresh_storage, transport=_transport(lambda: {"a": 1}))
    await router.complete("hello", school_id="school-1")
    row = _ledger(fresh_storage)[-1]
    assert row["status"] == "ok" and row["school_id"] == "school-1" and row["input_tokens"] > 0 and row["usd_cost"] > 0


# ---------------------------------------------------------------- API
async def test_generate_modes_and_credit_release(client, fresh_storage):
    school = await make_school(client, "gm")
    admin = await admin_headers(client)
    assert (await client.put("/api/v1/super-admin/ai/mode", headers=admin, json={"mode": "ZERO_AI_EMERGENCY"})).status_code == 200
    body = {"lesson_text": "الفلزات", "subject_id": "sci", "grade_id": "g4"}
    response = await client.post("/api/v1/quest/generate", headers=school["headers"], json=body)
    assert response.status_code == 503
    await client.put("/api/v1/super-admin/ai/mode", headers=admin, json={"mode": "HYBRID_AUTO"})
    before = (await client.get("/api/v1/school/entitlements", headers=school["headers"])).json()
    assert (await client.post("/api/v1/quest/generate", headers=school["headers"], json=body)).status_code == 503
    assert (await client.get("/api/v1/school/entitlements", headers=school["headers"])).json() == before


async def test_super_admin_pricing_and_provider_test(client, fresh_storage):
    admin = await admin_headers(client)
    providers = (await client.get("/api/v1/super-admin/ai/providers", headers=admin)).json()
    items = providers["providers"] if isinstance(providers, dict) else providers
    pid = items[0]["provider_id"]
    model = items[0]["model"]
    put = await client.put("/api/v1/super-admin/ai/pricing", headers=admin,
                           json={"provider_id": pid, "model": model, "usd_per_1m_input": 0.5, "usd_per_1m_output": 1.5})
    assert put.status_code == 200 and put.json()["pricing"]["usd_per_1m_output"] == 1.5
    assert (await client.put("/api/v1/super-admin/ai/pricing", headers=admin,
                             json={"provider_id": "nope", "model": "x", "usd_per_1m_input": 0, "usd_per_1m_output": 0})).status_code == 404
    _only_local_provider(fresh_storage, base_url="http://127.0.0.1:9", pid="dead")
    ai_engine.reset_router()
    result = await asyncio.to_thread(lambda: None)
    probe = await client.post("/api/v1/super-admin/ai/providers/dead/test", headers=admin)
    assert probe.status_code == 200 and probe.json()["healthy"] is False
    assert any(r["request_kind"] == "health_test" and r["status"] == "error" for r in _ledger(fresh_storage))
    assert (await client.post("/api/v1/super-admin/ai/providers/missing/test", headers=admin)).status_code == 404
    usage = await client.get("/api/v1/super-admin/ai/usage", headers=admin)
    assert usage.status_code == 200
