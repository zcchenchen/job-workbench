import io
import json
import zipfile

import pytest

from job_workbench.config import AppPaths
from job_workbench.profile.backup import (
    BackupSecurityError,
    MANIFEST_NAME,
    WorkbenchBackupService,
)
from job_workbench.profile.data_transfer import ProfileDataService
from job_workbench.profile.repository import ProfileRepository
from tests.test_data_transfer import _populate_profile


def test_complete_json_and_zip_data_management_flow(app_paths: AppPaths) -> None:
    """按实际操作顺序验证导出、清空、导入、备份和恢复。"""
    ids = _populate_profile(app_paths, name="端到端验证用户")
    data_service = ProfileDataService(app_paths.database_path)
    exported_json = data_service.export_json_bytes()
    backup_service = WorkbenchBackupService(app_paths, data_service)
    backup = backup_service.create_backup()

    empty_payload = {
        "metadata": {
            "format_version": "1.0",
            "exported_at": "2026-07-31T16:05:00Z",
            "application_version": "0.1.0",
            "profile_id": None,
            "record_counts": {
                "candidate_profiles": 0,
                "career_preferences": 0,
                "experiences": 0,
                "projects": 0,
                "skills": 0,
                "skill_evidence": 0,
                "source_documents": 0,
                "content_evidence_links": 0,
            },
        },
        "data": {
            "candidate_profile": None,
            "career_preferences": None,
            "experiences": [],
            "projects": [],
            "skills": [],
            "skill_evidence": [],
            "source_documents": [],
            "content_evidence_links": [],
        },
    }
    data_service.import_json(
        json.dumps(empty_payload).encode("utf-8"), mode="replace"
    )
    assert ProfileRepository(app_paths.database_path).get_profile() is None

    data_service.import_json(exported_json, mode="replace")
    restored_from_json = ProfileRepository(app_paths.database_path)
    profile = restored_from_json.get_profile()
    assert profile is not None and profile["full_name"] == "端到端验证用户"
    assert len(restored_from_json.list_projects(int(profile["id"]))) == 1
    assert len(restored_from_json.list_skills(int(profile["id"]))) == 1

    document = restored_from_json.get_source_document(
        restored_from_json.list_source_documents(int(profile["id"]))[0]["id"]
    )
    source_path = app_paths.data_dir / document["stored_relative_path"]
    source_path.write_bytes(b"changed after backup")
    restored_from_json.update_profile(
        int(profile["id"]), {"full_name": "恢复前临时修改"}
    )
    backup_service.restore_backup(backup.path)
    restored_from_zip = ProfileRepository(app_paths.database_path)
    assert restored_from_zip.get_profile()["full_name"] == "端到端验证用户"
    restored_document = restored_from_zip.get_source_document(ids["document_id"])
    assert (
        app_paths.data_dir / restored_document["stored_relative_path"]
    ).read_bytes() == b"portable source material"

    malicious = io.BytesIO()
    with zipfile.ZipFile(malicious, "w") as archive:
        archive.writestr("../../outside.txt", b"unsafe")
        archive.writestr(MANIFEST_NAME, b"{}")
    with pytest.raises(BackupSecurityError):
        backup_service.preview_backup(malicious.getvalue())
    assert not (app_paths.data_dir.parent / "outside.txt").exists()
