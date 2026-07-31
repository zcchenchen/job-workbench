import sqlite3

import pytest

from job_workbench.profile.page import (
    RECOMMENDED_TARGET_CITIES,
    RECOMMENDED_TARGET_ROLES,
    RECOMMENDED_TECHNICAL_DIRECTIONS,
    _options_with_saved,
)
from job_workbench.profile.repository import (
    DuplicateSkillError,
    InvalidReferenceError,
    ProfileLimitError,
    ProfileRepository,
    RecordNotFoundError,
)
from job_workbench.profile.validation import (
    ValidationError,
    mask_email,
    mask_phone,
    skill_risk_messages,
)


def test_create_update_and_single_profile_limit(repository: ProfileRepository) -> None:
    profile_id = repository.create_profile(
        {
            "full_name": "张三",
            "phone": "+1 (202) 555-0118",
            "email": "zhang@example.com",
            "years_of_experience": 3,
        }
    )
    repository.update_profile(
        profile_id,
        {
            "full_name": "张三",
            "phone": "+1 (202) 555-0118",
            "email": "new@example.com",
            "years_of_experience": 4,
        },
    )
    profile = repository.get_profile()
    assert profile is not None
    assert profile["email"] == "new@example.com"
    assert profile["years_of_experience"] == 4
    with pytest.raises(ProfileLimitError):
        repository.create_profile({"full_name": "第二画像"})


@pytest.mark.parametrize("email", ["invalid", "a@", "@example.com", "a b@example.com"])
def test_invalid_email_is_rejected(repository: ProfileRepository, email: str) -> None:
    with pytest.raises(ValidationError, match="邮箱"):
        repository.create_profile({"email": email})


def test_negative_years_are_rejected(repository: ProfileRepository) -> None:
    with pytest.raises(ValidationError, match="工作年限"):
        repository.create_profile({"years_of_experience": -1})


def test_phone_and_email_are_masked() -> None:
    assert mask_phone("+86 138 1234 5678") == "+86 138 **** **78"
    assert mask_email("someone@example.com") == "s******@example.com"


def test_low_level_resume_permission_shows_risk() -> None:
    messages = skill_risk_messages(
        {
            "proficiency_level": 2,
            "evidence_status": "learning_only",
            "resume_allowed": True,
        }
    )
    assert any("低于 L3" in message for message in messages)


def test_preferences_round_trip_multiselects(
    repository: ProfileRepository, profile_id: int
) -> None:
    repository.save_preferences(
        profile_id,
        {
            "target_roles": ["测试开发", "AI 测试", "测试开发"],
            "target_cities": ["上海", "杭州"],
            "expected_salary_min": 20000,
            "expected_salary_max": 30000,
            "work_schedule_preference": "双休",
            "office_mode_preference": "混合办公",
            "accept_onsite": True,
            "technical_direction_preference": ["Python", "大模型评测"],
        },
    )
    values = repository.get_preferences(profile_id)
    assert values is not None
    assert values["target_roles"] == ["测试开发", "AI 测试"]
    assert values["target_cities"] == ["上海", "杭州"]
    assert values["accept_onsite"] is True
    assert values["work_schedule_preference"] == "双休"
    assert values["office_mode_preference"] == "混合办公"


def test_preference_recommendations_and_custom_values_are_available() -> None:
    assert "高级测试工程师" in RECOMMENDED_TARGET_ROLES
    assert "FDE/AI应用工程师" in RECOMMENDED_TARGET_ROLES
    assert "郑州" in RECOMMENDED_TARGET_CITIES
    assert "远程" in RECOMMENDED_TARGET_CITIES
    assert "AI测试与大模型评测" in RECOMMENDED_TECHNICAL_DIRECTIONS
    assert _options_with_saved(RECOMMENDED_TARGET_ROLES, ["自定义岗位"])[-1] == "自定义岗位"
    assert _options_with_saved(RECOMMENDED_TARGET_CITIES, ["自定义城市"])[-1] == "自定义城市"
    assert (
        _options_with_saved(RECOMMENDED_TECHNICAL_DIRECTIONS, ["自定义技术方向"])[-1]
        == "自定义技术方向"
    )


def test_custom_preferences_round_trip(
    repository: ProfileRepository, profile_id: int
) -> None:
    repository.save_preferences(
        profile_id,
        {
            "target_roles": ["自定义岗位"],
            "target_cities": ["自定义城市", "远程"],
            "technical_direction_preference": ["自定义技术方向"],
        },
    )
    values = repository.get_preferences(profile_id)
    assert values is not None
    assert values["target_roles"] == ["自定义岗位"]
    assert values["target_cities"] == ["自定义城市", "远程"]
    assert values["technical_direction_preference"] == ["自定义技术方向"]


def test_invalid_salary_range_is_rejected(
    repository: ProfileRepository, profile_id: int
) -> None:
    with pytest.raises(ValidationError, match="最低期望薪资"):
        repository.save_preferences(
            profile_id, {"expected_salary_min": 30000, "expected_salary_max": 20000}
        )


def test_experience_crud_and_archive(
    repository: ProfileRepository, profile_id: int
) -> None:
    experience_id = repository.save_experience(
        profile_id,
        {
            "company_name": "示例公司",
            "position": "质量工程师",
            "start_date": "2020-01-01",
            "end_date": "2022-12-31",
            "responsibilities": "质量保障",
            "business_domains": ["企业软件"],
        },
    )
    repository.save_experience(
        profile_id,
        {
            "company_name": "示例公司",
            "position": "高级质量工程师",
            "start_date": "2020-01-01",
            "end_date": "",
            "is_current": True,
        },
        experience_id=experience_id,
    )
    record = repository.list_experiences(profile_id)[0]
    assert record["is_current"] is True
    assert record["end_date"] is None
    repository.archive_experience(profile_id, experience_id)
    assert repository.list_experiences(profile_id) == []
    archived = repository.list_experiences(profile_id, include_archived=True)[0]
    assert archived["fact_status"] == "archived"


def test_experience_date_rules(repository: ProfileRepository, profile_id: int) -> None:
    with pytest.raises(ValidationError, match="结束日期"):
        repository.save_experience(
            profile_id,
            {
                "company_name": "示例公司",
                "position": "工程师",
                "start_date": "2023-01-01",
                "end_date": "",
                "is_current": False,
            },
        )
    with pytest.raises(ValidationError, match="不能晚于"):
        repository.save_experience(
            profile_id,
            {
                "company_name": "示例公司",
                "position": "工程师",
                "start_date": "2024-01-01",
                "end_date": "2023-01-01",
            },
        )


def test_hidden_experience_fact_status_is_preserved_when_editing(
    repository: ProfileRepository, profile_id: int
) -> None:
    experience_id = repository.save_experience(
        profile_id,
        {
            "company_name": "历史公司",
            "position": "工程师",
            "start_date": "2020-01-01",
            "end_date": "2021-01-01",
            "fact_status": "draft",
        },
    )
    repository.save_experience(
        profile_id,
        {
            "company_name": "历史公司",
            "position": "高级工程师",
            "start_date": "2020-01-01",
            "end_date": "2021-01-01",
        },
        experience_id=experience_id,
    )
    assert repository.list_experiences(profile_id)[0]["fact_status"] == "draft"


def test_project_crud_relation_and_archive(
    repository: ProfileRepository, profile_id: int
) -> None:
    experience_id = repository.save_experience(
        profile_id,
        {
            "company_name": "示例公司",
            "position": "工程师",
            "start_date": "2020-01-01",
            "end_date": "2022-01-01",
        },
    )
    project_id = repository.save_project(
        profile_id,
        {
            "experience_id": experience_id,
            "project_name": "质量平台",
            "start_date": "2020-02-01",
            "end_date": "2021-12-01",
            "technologies": ["Python", "SQLite"],
        },
    )
    project = repository.list_projects(profile_id)[0]
    assert project["experience_id"] == experience_id
    assert project["technologies"] == ["Python", "SQLite"]
    repository.archive_project(profile_id, project_id)
    assert repository.list_projects(profile_id) == []


def test_project_optional_fields_can_be_empty(
    repository: ProfileRepository, profile_id: int
) -> None:
    project_id = repository.save_project(
        profile_id,
        {
            "project_name": "简化项目",
            "start_date": "2024-01-01",
            "end_date": "",
            "technologies": ["Python", "自定义工具"],
        },
    )
    project = repository.list_projects(profile_id)[0]
    assert project["id"] == project_id
    assert project["business_domains"] == []
    assert project["achievements"] == ""
    assert project["technologies"] == ["Python", "自定义工具"]


def test_hidden_project_fields_are_preserved_when_editing(
    repository: ProfileRepository, profile_id: int
) -> None:
    project_id = repository.save_project(
        profile_id,
        {
            "project_name": "历史项目",
            "start_date": "2020-01-01",
            "business_domains": ["金融"],
            "fact_status": "draft",
            "achievements": "历史亮点",
        },
    )
    repository.save_project(
        profile_id,
        {
            "project_name": "历史项目（已编辑）",
            "start_date": "2020-01-01",
            "achievements": "历史亮点",
        },
        project_id=project_id,
    )
    project = repository.list_projects(profile_id)[0]
    assert project["business_domains"] == ["金融"]
    assert project["fact_status"] == "draft"


def test_illegal_project_relation_is_rejected(
    repository: ProfileRepository, profile_id: int
) -> None:
    with pytest.raises(InvalidReferenceError):
        repository.save_project(
            profile_id,
            {
                "experience_id": 99999,
                "project_name": "非法关联",
                "start_date": "2020-01-01",
                "end_date": "2020-02-01",
            },
        )


def test_skill_level_duplicate_update_and_archive(
    repository: ProfileRepository, profile_id: int
) -> None:
    skill_id = repository.save_skill(
        profile_id,
        {
            "skill_name": "Python",
            "skill_category": "编程语言",
            "proficiency_level": 3,
            "resume_allowed": True,
        },
    )
    with pytest.raises(DuplicateSkillError):
        repository.save_skill(profile_id, {"skill_name": " python "})
    repository.save_skill(
        profile_id,
        {"skill_name": "Python", "proficiency_level": 4, "resume_allowed": True},
        skill_id=skill_id,
    )
    assert repository.list_skills(profile_id)[0]["proficiency_level"] == 4
    repository.archive_skill(profile_id, skill_id)
    assert repository.list_skills(profile_id) == []
    assert repository.save_skill(profile_id, {"skill_name": "Python"}) > skill_id


def test_skill_without_last_used_or_relation_can_be_saved(
    repository: ProfileRepository, profile_id: int
) -> None:
    skill_id = repository.save_skill(
        profile_id,
        {
            "skill_name": "需求分析",
            "proficiency_level": 2,
            "has_real_project_usage": False,
        },
    )
    skill = repository.list_skills(profile_id)[0]
    assert skill["id"] == skill_id
    assert skill["last_used_at"] is None
    assert repository.list_skill_evidence(skill_id) == []


def test_skill_project_relation_automatically_creates_evidence(
    repository: ProfileRepository, profile_id: int
) -> None:
    project_id = repository.save_project(
        profile_id,
        {
            "project_name": "自动关联项目",
            "start_date": "2024-01-01",
        },
    )
    skill_id = repository.save_skill(
        profile_id,
        {
            "skill_name": "Playwright",
            "proficiency_level": 3,
            "related_project_id": project_id,
        },
    )
    evidence = repository.list_skill_evidence(skill_id)
    assert len(evidence) == 1
    assert evidence[0]["evidence_type"] == "project_experience"
    assert evidence[0]["project_id"] == project_id
    assert evidence[0]["user_confirmed"] == 1
    skill = repository.list_skills(profile_id)[0]
    assert skill["has_real_project_usage"] is True
    assert skill["resume_allowed"] is True
    assert skill["last_used_at"] is None
    overview = repository.overview(profile_id)
    assert overview["linked_skill_count"] == 1
    assert overview["unlinked_skill_count"] == 0


def test_hidden_skill_fields_are_preserved_when_editing(
    repository: ProfileRepository, profile_id: int
) -> None:
    skill_id = repository.save_skill(
        profile_id,
        {
            "skill_name": "SQL",
            "proficiency_level": 3,
            "last_used_at": "2024-01",
            "confidence_level": "high",
            "improvement_needed": True,
        },
    )
    repository.save_skill(
        profile_id,
        {
            "skill_name": "SQL",
            "skill_category": "数据",
            "proficiency_level": 4,
            "related_experience_id": None,
            "related_project_id": None,
            "resume_allowed": True,
        },
        skill_id=skill_id,
    )
    skill = repository.list_skills(profile_id)[0]
    assert skill["last_used_at"] == "2024-01"
    assert skill["confidence_level"] == "high"
    assert skill["improvement_needed"] is True


@pytest.mark.parametrize("level", [-1, 6])
def test_skill_level_out_of_range(
    repository: ProfileRepository, profile_id: int, level: int
) -> None:
    with pytest.raises(ValidationError, match="L0"):
        repository.save_skill(
            profile_id, {"skill_name": f"技能{level}", "proficiency_level": level}
        )


def test_skill_evidence_status_and_risks(
    repository: ProfileRepository, profile_id: int
) -> None:
    skill_id = repository.save_skill(
        profile_id,
        {"skill_name": "自动化测试", "proficiency_level": 3, "resume_allowed": True},
    )
    skill = repository.list_skills(profile_id)[0]
    assert len(skill_risk_messages(skill)) == 2
    evidence_id = repository.add_skill_evidence(
        skill_id,
        {
            "evidence_type": "learning_practice",
            "evidence_description": "完成本地练习",
            "user_confirmed": True,
        },
    )
    assert repository.list_skills(profile_id)[0]["evidence_status"] == "learning_only"
    project_id = repository.save_project(
        profile_id,
        {
            "project_name": "自动化质量平台",
            "start_date": "2023-01-01",
            "end_date": "2023-12-31",
        },
    )
    repository.add_skill_evidence(
        skill_id,
        {
            "evidence_type": "project_experience",
            "project_id": project_id,
            "evidence_description": "真实项目中维护自动化测试",
            "user_confirmed": True,
        },
    )
    assert repository.list_skills(profile_id)[0]["evidence_status"] == "credible"
    repository.archive_skill_evidence(evidence_id)
    assert all(item["id"] != evidence_id for item in repository.list_skill_evidence(skill_id))


def test_skill_evidence_rejects_illegal_foreign_key(
    repository: ProfileRepository, profile_id: int
) -> None:
    skill_id = repository.save_skill(profile_id, {"skill_name": "SQL"})
    with pytest.raises(InvalidReferenceError):
        repository.add_skill_evidence(
            skill_id,
            {
                "evidence_type": "work_experience",
                "experience_id": 9999,
                "evidence_description": "非法引用",
            },
        )


def test_skill_evidence_requires_matching_reference(
    repository: ProfileRepository, profile_id: int
) -> None:
    skill_id = repository.save_skill(profile_id, {"skill_name": "需求分析"})
    with pytest.raises(ValidationError, match="必须选择"):
        repository.add_skill_evidence(
            skill_id,
            {
                "evidence_type": "work_experience",
                "evidence_description": "缺少工作经历关联",
            },
        )


def test_sqlite_foreign_keys_are_enforced(database_path) -> None:
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO projects(profile_id, project_name, start_date) VALUES (?, ?, ?)",
                (9999, "非法项目", "2024-01-01"),
            )
    finally:
        connection.close()
