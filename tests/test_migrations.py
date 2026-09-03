from pathlib import Path

import pytest

from job_workbench.database import connect
from job_workbench.migration import (
    MigrationChecksumError,
    MigrationError,
    apply_migrations,
)


EXPECTED_TABLES = {
    "schema_migrations",
    "candidate_profiles",
    "career_preferences",
    "experiences",
    "projects",
    "skills",
    "skill_evidence",
    "source_documents",
    "content_evidence_links",
    "role_families",
    "role_directions",
    "job_code_sequence",
    "job_descriptions",
    "active_job_state",
    "job_description_versions",
    "job_structure_versions",
    "job_requirements",
    "job_match_versions",
    "job_requirement_matches",
    "requirement_evidence_links",
}


def test_fresh_database_applies_all_profile_tables(tmp_path: Path) -> None:
    database_path = tmp_path / "fresh.db"
    assert apply_migrations(database_path) == [1, 2, 3, 4, 5]
    connection = connect(database_path)
    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert EXPECTED_TABLES <= tables
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        preference_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(career_preferences)"
            ).fetchall()
        }
        assert "office_mode_preference" in preference_columns
    finally:
        connection.close()


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    database_path = tmp_path / "repeat.db"
    assert apply_migrations(database_path) == [1, 2, 3, 4, 5]
    assert apply_migrations(database_path) == []
    connection = connect(database_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 5
    finally:
        connection.close()


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    (migrations_dir / "001_broken.sql").write_text(
        "CREATE TABLE rolled_back(id INTEGER PRIMARY KEY);\n"
        "INSERT INTO missing_table(id) VALUES (1);\n",
        encoding="utf-8",
    )
    database_path = tmp_path / "broken.db"
    with pytest.raises(MigrationError):
        apply_migrations(database_path, migrations_dir)
    connection = connect(database_path)
    try:
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name = 'rolled_back'"
            ).fetchone()
            is None
        )
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0
    finally:
        connection.close()


def test_modified_applied_migration_is_detected(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    migration = migrations_dir / "001_sample.sql"
    migration.write_text("CREATE TABLE sample(id INTEGER PRIMARY KEY);\n", encoding="utf-8")
    database_path = tmp_path / "checksum.db"
    apply_migrations(database_path, migrations_dir)
    migration.write_text(
        "CREATE TABLE sample(id INTEGER PRIMARY KEY, name TEXT);\n", encoding="utf-8"
    )
    with pytest.raises(MigrationChecksumError, match="内容发生变化"):
        apply_migrations(database_path, migrations_dir)


def test_line_ending_conversion_does_not_change_checksum(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    migration = migrations_dir / "001_portable.sql"
    migration.write_bytes(b"CREATE TABLE portable(id INTEGER PRIMARY KEY);\n")
    database_path = tmp_path / "portable.db"
    apply_migrations(database_path, migrations_dir)
    migration.write_bytes(b"CREATE TABLE portable(id INTEGER PRIMARY KEY);\r\n")
    assert apply_migrations(database_path, migrations_dir) == []
