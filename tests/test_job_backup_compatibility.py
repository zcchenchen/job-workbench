import json
import sqlite3
import zipfile

import pytest

from job_workbench.database import database_connection
from job_workbench.jobs.file_service import JobAttachmentService
from job_workbench.jobs.models import AttachmentInput
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobService
from job_workbench.jobs.structuring_repository import JobStructureRepository
from job_workbench.jobs.structuring_service import JobStructuringService
from job_workbench.matching.repository import MatchingRepository
from job_workbench.matching.service import MatchingService
from job_workbench.profile.backup import DATABASE_ARCHIVE_PATH, WorkbenchBackupService
from job_workbench.profile.data_transfer import ProfileDataError, ProfileDataService
from job_workbench.profile.repository import ProfileRepository
from tests.test_data_transfer import _populate_profile
from tests.test_job_repository import _job_values


def _create_job_with_attachment(app_paths):
    _populate_profile(app_paths, name="岗位备份用户")
    repository = JobRepository(app_paths.database_path)
    family_id = int(repository.list_role_families()[0]["id"])
    service = JobService(
        repository, attachment_service=JobAttachmentService(app_paths)
    )
    result = service.create_job(
        _job_values(family_id, raw_content=""),
        attachment=AttachmentInput("原始JD.txt", "岗位原文".encode("utf-8")),
    )
    service.activate_job(int(result.job["id"]))
    return repository, service, result.job


def test_career_profile_json_excludes_job_library_and_job_documents(app_paths) -> None:
    _, _, _ = _create_job_with_attachment(app_paths)
    payload = json.loads(
        ProfileDataService(app_paths.database_path).export_json_bytes().decode("utf-8")
    )
    assert not {
        "role_families",
        "role_directions",
        "job_descriptions",
        "active_job_state",
        "job_code_sequence",
    }.intersection(payload["data"])
    assert all(
        item["document_type"] != "job_description"
        for item in payload["data"]["source_documents"]
    )


def test_profile_replace_import_preserves_jobs_active_state_and_sequence(app_paths) -> None:
    repository, _, job = _create_job_with_attachment(app_paths)
    exported = ProfileDataService(app_paths.database_path).export_json_bytes()
    ProfileDataService(app_paths.database_path).import_json(exported, mode="replace")
    preserved = repository.get_job(int(job["id"]))
    assert preserved is not None and preserved["job_code"] == "JD001"
    assert repository.get_active_job()["job_code"] == "JD001"
    assert repository.sequence_value() == 1
    document = ProfileRepository(app_paths.database_path).get_source_document(
        int(preserved["source_document_id"])
    )
    assert document is not None and document["document_type"] == "job_description"


def test_zip_backup_restores_job_database_active_state_and_attachment(app_paths) -> None:
    repository, service, job = _create_job_with_attachment(app_paths)
    structure_repository = JobStructureRepository(app_paths.database_path)
    structure_service = JobStructuringService(structure_repository)
    structure = structure_service.create_draft(int(job["id"]), copy_current=False)
    structure_service.add_requirement(
        int(structure["id"]),
        {
            "requirement_type": "skill",
            "original_text": "熟悉Python",
            "structured_description": "Python技能要求",
            "importance": "high",
            "is_mandatory": True,
            "source_location": "任职要求第1条",
            "confirmation_status": "confirmed",
            "display_order": 1,
            "notes": "",
        },
    )
    structure_service.confirm_structure(int(structure["id"]))
    matching_service = MatchingService(MatchingRepository(app_paths.database_path))
    match = matching_service.create_draft()
    match_item = matching_service.list_items(int(match["id"]))[0]
    with database_connection(app_paths.database_path) as connection:
        project_id = int(connection.execute("SELECT id FROM projects LIMIT 1").fetchone()[0])
    matching_service.save_item(
        int(match_item["id"]),
        {
            "match_status": "partial",
            "risk_level": "medium",
            "evidence_summary": "项目经历可部分证明",
            "resume_strategy": "keep",
            "resume_strategy_note": "只描述真实使用内容",
            "interview_strategy": "normal",
            "interview_strategy_note": "准备项目说明",
            "notes": "",
            "user_confirmed": True,
        },
        [{"evidence_type": "project", "evidence_id": project_id}],
    )
    matching_service.confirm_match(int(match["id"]))
    profile_json = json.loads(
        ProfileDataService(app_paths.database_path).export_json_bytes().decode("utf-8")
    )
    assert profile_json["metadata"]["format_version"] == "1.0"
    assert not {
        "job_match_versions",
        "job_requirement_matches",
        "requirement_evidence_links",
    }.intersection(profile_json["data"])
    with pytest.raises(ProfileDataError, match="岗位匹配版本"):
        ProfileDataService(app_paths.database_path).import_json(
            json.dumps(profile_json, ensure_ascii=False).encode("utf-8"),
            mode="replace",
        )
    profile_repository = ProfileRepository(app_paths.database_path)
    document = profile_repository.get_source_document(int(job["source_document_id"]))
    source_path = app_paths.data_dir / document["stored_relative_path"]
    original_content = source_path.read_bytes()
    backup_service = WorkbenchBackupService(app_paths)
    backup = backup_service.create_backup()

    with zipfile.ZipFile(backup.path) as archive:
        database_bytes = archive.read(DATABASE_ARCHIVE_PATH)
        assert any(
            name.endswith(document["stored_relative_path"].replace("\\", "/"))
            for name in archive.namelist()
        )
    extracted_database = app_paths.temp_dir / "job-backup-check.db"
    extracted_database.write_bytes(database_bytes)
    with sqlite3.connect(extracted_database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM job_descriptions").fetchone()[0] == 1
        assert connection.execute("SELECT job_id FROM active_job_state WHERE id=1").fetchone()[0] == job["id"]
        assert connection.execute("SELECT COUNT(*) FROM job_match_versions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM job_requirement_matches").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM requirement_evidence_links").fetchone()[0] == 1

    service.archive_job(int(job["id"]))
    with database_connection(app_paths.database_path) as connection:
        connection.execute("DELETE FROM job_match_versions")
    source_path.write_bytes(b"changed")
    backup_service.restore_backup(backup.path)
    restored_repository = JobRepository(app_paths.database_path)
    assert restored_repository.get_active_job()["job_code"] == "JD001"
    restored_job = restored_repository.get_job_by_code("JD001")
    restored_document = ProfileRepository(app_paths.database_path).get_source_document(
        int(restored_job["source_document_id"])
    )
    restored_source = app_paths.data_dir / restored_document["stored_relative_path"]
    assert restored_source.read_bytes() == original_content
    restored_structure = JobStructureRepository(
        app_paths.database_path
    ).get_current_structure(int(restored_job["id"]))
    assert restored_structure["confirmation_status"] == "confirmed"
    assert len(
        JobStructureRepository(app_paths.database_path).list_requirements(
            int(restored_structure["id"])
        )
    ) == 1
    restored_matching = MatchingService(MatchingRepository(app_paths.database_path))
    restored_match = restored_matching.get_current_match(int(restored_job["id"]))
    assert restored_match is not None and restored_match["status"] == "confirmed"
    restored_items = restored_matching.list_items(int(restored_match["id"]))
    assert len(restored_items) == 1
    assert restored_items[0]["evidence_links"][0]["evidence_type"] == "project"
    next_job = JobService(restored_repository).create_job(
        _job_values(
            int(restored_job["role_family_id"]),
            job_title="恢复后的岗位",
            raw_content="验证编号继续递增。",
        )
    ).job
    assert next_job["job_code"] == "JD002"
