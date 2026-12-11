"""Opaque, human-transcribable access codes and basic brute-force controls.

The requested format excludes every commonly confused character (0/O/1/I/L).
That leaves a 30-symbol Crockford-compatible subset rather than all 32 symbols;
we deliberately prefer unambiguous transcription over claiming a full radix-32 set.
Codes are checksummed for early typo rejection, then keyed-hashed before persistence.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque

# Crockford characters with 0, O, 1, I, and L excluded as requested.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_VALUE = {character: index for index, character in enumerate(CODE_ALPHABET)}
_CODE_LAYOUTS: dict[str, tuple[int, ...]] = {
    "TCH": (4, 4),
    "PAR": (4, 4),
    "CLS": (4,),
    "P2B": (4, 4),
}
_CODE_BODY = rf"[{re.escape(CODE_ALPHABET)}]"


def _compute_checksum(prefix: str, payload: str) -> str:
    """Return a deterministic weighted modulo check character for a code payload."""
    material = f"{prefix.upper()}{payload.upper()}"
    accumulator = 0
    for position, char in enumerate(material, start=1):
        # Prefix letters are outside the encoded payload alphabet in some formats
        # (notably CLS); their ASCII values are included in the checksum domain.
        value = _CODE_VALUE.get(char, ord(char) % len(CODE_ALPHABET))
        accumulator = (accumulator + position * (value + 1)) % len(CODE_ALPHABET)
    return CODE_ALPHABET[accumulator]


def generate_code(prefix: str) -> str:
    """Generate TCH/PAR/CLS/P2B code with the exact requested grouping and checksum."""
    prefix = prefix.upper()
    groups = _CODE_LAYOUTS.get(prefix)
    if groups is None:
        raise ValueError(f"unsupported code prefix: {prefix}")
    parts = ["".join(secrets.choice(CODE_ALPHABET) for _ in range(size)) for size in groups]
    payload = "".join(parts)
    return f"{prefix}-{'-'.join(parts)}-{_compute_checksum(prefix, payload)}"


def normalize_code(raw_code: str) -> str:
    """Normalize separators/case only; never aliases ambiguous characters."""
    return str(raw_code).strip().upper()


def validate_code(raw_code: str, expected_prefix: str | None = None) -> bool:
    """Validate shape, safe alphabet, and checksum without accessing persistence."""
    code = normalize_code(raw_code)
    if not code:
        return False
    prefixes = (expected_prefix.upper(),) if expected_prefix else tuple(_CODE_LAYOUTS)
    for prefix in prefixes:
        groups = _CODE_LAYOUTS.get(prefix)
        if groups is None:
            continue
        pattern = "-".join([rf"{prefix}", *[rf"{_CODE_BODY}{{{size}}}" for size in groups], _CODE_BODY])
        match = re.fullmatch(pattern, code)
        if not match:
            continue
        payload_parts = code.split("-")[1:-1]
        payload = "".join(payload_parts)
        if hmac.compare_digest(_compute_checksum(prefix, payload), code.rsplit("-", 1)[1]):
            return True
    return False


def require_valid_code(raw_code: str, expected_prefix: str | None = None) -> str:
    """Return canonical code or reject before the caller performs any DB lookup."""
    code = normalize_code(raw_code)
    if not validate_code(code, expected_prefix):
        raise ValueError("invalid code or checksum")
    return code


def code_digest(code: str, pepper: str | bytes) -> str:
    """Keyed digest suitable for a database lookup; do not store raw access codes."""
    key = pepper.encode("utf-8") if isinstance(pepper, str) else pepper
    if len(key) < 32:
        raise ValueError("code digest pepper must contain at least 32 bytes")
    normalized = require_valid_code(code)
    return hmac.new(key, normalized.encode("ascii"), hashlib.sha256).hexdigest()


def new_student_pin() -> str:
    return f"{secrets.randbelow(10_000):04d}"


def hash_pin(pin: str, salt: bytes | None = None) -> tuple[str, str]:
    """PBKDF2-HMAC PIN storage with a fresh random per-record salt."""
    if not re.fullmatch(r"[0-9]{4}", str(pin)):
        raise ValueError("PIN must be exactly four digits")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt, 310_000, dklen=32)
    return base64.b64encode(salt).decode("ascii"), base64.b64encode(digest).decode("ascii")


def verify_pin(pin: str, salt_b64: str, digest_b64: str) -> bool:
    if not re.fullmatch(r"[0-9]{4}", str(pin)):
        return False
    try:
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", pin.encode("ascii"), salt, 310_000, dklen=32)
    return hmac.compare_digest(actual, expected)


def hash_device_fingerprint(client_fingerprint: str, secret: str | bytes) -> str:
    """Keyed-hash a client-provided already-hashed device identifier for storage."""
    value = str(client_fingerprint).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("device fingerprint must be a SHA-256 hex digest")
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    if len(key) < 32:
        raise ValueError("device fingerprint key must contain at least 32 bytes")
    return hmac.new(key, value.encode("ascii"), hashlib.sha256).hexdigest()


class FailedAttemptLimiter:
    """Thread-safe per-process sliding window; shared multi-worker deployments need Redis."""

    def __init__(self, max_failures: int = 5, window_seconds: float = 600.0, clock=time.monotonic):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, Deque[float]] = defaultdict(deque)

    def allowed(self, client_key: str) -> bool:
        now = self._clock()
        key = client_key or "unknown"
        with self._lock:
            attempts = self._failures[key]
            while attempts and now - attempts[0] >= self.window_seconds:
                attempts.popleft()
            if not attempts:
                self._failures.pop(key, None)
                return True
            return len(attempts) < self.max_failures

    def record_failure(self, client_key: str) -> None:
        now = self._clock()
        key = client_key or "unknown"
        with self._lock:
            attempts = self._failures[key]
            while attempts and now - attempts[0] >= self.window_seconds:
                attempts.popleft()
            attempts.append(now)

    def clear(self, client_key: str) -> None:
        with self._lock:
            self._failures.pop(client_key or "unknown", None)


failed_attempt_limiter = FailedAttemptLimiter()
