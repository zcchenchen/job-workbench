import io
import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from job_workbench.config import AppPaths
from job_workbench.profile.backup import (
    BackupIntegrityError,
    BackupSecurityError,
    MANIFEST_NAME,
    WorkbenchBackupService,
)
from job_workbench.profile.repository import ProfileRepository
from tests.test_data_transfer import _populate_profile


def _rewrite_zip(
    source: Path, *, mutate_name: str, replacement: bytes
) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(source, "r") as original, zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_DEFLATED
    ) as modified:
        for info in original.infolist():
            data = replacement if info.filename == mutate_name else original.read(info.filename)
            modified.writestr(info.filename, data)
    return output.getvalue()


def _build_valid_manifest_with_invalid_database(source: Path) -> bytes:
    with zipfile.ZipFile(source, "r") as original:
        contents = {
            info.filename: original.read(info.filename)
            for info in original.infolist()
        }
    invalid_database = b"this is not a sqlite database"
    contents["database/job_workbench.db"] = invalid_database
    manifest = json.loads(contents[MANIFEST_NAME].decode("utf-8"))
    database_hash = hashlib.sha256(invalid_database).hexdigest()
    manifest["database_sha256"] = database_hash
    for item in manifest["files"]:
        if item["relative_path"] == "database/job_workbench.db":
            item["size"] = len(invalid_database)
            item["sha256"] = database_hash
    contents[MANIFEST_NAME] = json.dumps(manifest).encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in contents.items():
            archive.writestr(name, content)
    return output.getvalue()


def test_zip_backup_contains_only_expected_data_and_valid_database(
    app_paths: AppPaths, tmp_path: Path
) -> None:
    _populate_profile(app_paths)
    (app_paths.logs_dir / "private.log").write_text("do not back up", encoding="utf-8")
    (app_paths.data_dir / ".env").write_text("API_KEY=secret", encoding="utf-8")
    result = WorkbenchBackupService(app_paths).create_backup()
    assert result.verified is True
    assert result.path.parent == app_paths.backups_dir
    assert result.path.name.startswith("CareerWorkbench_Backup_")
    with zipfile.ZipFile(result.path) as archive:
        names = set(archive.namelist())
        assert MANIFEST_NAME in names
        assert "database/job_workbench.db" in names
        assert any(name.startswith("profile/career_profile_") for name in names)
        assert any(name.startswith("source_files/") for name in names)
        assert not any(".env" in name or "logs/" in name for name in names)
        assert not any(name.startswith(("src/", "tests/", ".git/", ".venv/")) for name in names)
        database_copy = tmp_path / "backup.db"
        database_copy.write_bytes(archive.read("database/job_workbench.db"))
    connection = sqlite3.connect(database_copy)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM candidate_profiles").fetchone()[0] == 1
    finally:
        connection.close()


def test_manifest_and_all_sha256_values_are_verified(app_paths: AppPaths) -> None:
    _populate_profile(app_paths)
    service = WorkbenchBackupService(app_paths)
    result = service.create_backup()
    preview = service.preview_backup(result.path)
    assert preview.file_count == len(preview.manifest["files"])
    assert preview.database_sha256 == preview.manifest["database_sha256"]
    assert preview.contains_source_files is True


def test_modified_backup_file_fails_sha256_without_changing_current_data(
    app_paths: AppPaths,
) -> None:
    _populate_profile(app_paths, name="当前用户")
    service = WorkbenchBackupService(app_paths)
    result = service.create_backup()
    with zipfile.ZipFile(result.path) as archive:
        original_database = archive.read("database/job_workbench.db")
    tampered_database = (
        bytes([original_database[0] ^ 0xFF]) + original_database[1:]
    )
    tampered = _rewrite_zip(
        result.path,
        mutate_name="database/job_workbench.db",
        replacement=tampered_database,
    )
    with pytest.raises(BackupIntegrityError, match="SHA256"):
        service.restore_backup(tampered)
    assert ProfileRepository(app_paths.database_path).get_profile()["full_name"] == "当前用户"


def test_path_traversal_member_is_rejected(app_paths: AppPaths) -> None:
    malicious = io.BytesIO()
    with zipfile.ZipFile(malicious, "w") as archive:
        archive.writestr("../outside.txt", b"unsafe")
        archive.writestr(MANIFEST_NAME, json.dumps({}))
    with pytest.raises(BackupSecurityError, match="路径"):
        WorkbenchBackupService(app_paths).preview_backup(malicious.getvalue())
    assert not (app_paths.data_dir.parent / "outside.txt").exists()


def test_program_or_configuration_member_is_rejected(app_paths: AppPaths) -> None:
    malicious = io.BytesIO()
    with zipfile.ZipFile(malicious, "w") as archive:
        archive.writestr("src/unsafe.py", b"print('unsafe')")
        archive.writestr(MANIFEST_NAME, json.dumps({}))
    with pytest.raises(BackupSecurityError, match="不允许"):
        WorkbenchBackupService(app_paths).preview_backup(malicious.getvalue())


def test_corrupted_zip_restore_does_not_change_database(app_paths: AppPaths) -> None:
    _populate_profile(app_paths, name="保留用户")
    with pytest.raises(BackupIntegrityError):
        WorkbenchBackupService(app_paths).restore_backup(b"not-a-zip")
    assert ProfileRepository(app_paths.database_path).get_profile()["full_name"] == "保留用户"


def test_invalid_sqlite_restore_fails_after_auto_backup_and_keeps_current_data(
    app_paths: AppPaths,
) -> None:
    _populate_profile(app_paths, name="数据库校验前")
    service = WorkbenchBackupService(app_paths)
    valid_backup = service.create_backup()
    invalid_database_backup = _build_valid_manifest_with_invalid_database(
        valid_backup.path
    )
    with pytest.raises(BackupIntegrityError, match="SQLite"):
        service.restore_backup(invalid_database_backup)
    assert any("AutoBeforeRestore" in path.name for path in service.list_backups())
    assert ProfileRepository(app_paths.database_path).get_profile()["full_name"] == "数据库校验前"


def test_successful_restore_recovers_database_and_attachments(
    app_paths: AppPaths,
) -> None:
    ids = _populate_profile(app_paths, name="备份时用户")
    repository = ProfileRepository(app_paths.database_path)
    document = repository.get_source_document(ids["document_id"])
    source_path = app_paths.data_dir / document["stored_relative_path"]
    original_content = source_path.read_bytes()
    service = WorkbenchBackupService(app_paths)
    backup = service.create_backup()

    repository.update_profile(ids["profile_id"], {"full_name": "恢复前被修改"})
    source_path.write_bytes(b"changed")
    result = service.restore_backup(backup.path)

    assert result.database_integrity == "ok"
    assert result.automatic_backup_path.is_file()
    assert "AutoBeforeRestore" in result.automatic_backup_path.name
    restored_repository = ProfileRepository(app_paths.database_path)
    assert restored_repository.get_profile()["full_name"] == "备份时用户"
    restored_document = restored_repository.get_source_document(ids["document_id"])
    restored_path = app_paths.data_dir / restored_document["stored_relative_path"]
    assert restored_path.read_bytes() == original_content


def test_backup_rejects_manifest_with_extra_unlisted_file(
    app_paths: AppPaths,
) -> None:
    _populate_profile(app_paths)
    service = WorkbenchBackupService(app_paths)
    result = service.create_backup()
    output = io.BytesIO()
    with zipfile.ZipFile(result.path, "r") as original, zipfile.ZipFile(
        output, "w"
    ) as modified:
        for info in original.infolist():
            modified.writestr(info.filename, original.read(info.filename))
        modified.writestr("source_files/unlisted.txt", b"not in manifest")
    with pytest.raises(BackupIntegrityError, match="清单之外"):
        service.preview_backup(output.getvalue())
