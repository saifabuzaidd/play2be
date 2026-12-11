from __future__ import annotations

import hashlib
import time

import pytest

from app.services.platform_service import PlatformService, Session
from app.services.storage import ConflictError, Storage


@pytest.fixture()
def platform(tmp_path):
    storage = Storage(tmp_path / "platform.db")
    service = PlatformService(storage, code_pepper=b"p" * 48, device_secret=b"d" * 48, super_admin_password="test-admin-password-strong")
    yield storage, service
    storage.close()


def _setup_school(service):
    created = service.create_school(
        school_name="مدرسة الاختبار", governorate="الجيزة", city="الجيزة", school_type="government",
        principal_name="مدير المدرسة", login_name="principal", password="school-password-123",
    )
    principal_auth = service.principal_login("principal", "school-password-123")
    assert principal_auth
    principal = service.resolve_session(principal_auth["access_token"])
    return created, principal


def test_complete_identity_and_lab_flow(platform):
    storage, service = platform
    school, principal = _setup_school(service)
    assert school["school"]["plan"] == "FREE_TRIAL"
    assert storage.teachers() == []

    registered = service.teacher_register(school["teacher_invite_code"], "معلم علوم", "teacher1", "teacher-password-123")
    assert registered["status"] == "PENDING_APPROVAL"
    assert service.teacher_login("teacher1", "teacher-password-123") is None

    classroom = service.create_classroom(principal, name="علوم رابعة أ", grade_id="g4", subject_id="sci", section="A")
    assert classroom["classroom"]["grade_name"] == "الصف الرابع الابتدائي"
    teacher_id = registered["teacher_id"]
    service.approve_teacher(principal.subject_id, teacher_id, [classroom["classroom"]["classroom_id"]])
    teacher_auth = service.teacher_login("teacher1", "teacher-password-123")
    assert teacher_auth
    teacher = service.resolve_session(teacher_auth["access_token"])

    issued = service.issue_student_credentials(teacher, classroom["classroom"]["classroom_id"], "طالب تجريبي")
    assert issued["access_code"].startswith("P2B-") and len(issued["pin"]) == 4
    fingerprint = hashlib.sha256(b"device-one").hexdigest()
    student_auth = service.student_login(issued["access_code"], issued["pin"], fingerprint)
    assert student_auth["status"] == "AUTHENTICATED"
    with pytest.raises(PermissionError, match="device_locked"):
        service.student_login(issued["access_code"], issued["pin"], hashlib.sha256(b"device-two").hexdigest())

    parent = service.parent_register(
        school["parent_invite_code"], classroom["class_code"], issued["access_code"],
        display_name="ولي أمر", login_name="guardian1", password="guardian-password-123",
    )
    assert parent["status"] == "PENDING_APPROVAL"
    service.decide_guardian(principal.subject_id, parent["guardian_id"], True)
    assert service.guardian_login("guardian1", "guardian-password-123")

    lab = service.start_lab_session(teacher, classroom["classroom"]["classroom_id"])
    assert 44 * 60 < lab["expires_at"] - time.time() <= 45 * 60
    pending = service.student_login(issued["access_code"], issued["pin"], fingerprint, lab_pin=lab["pin"])
    assert pending["status"] == "PENDING_APPROVAL"
    checkins = service.pending_lab_checkins(teacher, lab["lab_id"])
    assert len(checkins) == 1
    service.decide_lab_checkin(teacher, lab["lab_id"], checkins[0]["checkin_id"], True)
    lab_auth = service.poll_lab_checkin(pending["ticket"])
    assert lab_auth["status"] == "AUTHENTICATED"
    assert service.resolve_session(lab_auth["access_token"]).role == "student_lab"

    entitlement = service.entitlements(school["school"]["school_id"])
    assert entitlement["worlds"] == ["world_1"]; assert entitlement["plan"] == "FREE_TRIAL"
    assert entitlement["monthly_ai_limit"] == 3
    for _ in range(3):
        service.consume_ai_credit(school["school"]["school_id"])
    with pytest.raises(ConflictError, match="quota"):
        service.consume_ai_credit(school["school"]["school_id"])


def test_all_three_parent_codes_are_rejected_before_any_database_query(platform, monkeypatch):
    storage, service = platform
    def unexpected_lookup(*_args, **_kwargs):
        raise AssertionError("database lookup occurred before checksums were validated")
    monkeypatch.setattr(storage, "_one", unexpected_lookup)
    with pytest.raises(ValueError, match="checksum"):
        service.parent_register("PAR-2222-2222-2", "CLS-2222-2", "P2B-2222-2222-2",
                                display_name="Parent", login_name="p", password="parent-password-123")
