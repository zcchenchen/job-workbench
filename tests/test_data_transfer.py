import copy
import json
import re
import sqlite3
from pathlib import Path

import pytest

from job_workbench.config import AppPaths
from job_workbench.database import initialize_database
from job_workbench.profile.backup import ProfileDataManager
from job_workbench.profile.data_transfer import (
    IncompatibleProfileVersionError,
    ProfileDataError,
    ProfileDataService,
    json_export_filename,
)
from job_workbench.profile.file_storage import SourceDocumentService
from job_workbench.profile.repository import ProfileRepository


def _populate_profile(paths: AppPaths, *, name: str = "导出测试用户") -> dict[str, int]:
    repository = ProfileRepository(paths.database_path)
    profile_id = repository.create_profile(
        {
            "full_name": name,
            "email": "transfer@example.com",
            "current_city": "郑州",
            "years_of_experience": 6,
        }
    )
    repository.save_preferences(
        profile_id,
        {
            "target_roles": ["自动化测试工程师", "自定义岗位"],
            "target_cities": ["郑州", "远程"],
            "technical_direction_preference": ["AI应用"],
            "work_schedule_preference": "双休",
            "office_mode_preference": "混合办公",
        },
    )
    experience_id = repository.save_experience(
        profile_id,
        {
            "company_name": "示例企业",
            "position": "质量工程师",
            "start_date": "2020-01-01",
            "end_date": "2023-12-31",
        },
    )
    project_id = repository.save_project(
        profile_id,
        {
            "experience_id": experience_id,
            "project_name": "质量平台",
            "start_date": "2021-01-01",
            "end_date": "2023-01-01",
            "technologies": ["Python", "Playwright"],
        },
    )
    skill_id = repository.save_skill(
        profile_id,
        {
            "skill_name": "Playwright",
            "proficiency_level": 4,
            "related_project_id": project_id,
        },
    )
    document_id = SourceDocumentService(
        repository,
        data_dir=paths.data_dir,
        source_files_dir=paths.source_files_dir,
    ).upload(
        profile_id,
        original_filename="project.txt",
        content=b"portable source material",
        document_type="project_material",
    )
    repository.add_content_evidence_link(document_id, "project", project_id)
    return {
        "profile_id": profile_id,
        "experience_id": experience_id,
        "project_id": project_id,
        "skill_id": skill_id,
        "document_id": document_id,
    }


def _new_paths(root: Path) -> AppPaths:
    from job_workbench.config import get_paths, initialize_data_directories

    root.mkdir(parents=True, exist_ok=True)
    paths = get_paths(
        project_root=root,
        environ={"JOB_WORKBENCH_DATA_DIR": str(root / "user_data")},
    )
    initialize_data_directories(paths)
    initialize_database(paths.database_path)
    return paths


def test_json_export_contains_complete_structure_and_relative_paths(
    app_paths: AppPaths,
) -> None:
    ids = _populate_profile(app_paths)
    service = ProfileDataService(app_paths.database_path)
    payload = json.loads(service.export_json_bytes().decode("utf-8"))
    assert payload["metadata"]["format_version"] == "1.0"
    assert payload["metadata"]["profile_id"] == ids["profile_id"]
    assert payload["metadata"]["application_version"]
    assert payload["metadata"]["record_counts"]["skills"] == 1
    data = payload["data"]
    assert data["career_preferences"]["target_cities"] == ["郑州", "远程"]
    assert data["projects"][0]["technologies"] == ["Python", "Playwright"]
    assert len(data["skill_evidence"]) == 1
    assert len(data["content_evidence_links"]) == 1
    stored_path = data["source_documents"][0]["stored_relative_path"]
    assert stored_path.startswith("source_files/")
    assert not Path(stored_path).is_absolute()
    assert "\\" not in stored_path
    assert re.fullmatch(
        r"career_profile_\d{8}_\d{6}\.json", json_export_filename()
    )


@pytest.mark.parametrize("content", [b"", b"{", b"[]"])
def test_json_import_format_validation(
    app_paths: AppPaths, content: bytes
) -> None:
    with pytest.raises(ProfileDataError):
        ProfileDataService(app_paths.database_path).preview_json(content)


def test_incompatible_json_version_is_rejected(app_paths: AppPaths) -> None:
    _populate_profile(app_paths)
    service = ProfileDataService(app_paths.database_path)
    payload = service.export_payload()
    payload["metadata"]["format_version"] = "99.0"
    with pytest.raises(IncompatibleProfileVersionError):
        service.preview_json(json.dumps(payload).encode("utf-8"))


def test_import_rejects_broken_project_reference(app_paths: AppPaths) -> None:
    _populate_profile(app_paths)
    service = ProfileDataService(app_paths.database_path)
    payload = service.export_payload()
    payload["data"]["projects"][0]["experience_id"] = 999999
    with pytest.raises(ProfileDataError, match="不存在的工作经历"):
        service.preview_json(json.dumps(payload).encode("utf-8"))


def test_merge_recognizes_duplicates(
    app_paths: AppPaths,
) -> None:
    _populate_profile(app_paths)
    service = ProfileDataService(app_paths.database_path)
    exported = service.export_json_bytes()
    preview = service.preview_json(exported)
    assert len(preview.conflicts) >= 4
    result = service.import_json(exported, mode="merge")
    assert result.skipped >= 5
    repository = ProfileRepository(app_paths.database_path)
    assert len(repository.list_experiences(1)) == 1
    assert len(repository.list_projects(1)) == 1
    assert len(repository.list_skills(1)) == 1


def test_replace_import_replaces_current_profile(
    app_paths: AppPaths, tmp_path: Path
) -> None:
    _populate_profile(app_paths, name="旧用户")
    source_paths = _new_paths(tmp_path / "source")
    _populate_profile(source_paths, name="新用户")
    content = ProfileDataService(source_paths.database_path).export_json_bytes()
    result = ProfileDataService(app_paths.database_path).import_json(
        content, mode="replace"
    )
    assert result.added >= 7
    assert ProfileRepository(app_paths.database_path).get_profile()["full_name"] == "新用户"


def test_failed_replace_rolls_back_all_changes(app_paths: AppPaths) -> None:
    _populate_profile(app_paths, name="事务前用户")
    service = ProfileDataService(app_paths.database_path)
    payload = service.export_payload()
    duplicate = copy.deepcopy(payload["data"]["source_documents"][0])
    duplicate["id"] = 999
    duplicate["sha256"] = "f" * 64
    payload["data"]["source_documents"].append(duplicate)
    content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    with pytest.raises(ProfileDataError, match="事务已完整回滚"):
        service.import_json(content, mode="replace")
    repository = ProfileRepository(app_paths.database_path)
    assert repository.get_profile()["full_name"] == "事务前用户"
    assert len(repository.list_source_documents(1)) == 1


@pytest.mark.parametrize(
    "unsafe_path",
    [
        "C:/Users/example/private.txt",
        "C:\\Users\\example\\private.txt",
        "../outside.txt",
        "/etc/passwd",
    ],
)
def test_import_rejects_absolute_or_traversal_paths(
    app_paths: AppPaths, unsafe_path: str
) -> None:
    _populate_profile(app_paths)
    service = ProfileDataService(app_paths.database_path)
    payload = service.export_payload()
    payload["data"]["source_documents"][0]["stored_relative_path"] = unsafe_path
    with pytest.raises(ProfileDataError, match="路径"):
        service.preview_json(json.dumps(payload).encode("utf-8"))


def test_import_operation_creates_automatic_backup(
    app_paths: AppPaths, tmp_path: Path
) -> None:
    _populate_profile(app_paths, name="导入前")
    source_paths = _new_paths(tmp_path / "import-source")
    _populate_profile(source_paths, name="导入内容")
    content = ProfileDataService(source_paths.database_path).export_json_bytes()
    result = ProfileDataManager(app_paths).import_json(content, mode="replace")
    assert result.automatic_backup_path.is_file()
    assert "AutoBeforeImport" in result.automatic_backup_path.name
    assert ProfileRepository(app_paths.database_path).get_profile()["full_name"] == "导入内容"


def test_failed_transactional_import_keeps_automatic_backup(
    app_paths: AppPaths,
) -> None:
    _populate_profile(app_paths, name="失败导入前")
    service = ProfileDataService(app_paths.database_path)
    payload = service.export_payload()
    duplicate = copy.deepcopy(payload["data"]["source_documents"][0])
    duplicate["id"] = 999
    duplicate["sha256"] = "e" * 64
    payload["data"]["source_documents"].append(duplicate)
    content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    manager = ProfileDataManager(app_paths)
    with pytest.raises(ProfileDataError):
        manager.import_json(content, mode="replace")
    backups = manager.backup_service.list_backups()
    assert any("AutoBeforeImport" in path.name for path in backups)
    assert ProfileRepository(app_paths.database_path).get_profile()["full_name"] == "失败导入前"


def test_json_round_trip_uses_utf8_and_preserves_records(
    app_paths: AppPaths, tmp_path: Path
) -> None:
    _populate_profile(app_paths, name="中文姓名")
    content = ProfileDataService(app_paths.database_path).export_json_bytes()
    assert "中文姓名" in content.decode("utf-8")
    target_paths = _new_paths(tmp_path / "round-trip")
    result = ProfileDataService(target_paths.database_path).import_json(
        content, mode="replace"
    )
    assert result.added >= 7
    target = ProfileRepository(target_paths.database_path)
    profile = target.get_profile()
    assert profile is not None and profile["full_name"] == "中文姓名"
    assert target.get_preferences(int(profile["id"]))["target_cities"] == ["郑州", "远程"]
    assert len(target.list_skill_evidence(target.list_skills(int(profile["id"]))[0]["id"])) == 1


def test_direct_sqlite_connection_remains_valid_after_import(
    app_paths: AppPaths,
) -> None:
    _populate_profile(app_paths)
    content = ProfileDataService(app_paths.database_path).export_json_bytes()
    ProfileDataService(app_paths.database_path).import_json(content, mode="replace")
    connection = sqlite3.connect(app_paths.database_path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()
