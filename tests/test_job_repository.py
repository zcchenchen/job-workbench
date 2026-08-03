import pytest

from job_workbench.database import database_connection
from job_workbench.jobs.models import JobFilters
from job_workbench.jobs.repository import (
    ActiveJobError,
    CategoryReferencedError,
    DuplicateCategoryError,
    InvalidCategoryReferenceError,
    JobRepository,
)
from job_workbench.jobs.service import JobService
from job_workbench.jobs.validators import JobValidationError


def _job_values(family_id: int, **overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "job_title": "质量工程师",
        "company_name": "示例企业",
        "city": "郑州",
        "salary_text": "面议",
        "salary_min": None,
        "salary_max": None,
        "salary_period": "月",
        "role_family_id": family_id,
        "role_direction_id": None,
        "source_platform": "企业官网",
        "source_url": "https://example.com/jobs/1",
        "raw_content": "负责产品质量保障。",
        "source_document_id": None,
        "interest_level": 3,
        "management_status": "new",
        "notes": "",
    }
    values.update(overrides)
    return values


@pytest.fixture
def job_repository(database_path) -> JobRepository:
    return JobRepository(database_path)


@pytest.fixture
def family_id(job_repository: JobRepository) -> int:
    return int(job_repository.list_role_families()[0]["id"])


def test_seed_categories_are_configurable(job_repository: JobRepository) -> None:
    families = job_repository.list_role_families()
    assert [item["name"] for item in families] == [
        "软件测试与质量",
        "自动化测试与测试开发",
        "AI测试与大模型评测",
        "数据质量",
        "金融与企业软件质量",
        "AI应用与FDE",
        "解决方案与实施交付",
        "业务分析与产品质量",
        "其他",
    ]
    custom_family = job_repository.create_role_family("客户成功")
    custom_direction = job_repository.create_role_direction(
        custom_family, "客户成功经理"
    )
    assert job_repository.get_role_direction(custom_direction)["name"] == "客户成功经理"
    with pytest.raises(DuplicateCategoryError):
        job_repository.create_role_family(" 客户成功 ")


def test_job_codes_are_persistent_unique_and_never_reused(
    job_repository: JobRepository, family_id: int
) -> None:
    service = JobService(job_repository)
    first = service.create_job(_job_values(family_id)).job
    second = service.create_job(
        _job_values(family_id, job_title="实施工程师", raw_content="负责实施交付。")
    ).job
    assert first["job_code"] == "JD001"
    assert second["job_code"] == "JD002"
    service.delete_job(int(first["id"]))
    third = service.create_job(
        _job_values(family_id, job_title="业务分析师", raw_content="负责需求分析。")
    ).job
    assert third["job_code"] == "JD003"
    assert job_repository.sequence_value() == 3


def test_job_code_supports_jd1000(database_path, family_id: int) -> None:
    repository = JobRepository(database_path)
    with database_connection(database_path) as connection:
        connection.execute("UPDATE job_code_sequence SET last_value = 999 WHERE id = 1")
    job = JobService(repository).create_job(_job_values(family_id)).job
    assert job["job_code"] == "JD1000"


def test_job_crud_filter_sort_and_archive(
    job_repository: JobRepository, family_id: int
) -> None:
    service = JobService(job_repository)
    first = service.create_job(_job_values(family_id, interest_level=2)).job
    second = service.create_job(
        _job_values(
            family_id,
            job_title="解决方案工程师",
            company_name="另一企业",
            city="上海",
            interest_level=5,
            management_status="target",
            raw_content="负责客户方案和交付。",
        )
    ).job
    updated = service.update_job(
        int(first["id"]),
        _job_values(family_id, job_title="高级质量工程师", interest_level=4),
    ).job
    assert updated["job_code"] == "JD001"
    assert updated["job_title"] == "高级质量工程师"
    results = service.list_jobs(
        JobFilters(
            keyword="解决方案",
            city="上海",
            management_status="target",
            sort_by="interest_level",
        )
    )
    assert [item["id"] for item in results] == [second["id"]]
    assert service.archive_job(int(first["id"])) is False
    assert service.list_jobs(JobFilters(archive_filter="archived"))[0]["id"] == first["id"]
    service.unarchive_job(int(first["id"]))
    assert job_repository.get_job(int(first["id"]))["management_status"] == "new"


def test_active_job_is_singleton_switchable_and_persistent(
    database_path, family_id: int
) -> None:
    repository = JobRepository(database_path)
    service = JobService(repository)
    first = service.create_job(_job_values(family_id)).job
    second = service.create_job(
        _job_values(family_id, job_title="数据质量工程师", raw_content="负责数据质量。")
    ).job
    activated = service.activate_job(int(first["id"]))
    assert activated.changed is True and activated.previous_job is None
    unchanged = service.activate_job(int(first["id"]))
    assert unchanged.changed is False
    switched = service.activate_job(int(second["id"]))
    assert switched.previous_job["job_code"] == "JD001"
    assert JobService(JobRepository(database_path)).get_active_job()["job_code"] == "JD002"
    with pytest.raises(ActiveJobError):
        service.delete_job(int(second["id"]))
    assert service.archive_job(int(second["id"])) is True
    assert service.get_active_job() is None
    with pytest.raises(ActiveJobError):
        service.activate_job(int(second["id"]))
    assert service.cancel_active_job() is False


def test_duplicate_content_warns_but_does_not_block_save(
    job_repository: JobRepository, family_id: int
) -> None:
    service = JobService(job_repository)
    service.create_job(_job_values(family_id))
    duplicate = service.create_job(_job_values(family_id))
    assert duplicate.job["job_code"] == "JD002"
    assert any("JD原文内容相同" in warning for warning in duplicate.warnings)
    assert any("JD001" in warning for warning in duplicate.warnings)


def test_required_fields_direction_family_and_category_references(
    job_repository: JobRepository, family_id: int
) -> None:
    service = JobService(job_repository)
    with pytest.raises(JobValidationError, match="岗位名称"):
        service.create_job(_job_values(family_id, job_title=""))
    with pytest.raises(JobValidationError, match="粘贴JD原文"):
        service.create_job(_job_values(family_id, raw_content=""))
    other_family = job_repository.create_role_family("自定义岗位族")
    direction_id = job_repository.create_role_direction(other_family, "自定义方向")
    with pytest.raises(InvalidCategoryReferenceError):
        service.create_job(
            _job_values(family_id, role_direction_id=direction_id)
        )
    job = service.create_job(
        _job_values(
            other_family,
            role_direction_id=direction_id,
            raw_content="自定义岗位描述。",
        )
    ).job
    with pytest.raises(CategoryReferencedError):
        job_repository.delete_role_direction(direction_id)
    with pytest.raises(CategoryReferencedError):
        job_repository.delete_role_family(other_family)
    service.delete_job(int(job["id"]))
    job_repository.delete_role_direction(direction_id)
    job_repository.delete_role_family(other_family)
