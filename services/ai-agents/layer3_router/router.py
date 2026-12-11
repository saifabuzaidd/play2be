"""Layer 3 - multi-provider async AI router.

Reads ``ai_provider_config`` / ``ai_model_pricing`` / ``global_ai_mode`` from the database on every call, so operator changes in the
super-admin portal take effect immediately. Features: per-provider concurrency semaphore, rolling-window circuit breaker, in-memory
singleflight coalescing of identical in-flight prompts, atomic monthly USD pre-reservation and a per-request ``ai_usage_ledger`` row.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
from collections import deque
from typing import Any

import httpx

MODES = ("HYBRID_AUTO", "LOCAL_ONLY", "ZERO_AI_EMERGENCY")
OUTPUT_TOKEN_BUDGET = 4096


class AIError(RuntimeError):
    code = "ai_error"


class AIDisabled(AIError):
    code = "ai_disabled"


class NoProviderAvailable(AIError):
    code = "no_provider"


class BudgetExceeded(AIError):
    code = "budget_exceeded"


class ProviderFailure(AIError):
    code = "provider_failure"


def _month_key(ts: float | None = None) -> str:
    return time.strftime("%Y-%m", time.gmtime(ts or time.time()))


def estimate_tokens(text: str) -> int:
    """Conservative token estimate (Arabic averages roughly 2.5 characters per token)."""
    return max(1, int(len(text) / 2.5))


def extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ProviderFailure("model response did not contain a JSON object") from None
        try:
            value = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ProviderFailure(f"model response JSON is malformed: {exc}") from exc
    if not isinstance(value, dict):
        raise ProviderFailure("model response JSON is not an object")
    return value


class CircuitBreaker:
    """Opens after ``threshold`` failures inside ``window`` seconds; half-opens after ``cooldown`` seconds."""

    def __init__(self, threshold: int = 3, window: float = 60.0, cooldown: float = 30.0, clock=time.monotonic):
        self.threshold, self.window, self.cooldown, self.clock = threshold, window, cooldown, clock
        self._failures: dict[str, deque[float]] = {}
        self._opened_at: dict[str, float] = {}

    def allow(self, provider_id: str) -> bool:
        opened = self._opened_at.get(provider_id)
        if opened is None:
            return True
        if self.clock() - opened >= self.cooldown:
            self._opened_at.pop(provider_id, None)  # half-open: allow one trial request
            self._failures.pop(provider_id, None)
            return True
        return False

    def record_failure(self, provider_id: str) -> None:
        now = self.clock()
        window = self._failures.setdefault(provider_id, deque())
        window.append(now)
        while window and now - window[0] > self.window:
            window.popleft()
        if len(window) >= self.threshold:
            self._opened_at[provider_id] = now

    def record_success(self, provider_id: str) -> None:
        self._failures.pop(provider_id, None)
        self._opened_at.pop(provider_id, None)

    def is_open(self, provider_id: str) -> bool:
        return provider_id in self._opened_at and not self.allow(provider_id) is True


class AIRouter:
    def __init__(self, storage, *, transport: httpx.AsyncBaseTransport | None = None, breaker: CircuitBreaker | None = None):
        self.storage = storage
        self.transport = transport
        self.breaker = breaker or CircuitBreaker()
        self._semaphores: dict[tuple[str, int], asyncio.Semaphore] = {}
        self._inflight: dict[str, asyncio.Future] = {}
        self.coalesced = 0

    # ---- configuration (always read from the DB) -------------------------------------------------------
    def mode(self) -> str:
        row = self.storage._one("SELECT mode FROM global_ai_mode WHERE slot = 1")
        return row["mode"] if row else "HYBRID_AUTO"

    def providers(self, mode: str) -> list[dict[str, Any]]:
        rows = self.storage._all("SELECT * FROM ai_provider_config WHERE is_enabled = 1 ORDER BY priority, provider_id")
        usable = []
        for row in rows:
            if mode == "LOCAL_ONLY" and row["kind"] != "openai_compatible":
                continue
            key_env = row.get("api_key_env") or ""
            if row["kind"] == "gemini" and not os.getenv(key_env or "GEMINI_API_KEY", "").strip():
                continue
            usable.append(row)
        return usable

    def pricing(self, provider_id: str, model: str) -> tuple[float, float]:
        row = self.storage._one("SELECT usd_per_1m_input, usd_per_1m_output FROM ai_model_pricing WHERE provider_id=? AND model=?", (provider_id, model))
        return (float(row["usd_per_1m_input"]), float(row["usd_per_1m_output"])) if row else (0.0, 0.0)

    @staticmethod
    def _cost(price: tuple[float, float], tokens_in: int, tokens_out: int) -> float:
        return round(tokens_in * price[0] / 1_000_000 + tokens_out * price[1] / 1_000_000, 8)

    # ---- atomic reservation ---------------------------------------------------------------------------------
    def reserve(self, provider: dict[str, Any], prompt: str, school_id: str | None, kind: str) -> tuple[int, float]:
        price = self.pricing(provider["provider_id"], provider["model"])
        estimate = self._cost(price, estimate_tokens(prompt), OUTPUT_TOKEN_BUDGET)
        cap = float(provider["monthly_usd_cap"])
        month = _month_key()
        with self.storage._tx() as conn:
            spent = conn.execute(
                "SELECT COALESCE(SUM(usd_cost),0) AS s FROM ai_usage_ledger WHERE provider_id=? AND month_key=? AND status IN ('ok','reserved')",
                (provider["provider_id"], month),
            ).fetchone()["s"]
            if estimate > 0 and (cap <= 0 or spent + estimate > cap):
                raise BudgetExceeded(f"monthly USD cap reached for provider {provider['provider_id']}")
            conn.execute(
                "INSERT INTO ai_usage_ledger(created_at,month_key,provider_id,model,school_id,request_kind,status,input_tokens,output_tokens,usd_cost,latency_ms) "
                "VALUES(?,?,?,?,?,?,'reserved',0,0,?,0)",
                (time.time(), month, provider["provider_id"], provider["model"], school_id, kind, estimate),
            )
            ledger_id = conn.execute("SELECT MAX(id) AS i FROM ai_usage_ledger").fetchone()["i"]
        return int(ledger_id), estimate

    def settle(self, ledger_id: int, *, status: str, tokens_in: int, tokens_out: int, usd: float, latency_ms: int, error: str | None = None) -> None:
        with self.storage._tx() as conn:
            conn.execute(
                "UPDATE ai_usage_ledger SET status=?, input_tokens=?, output_tokens=?, usd_cost=?, latency_ms=?, error_message=? WHERE id=?",
                (status, tokens_in, tokens_out, usd, latency_ms, (error or "")[:300] or None, ledger_id),
            )

    # ---- provider calls -----------------------------------------------------------------------------------------
    async def _call(self, provider: dict[str, Any], prompt: str, temperature: float) -> tuple[dict[str, Any], int, int]:
        timeout = float(provider["timeout_sec"])
        base = provider["base_url"].rstrip("/")
        async with httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
            if provider["kind"] == "gemini":
                key = os.getenv(provider.get("api_key_env") or "GEMINI_API_KEY", "").strip()
                response = await client.post(
                    f"{base}/models/{provider['model']}:generateContent",
                    headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                    json={"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                          "generationConfig": {"responseMimeType": "application/json", "temperature": temperature}},
                )
                if response.status_code != 200:
                    raise ProviderFailure(f"{provider['provider_id']} HTTP {response.status_code}")
                data = response.json()
                try:
                    text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                except (KeyError, IndexError, TypeError) as exc:
                    raise ProviderFailure("Gemini response had no candidates") from exc
                usage = data.get("usageMetadata") or {}
                return extract_json(text), int(usage.get("promptTokenCount") or estimate_tokens(prompt)), int(usage.get("candidatesTokenCount") or estimate_tokens(text))
            headers = {"Content-Type": "application/json"}
            key = os.getenv(provider.get("api_key_env") or "", "").strip() if provider.get("api_key_env") else ""
            if key:
                headers["Authorization"] = f"Bearer {key}"
            response = await client.post(
                f"{base}/chat/completions", headers=headers,
                json={"model": provider["model"], "temperature": temperature, "response_format": {"type": "json_object"},
                      "messages": [{"role": "user", "content": prompt}]},
            )
            if response.status_code != 200:
                raise ProviderFailure(f"{provider['provider_id']} HTTP {response.status_code}")
            data = response.json()
            try:
                text = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ProviderFailure("OpenAI-compatible response had no choices") from exc
            usage = data.get("usage") or {}
            return extract_json(text), int(usage.get("prompt_tokens") or estimate_tokens(prompt)), int(usage.get("completion_tokens") or estimate_tokens(text))

    def _semaphore(self, provider: dict[str, Any]) -> asyncio.Semaphore:
        key = (provider["provider_id"], int(provider["max_concurrency"]))
        if key not in self._semaphores:
            self._semaphores[key] = asyncio.Semaphore(max(1, int(provider["max_concurrency"])))
        return self._semaphores[key]

    async def _route(self, prompt: str, school_id: str | None, kind: str, temperature: float) -> dict[str, Any]:
        mode = self.mode()
        if mode == "ZERO_AI_EMERGENCY":
            raise AIDisabled("AI generation is disabled by the platform operator")
        candidates = [p for p in self.providers(mode) if self.breaker.allow(p["provider_id"])]
        if not candidates:
            raise NoProviderAvailable("no AI provider is configured, enabled and healthy")
        last_error: Exception | None = None
        for provider in candidates:
            try:
                ledger_id, _ = self.reserve(provider, prompt, school_id, kind)
            except BudgetExceeded as exc:
                last_error = exc
                continue
            started = time.monotonic()
            try:
                async with self._semaphore(provider):
                    doc, tokens_in, tokens_out = await self._call(provider, prompt, temperature)
            except (ProviderFailure, httpx.HTTPError, asyncio.TimeoutError) as exc:
                self.breaker.record_failure(provider["provider_id"])
                self.settle(ledger_id, status="error", tokens_in=0, tokens_out=0, usd=0.0,
                            latency_ms=int((time.monotonic() - started) * 1000), error=f"{exc.__class__.__name__}: {exc}")
                last_error = exc
                continue
            price = self.pricing(provider["provider_id"], provider["model"])
            self.breaker.record_success(provider["provider_id"])
            self.settle(ledger_id, status="ok", tokens_in=tokens_in, tokens_out=tokens_out, usd=self._cost(price, tokens_in, tokens_out),
                        latency_ms=int((time.monotonic() - started) * 1000))
            return {"json": doc, "provider_id": provider["provider_id"], "model": provider["model"], "input_tokens": tokens_in, "output_tokens": tokens_out}
        if isinstance(last_error, BudgetExceeded):
            raise last_error
        raise ProviderFailure(f"all AI providers failed: {last_error}")

    async def complete(self, prompt: str, *, school_id: str | None = None, kind: str = "quest_author", temperature: float = 0.6) -> dict[str, Any]:
        """Singleflight: identical concurrent prompts share one upstream call (and one ledger row)."""
        key = hashlib.sha256(f"{self.mode()}|{kind}|{temperature}|{prompt}".encode("utf-8")).hexdigest()
        existing = self._inflight.get(key)
        if existing is not None:
            self.coalesced += 1
            return dict(await asyncio.shield(existing))
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        try:
            result = await self._route(prompt, school_id, kind, temperature)
            future.set_result(result)
            return dict(result)
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()  # mark retrieved so un-awaited futures do not warn
            raise
        finally:
            self._inflight.pop(key, None)


class _LoopThread:
    """A single persistent event loop so semaphores/singleflight work across synchronous FastAPI worker threads."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="p2b-ai-loop", daemon=True)
        self.thread.start()

    def run(self, coro, timeout: float = 240.0):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)


_loop_thread: _LoopThread | None = None
_loop_lock = threading.Lock()


def run_sync(coro, timeout: float = 240.0):
    global _loop_thread
    with _loop_lock:
        if _loop_thread is None:
            _loop_thread = _LoopThread()
    return _loop_thread.run(coro, timeout)
