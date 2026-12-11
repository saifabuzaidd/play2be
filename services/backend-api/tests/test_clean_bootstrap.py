from app.services.storage import Storage


def test_fresh_database_has_no_synthetic_user_or_school_rows(tmp_path):
    storage = Storage(tmp_path / "fresh.db")
    try:
        assert storage.teachers() == []
        assert storage.classrooms() == []
        assert storage.roster() == []
        assert storage.list_quests() == []
        # Static curriculum catalogs may be initialized; these are not user identities.
        assert [row["name"] for row in storage.grades()] == [
            "الصف الرابع الابتدائي",
            "الصف الخامس الابتدائي",
            "الصف السادس الابتدائي",
            "الصف الأول الإعدادي",
        ]
        assert storage.subjects()
    finally:
        storage.close()


def test_grade_level_catalog_can_be_extended_by_activation_without_schema_change(tmp_path):
    storage = Storage(tmp_path / "grades.db")
    try:
        storage.set_grade_level_active("g7", False)
        assert [row["grade_id"] for row in storage.grades()] == ["g4", "g5", "g6"]
        assert storage.get_grade("g7") is None
        storage.set_grade_level_active("g7", True)
        assert [row["grade_id"] for row in storage.grades()] == ["g4", "g5", "g6", "g7"]
    finally:
        storage.close()
