import shutil
from pathlib import Path

import pytest

from job_workbench.database import database_connection
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobService
from job_workbench.jobs.structuring_repository import (
    DraftAlreadyExistsError,
    JobStructureRepository,
    StructureLockedError,
)
from job_workbench.jobs.structuring_service import JobStructuringService
from job_workbench.jobs.validators import JobValidationError
from job_workbench.migration import apply_migrations, default_migrations_dir
from tests.test_job_repository import _job_values


def _requirement(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "requirement_type": "must_have",
        "original_text": "熟悉Python并有真实项目经验",
        "structured_description": "能够在项目中使用Python解决问题",
        "importance": "high",
        "is_mandatory": True,
        "source_location": "任职要求第1条",
        "confirmation_status": "confirmed",
        "display_order": 10,
        "notes": "",
    }
    values.update(overrides)
    return values


@pytest.fixture
def structuring_environment(database_path):
    job_repository = JobRepository(database_path)
    family_id = int(job_repository.list_role_families()[0]["id"])
    job_service = JobService(job_repository)
    job = job_service.create_job(_job_values(family_id)).job
    structure_repository = JobStructureRepository(database_path)
    structure_service = JobStructuringService(structure_repository)
    return job_repository, job_service, structure_repository, structure_service, job


def test_new_job_creates_initial_immutable_source_version(
    structuring_environment,
) -> None:
    job_repository, _, _, _, job = structuring_environment
    versions = job_repository.list_job_versions(int(job["id"]))
    assert len(versions) == 1
    assert versions[0]["version_number"] == 1
    assert versions[0]["raw_content"] == "负责产品质量保障。"
    assert versions[0]["change_reason"] == "首次保存JD"


def test_metadata_update_does_not_create_source_version(
    structuring_environment,
) -> None:
    job_repository, job_service, _, _, job = structuring_environment
    family_id = int(job["role_family_id"])
    job_service.update_job(
        int(job["id"]),
        _job_values(family_id, notes="仅修改内部备注", interest_level=5),
    )
    assert len(job_repository.list_job_versions(int(job["id"]))) == 1


def test_jd_source_change_creates_new_version_and_keeps_history(
    structuring_environment,
) -> None:
    job_repository, job_service, _, _, job = structuring_environment
    family_id = int(job["role_family_id"])
    job_service.update_job(
        int(job["id"]),
        _job_values(family_id, raw_content="更新后的JD原文。"),
        version_change_reason="招聘方更新任职要求",
    )
    versions = job_repository.list_job_versions(int(job["id"]))
    assert [item["version_number"] for item in versions] == [2, 1]
    assert versions[0]["raw_content"] == "更新后的JD原文。"
    assert versions[0]["change_reason"] == "招聘方更新任职要求"
    assert versions[1]["raw_content"] == "负责产品质量保障。"


def test_structure_draft_requirement_crud_and_confirmation(
    structuring_environment,
) -> None:
    _, _, repository, service, job = structuring_environment
    draft = service.create_draft(
        int(job["id"]), change_reason="首次人工拆分", copy_current=False
    )
    assert draft["version_number"] == 1
    assert draft["job_version_number"] == 1
    requirement = service.add_requirement(int(draft["id"]), _requirement())
    updated = service.update_requirement(
        int(requirement["id"]),
        _requirement(importance="critical", display_order=1),
    )
    assert updated["importance"] == "critical"
    confirmed = service.confirm_structure(int(draft["id"]))
    assert confirmed["confirmation_status"] == "confirmed"
    assert confirmed["confirmed_at"]
    with pytest.raises(StructureLockedError):
        service.update_requirement(int(requirement["id"]), _requirement())
    assert repository.get_current_structure(int(job["id"]))["id"] == draft["id"]


def test_pending_requirement_blocks_structure_confirmation(
    structuring_environment,
) -> None:
    _, _, _, service, job = structuring_environment
    draft = service.create_draft(int(job["id"]), copy_current=False)
    service.add_requirement(
        int(draft["id"]), _requirement(confirmation_status="pending")
    )
    with pytest.raises(JobValidationError, match="待确认"):
        service.confirm_structure(int(draft["id"]))


def test_empty_or_rejected_only_structure_cannot_be_confirmed(
    structuring_environment,
) -> None:
    _, _, _, service, job = structuring_environment
    draft = service.create_draft(int(job["id"]), copy_current=False)
    with pytest.raises(JobValidationError, match="至少需要"):
        service.confirm_structure(int(draft["id"]))
    service.add_requirement(
        int(draft["id"]), _requirement(confirmation_status="rejected")
    )
    with pytest.raises(JobValidationError, match="至少需要"):
        service.confirm_structure(int(draft["id"]))


def test_only_one_current_draft_and_new_version_copies_requirements(
    structuring_environment,
) -> None:
    _, _, repository, service, job = structuring_environment
    first = service.create_draft(int(job["id"]), copy_current=False)
    requirement = service.add_requirement(int(first["id"]), _requirement())
    with pytest.raises(DraftAlreadyExistsError):
        service.create_draft(int(job["id"]))
    service.confirm_structure(int(first["id"]))
    second = service.create_draft(
        int(job["id"]), change_reason="修正重要程度", copy_current=True
    )
    assert second["version_number"] == 2
    assert repository.get_structure(int(first["id"]))["is_current"] == 0
    copied = service.list_requirements(int(second["id"]))
    assert len(copied) == 1
    assert copied[0]["original_text"] == requirement["original_text"]
    assert copied[0]["id"] != requirement["id"]


def test_source_update_marks_structure_outdated_and_new_draft_binds_latest(
    structuring_environment,
) -> None:
    _, job_service, repository, service, job = structuring_environment
    first = service.create_draft(int(job["id"]), copy_current=False)
    service.add_requirement(int(first["id"]), _requirement())
    service.confirm_structure(int(first["id"]))
    job_service.update_job(
        int(job["id"]),
        _job_values(int(job["role_family_id"]), raw_content="第二版JD。"),
        version_change_reason="JD更新",
    )
    assert repository.get_current_structure(int(job["id"]))["is_outdated"] == 1
    second = service.create_draft(int(job["id"]), copy_current=True)
    assert second["job_version_number"] == 2
    assert second["is_outdated"] == 0


def test_outdated_draft_can_be_replaced_without_losing_history(
    structuring_environment,
) -> None:
    _, job_service, repository, service, job = structuring_environment
    first = service.create_draft(int(job["id"]), copy_current=False)
    service.add_requirement(int(first["id"]), _requirement())
    job_service.update_job(
        int(job["id"]),
        _job_values(int(job["role_family_id"]), raw_content="草稿期间更新JD。"),
    )
    assert repository.get_current_structure(int(job["id"]))["is_outdated"] == 1
    second = service.create_draft(int(job["id"]), copy_current=True)
    old = repository.get_structure(int(first["id"]))
    assert old["confirmation_status"] == "rejected"
    assert old["archived_at"] is not None
    assert old["is_current"] == 0
    assert second["job_version_number"] == 2
    assert len(service.list_requirements(int(second["id"]))) == 1


def test_requirement_validation_and_draft_delete(structuring_environment) -> None:
    _, _, repository, service, job = structuring_environment
    draft = service.create_draft(int(job["id"]), copy_current=False)
    with pytest.raises(JobValidationError, match="原文"):
        service.add_requirement(int(draft["id"]), _requirement(original_text=""))
    requirement = service.add_requirement(int(draft["id"]), _requirement())
    service.delete_requirement(int(requirement["id"]))
    assert repository.list_requirements(int(draft["id"])) == []


def test_archived_job_cannot_create_structure_draft(structuring_environment) -> None:
    _, job_service, _, service, job = structuring_environment
    job_service.archive_job(int(job["id"]))
    with pytest.raises(JobValidationError, match="已归档"):
        service.create_draft(int(job["id"]), copy_current=False)


def test_deleting_job_removes_its_structure_versions(structuring_environment) -> None:
    job_repository, job_service, _, service, job = structuring_environment
    draft = service.create_draft(int(job["id"]), copy_current=False)
    service.add_requirement(int(draft["id"]), _requirement())
    service.confirm_structure(int(draft["id"]))
    job_service.delete_job(int(job["id"]))
    assert job_repository.get_job(int(job["id"])) is None
    with database_connection(job_repository.database_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM job_description_versions"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM job_structure_versions"
        ).fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM job_requirements").fetchone()[0] == 0


def test_migration_backfills_existing_jobs_without_editing_old_migrations(
    tmp_path: Path,
) -> None:
    partial_dir = tmp_path / "partial-migrations"
    partial_dir.mkdir()
    source_dir = default_migrations_dir()
    for version in (1, 2, 3):
        source = next(source_dir.glob(f"{version:03d}_*.sql"))
        shutil.copyfile(source, partial_dir / source.name)
    database_path = tmp_path / "upgrade.db"
    assert apply_migrations(database_path, partial_dir) == [1, 2, 3]
    with database_connection(database_path) as connection:
        family_id = int(
            connection.execute("SELECT id FROM role_families ORDER BY id LIMIT 1").fetchone()[0]
        )
        connection.execute(
            """
            INSERT INTO job_descriptions(
                job_code, job_title, company_name, role_family_id, raw_content
            ) VALUES ('JD001', '迁移岗位', '迁移企业', ?, '迁移前JD原文')
            """,
            (family_id,),
        )
    assert apply_migrations(database_path) == [4, 5]
    with database_connection(database_path) as connection:
        version = connection.execute(
            "SELECT * FROM job_description_versions WHERE job_id = 1"
        ).fetchone()
    assert version["version_number"] == 1
    assert version["raw_content"] == "迁移前JD原文"
