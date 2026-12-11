from __future__ import annotations

import re

import pytest

from app.services.code_service import (
    CODE_ALPHABET,
    FailedAttemptLimiter,
    code_digest,
    generate_code,
    hash_pin,
    new_student_pin,
    require_valid_code,
    validate_code,
    verify_pin,
)


@pytest.mark.parametrize(
    ("prefix", "pattern"),
    [
        ("TCH", r"^TCH-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]$"),
        ("PAR", r"^PAR-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]$"),
        ("CLS", r"^CLS-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]$"),
        ("P2B", r"^P2B-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]$"),
    ],
)
def test_code_layout_is_unambiguous_and_checksum_valid(prefix, pattern):
    code = generate_code(prefix)
    assert re.fullmatch(pattern, code)
    assert not any(c in "0O1IL" for c in "".join(code.split("-")[1:]))
    assert validate_code(code, prefix)
    assert validate_code(code.lower(), prefix)


def test_checksum_and_prefix_are_checked_before_lookup():
    code = generate_code("TCH")
    last = CODE_ALPHABET[(CODE_ALPHABET.index(code[-1]) + 1) % len(CODE_ALPHABET)]
    corrupted = code[:-1] + last
    assert not validate_code(corrupted, "TCH")
    assert not validate_code(code, "PAR")
    with pytest.raises(ValueError):
        require_valid_code(corrupted, "TCH")


def test_code_digest_requires_key_and_is_deterministic():
    code = generate_code("CLS")
    assert code_digest(code, b"k" * 32) == code_digest(code.lower(), b"k" * 32)
    assert code_digest(code, b"k" * 32) != code_digest(code, b"z" * 32)
    with pytest.raises(ValueError):
        code_digest(code, b"short")


def test_student_pin_is_four_digits_and_stored_as_salted_hash():
    pin = new_student_pin()
    assert re.fullmatch(r"\d{4}", pin)
    salt, digest = hash_pin(pin)
    assert pin not in salt and pin not in digest
    assert verify_pin(pin, salt, digest)
    assert not verify_pin("0000" if pin != "0000" else "0001", salt, digest)
    with pytest.raises(ValueError):
        hash_pin("12ab")


def test_attempt_limiter_allows_five_failures_then_blocks_and_expires():
    now = [1000.0]
    limiter = FailedAttemptLimiter(clock=lambda: now[0])
    for _ in range(5):
        assert limiter.allowed("127.0.0.1")
        limiter.record_failure("127.0.0.1")
    assert not limiter.allowed("127.0.0.1")
    now[0] += 601
    assert limiter.allowed("127.0.0.1")
