"""Server-side Gemini client. The API key never leaves the backend process."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.config import Settings


class GeminiError(RuntimeError):
    pass


class GeminiNotConfigured(GeminiError):
    pass


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json(text: str) -> dict[str, Any]:
    """Parse a model response that should be JSON, tolerating code fences or leading prose."""
    cleaned = _FENCE_RE.sub("", text.strip())
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise GeminiError("model response did not contain a JSON object")
        try:
            value = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise GeminiError(f"model response JSON is malformed: {exc}") from exc
    if not isinstance(value, dict):
        raise GeminiError("model response JSON is not an object")
    return value


class GeminiClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._transport = transport

    def generate_json(self, prompt: str, *, temperature: float = 0.6) -> dict[str, Any]:
        if not self.settings.gemini_api_key:
            raise GeminiNotConfigured("GEMINI_API_KEY is not configured on the server")
        url = f"{self.settings.gemini_base_url}/models/{self.settings.gemini_model}:generateContent"
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": temperature},
        }
        headers = {"x-goog-api-key": self.settings.gemini_api_key, "Content-Type": "application/json"}
        try:
            with httpx.Client(timeout=self.settings.gemini_timeout_sec, transport=self._transport) as client:
                response = client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise GeminiError(f"Gemini request failed: {exc.__class__.__name__}") from exc
        if response.status_code != 200:
            # Do not echo headers; the body from Google never contains our key.
            raise GeminiError(f"Gemini HTTP {response.status_code}: {response.text[:300]}")
        data = response.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("Gemini response had no candidates") from exc
        return extract_json(text)
