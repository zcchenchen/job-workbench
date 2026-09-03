import pytest

from job_workbench.database import database_connection
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobReferencedError, JobService
from job_workbench.jobs.structuring_repository import JobStructureRepository
from job_workbench.jobs.structuring_service import JobStructuringService
from job_workbench.jobs.validators import JobValidationError
from job_workbench.matching.repository import MatchLockedError, MatchingRepository
from job_workbench.matching.service import MatchingService
from job_workbench.profile.repository import ProfileRepository
from tests.test_job_repository import _job_values


def _requirement(
    requirement_type: str,
    text: str,
    *,
    mandatory: bool = False,
    importance: str = "high",
) -> dict[str, object]:
    return {
        "requirement_type": requirement_type,
        "original_text": text,
        "structured_description": text,
        "importance": importance,
        "is_mandatory": mandatory,
        "source_location": "任职要求",
        "confirmation_status": "confirmed",
        "display_order": 1,
        "notes": "",
    }


def _item_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "match_status": "unverified",
        "risk_level": "medium",
        "evidence_summary": "",
        "resume_strategy": "pending",
        "resume_strategy_note": "",
        "interview_strategy": "normal",
        "interview_strategy_note": "",
        "notes": "",
        "user_confirmed": False,
    }
    values.update(overrides)
    return values


def _build_matching_environment(database_path):
    profiles = ProfileRepository(database_path)
    profile_id = profiles.create_profile(
        {
            "full_name": "匹配测试用户",
            "current_city": "郑州",
            "years_of_experience": 8,
            "highest_education": "本科",
        }
    )
    profiles.save_preferences(
        profile_id,
        {
            "target_cities": ["郑州", "远程"],
            "work_schedule_preference": "双休",
        },
    )
    experience_id = profiles.save_experience(
        profile_id,
        {
            "company_name": "示例企业",
            "position": "测试开发工程师",
            "start_date": "2018-01-01",
            "is_current": True,
            "responsibilities": "负责自动化测试和质量平台建设",
        },
    )
    project_id = profiles.save_project(
        profile_id,
        {
            "experience_id": experience_id,
            "project_name": "运营商集中化供应链管理系统",
            "role_name": "测试开发工程师",
            "start_date": "2020-01-01",
            "is_current": True,
            "responsibilities": "负责Python、pytest和Playwright自动化回归",
            "technologies": ["Python", "Playwright"],
        },
    )
    python_id = profiles.save_skill(
        profile_id,
        {
            "skill_name": "Python",
            "skill_category": "开发语言",
            "proficiency_level": 4,
            "related_project_id": project_id,
        },
    )
    playwright_id = profiles.save_skill(
        profile_id,
        {
            "skill_name": "Playwright",
            "skill_category": "自动化测试",
            "proficiency_level": 4,
            "related_project_id": project_id,
        },
    )
    kubernetes_id = profiles.save_skill(
        profile_id,
        {
            "skill_name": "K8s",
            "skill_category": "云原生",
            "proficiency_level": 1,
            "has_real_project_usage": False,
            "resume_allowed": False,
        },
    )
    jobs = JobRepository(database_path)
    family_id = int(jobs.list_role_families()[0]["id"])
    job_service = JobService(jobs)
    job = job_service.create_job(
        _job_values(
            family_id,
            job_title="测试开发工程师",
            raw_content="Python、Playwright、Kubernetes、流量回放，本科，3年以上经验。",
        )
    ).job
    job_service.activate_job(int(job["id"]))
    structures = JobStructureRepository(database_path)
    structure_service = JobStructuringService(structures)
    structure = structure_service.create_draft(int(job["id"]), copy_current=False)
    requirement_ids = {}
    for requirement_type, text, mandatory in (
        ("skill", "Python", False),
        ("skill", "Playwright", False),
        ("skill", "Kubernetes", False),
        ("skill", "流量回放", False),
        ("education", "本科", True),
        ("experience", "3年以上工作经验", True),
    ):
        saved = structure_service.add_requirement(
            int(structure["id"]),
            _requirement(requirement_type, text, mandatory=mandatory),
        )
        requirement_ids[text] = int(saved["id"])
    structure_service.confirm_structure(int(structure["id"]))
    matching_repository = MatchingRepository(database_path)
    matching_service = MatchingService(matching_repository)
    return {
        "profiles": profiles,
        "profile_id": profile_id,
        "experience_id": experience_id,
        "project_id": project_id,
        "python_id": python_id,
        "playwright_id": playwright_id,
        "kubernetes_id": kubernetes_id,
        "jobs": jobs,
        "job_service": job_service,
        "job": job,
        "structures": structures,
        "structure_service": structure_service,
        "structure": structure,
        "requirement_ids": requirement_ids,
        "matching_repository": matching_repository,
        "matching_service": matching_service,
    }


@pytest.fixture
def matching_environment(database_path):
    return _build_matching_environment(database_path)


def _items_by_text(environment, match_id: int) -> dict[str, dict[str, object]]:
    return {
        item["original_text"]: item
        for item in environment["matching_service"].list_items(match_id)
    }


def test_create_match_version_binds_current_inputs_and_requirements(
    matching_environment,
) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    assert match["job_id"] == matching_environment["job"]["id"]
    assert match["jd_structure_version_id"] == matching_environment["structure"]["id"]
    assert match["job_version_id"] == matching_environment["structure"]["job_version_id"]
    assert match["profile_id"] == matching_environment["profile_id"]
    assert match["version_number"] == 1
    assert len(service.list_items(int(match["id"]))) == 6


def test_deterministic_skill_candidates_cover_matched_partial_and_gap(
    matching_environment,
) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    items = _items_by_text(matching_environment, int(match["id"]))
    suggestions = service.suggestions(int(match["id"]))
    assert suggestions[int(items["Python"]["id"])].suggested_status == "matched"
    assert suggestions[int(items["Playwright"]["id"])].suggested_status == "matched"
    assert suggestions[int(items["Kubernetes"]["id"])].suggested_status == "partial"
    assert suggestions[int(items["流量回放"]["id"])].suggested_status == "gap"
    assert any(
        key.startswith("project:")
        for key in suggestions[int(items["Playwright"]["id"])].evidence_keys
    )


def test_education_and_years_hard_gate_rules(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    items = _items_by_text(matching_environment, int(match["id"]))
    suggestions = service.suggestions(int(match["id"]))
    assert suggestions[int(items["本科"]["id"])].suggested_status == "matched"
    assert suggestions[int(items["3年以上工作经验"]["id"])].suggested_status == "matched"
    assert "8年" in suggestions[int(items["3年以上工作经验"]["id"])].reason


@pytest.mark.parametrize(
    ("evidence_type", "environment_key"),
    [
        ("experience", "experience_id"),
        ("project", "project_id"),
        ("skill", "python_id"),
    ],
)
def test_manual_evidence_links_for_profile_entities(
    matching_environment, evidence_type: str, environment_key: str
) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    item = _items_by_text(matching_environment, int(match["id"]))["Python"]
    service.save_item(
        int(item["id"]),
        _item_values(
            match_status="matched",
            risk_level="low",
            user_confirmed=True,
            evidence_summary="真实项目中使用",
        ),
        [
            {
                "evidence_type": evidence_type,
                "evidence_id": matching_environment[environment_key],
                "relevance": "high",
            }
        ],
    )
    links = matching_environment["matching_repository"].list_evidence_links(
        int(item["id"])
    )
    assert links[0]["evidence_type"] == evidence_type


def test_skill_evidence_link_and_duplicate_are_validated(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    item = _items_by_text(matching_environment, int(match["id"]))["Python"]
    evidence_id = matching_environment["profiles"].list_skill_evidence(
        matching_environment["python_id"]
    )[0]["id"]
    link = {
        "evidence_type": "skill_evidence",
        "evidence_id": evidence_id,
        "relevance": "high",
    }
    with pytest.raises(JobValidationError, match="重复"):
        service.save_item(
            int(item["id"]),
            _item_values(match_status="matched", user_confirmed=True),
            [link, link],
        )
    service.save_item(
        int(item["id"]),
        _item_values(match_status="matched", user_confirmed=True),
        [link],
    )


def test_cross_profile_evidence_is_rejected(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    item = _items_by_text(matching_environment, int(match["id"]))["Python"]
    with database_connection(matching_environment["jobs"].database_path) as connection:
        other_profile = int(
            connection.execute(
                "INSERT INTO candidate_profiles(full_name) VALUES ('其他画像')"
            ).lastrowid
        )
        other_skill = int(
            connection.execute(
                """
                INSERT INTO skills(profile_id, skill_name, proficiency_level)
                VALUES (?, 'Python', 5)
                """,
                (other_profile,),
            ).lastrowid
        )
    with pytest.raises(JobValidationError, match="不属于"):
        service.save_item(
            int(item["id"]),
            _item_values(match_status="matched", user_confirmed=True),
            [{"evidence_type": "skill", "evidence_id": other_skill}],
        )


def test_matched_requires_evidence_or_explicit_confirmation(
    matching_environment,
) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    item = _items_by_text(matching_environment, int(match["id"]))["Python"]
    with pytest.raises(JobValidationError, match="真实证据"):
        service.save_item(
            int(item["id"]),
            _item_values(match_status="matched", user_confirmed=False),
            [],
        )
    service.save_item(
        int(item["id"]),
        _item_values(match_status="matched", user_confirmed=True),
        [],
    )


def test_save_many_keeps_successful_items_when_one_fails(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    items = _items_by_text(matching_environment, int(match["id"]))
    result = service.save_many(
        [
            {
                "requirement_match_id": items["Kubernetes"]["id"],
                "values": _item_values(
                    match_status="partial", user_confirmed=True
                ),
                "evidence_links": [],
            },
            {
                "requirement_match_id": items["Python"]["id"],
                "values": _item_values(
                    match_status="matched", user_confirmed=False
                ),
                "evidence_links": [],
            },
        ]
    )
    assert result.saved == 1
    assert int(items["Python"]["id"]) in result.errors
    saved = _items_by_text(matching_environment, int(match["id"]))["Kubernetes"]
    assert saved["match_status"] == "partial"


def _confirm_all(environment, match_id: int) -> None:
    service = environment["matching_service"]
    items = service.list_items(match_id)
    suggestions = service.suggestions(match_id)
    catalog = {item["key"]: item for item in service.evidence_catalog(environment["profile_id"])}
    for item in items:
        suggestion = suggestions[int(item["id"])]
        links = [
            {
                "evidence_type": catalog[key]["evidence_type"],
                "evidence_id": catalog[key]["evidence_id"],
                "relevance": "high",
            }
            for key in suggestion.evidence_keys
            if key in catalog
        ]
        service.save_item(
            int(item["id"]),
            _item_values(
                match_status=suggestion.suggested_status,
                risk_level=(
                    "low"
                    if suggestion.suggested_status == "matched"
                    else "high"
                    if suggestion.suggested_status == "gap"
                    else "medium"
                ),
                user_confirmed=True,
                evidence_summary=suggestion.reason,
                resume_strategy=(
                    "strengthen"
                    if suggestion.suggested_status == "matched"
                    else "omit"
                    if suggestion.suggested_status == "gap"
                    else "pending"
                ),
                resume_strategy_note=(
                    "突出真实项目证据"
                    if suggestion.suggested_status == "matched"
                    else "没有真实经验，不写入简历"
                    if suggestion.suggested_status == "gap"
                    else ""
                ),
                interview_strategy=(
                    "focus"
                    if suggestion.suggested_status == "matched"
                    else "disclose_gap"
                    if suggestion.suggested_status == "gap"
                    else "normal"
                ),
                interview_strategy_note=(
                    "准备项目案例"
                    if suggestion.suggested_status == "matched"
                    else "主动说明短板"
                    if suggestion.suggested_status == "gap"
                    else ""
                ),
            ),
            links,
        )


def test_confirm_lock_copy_and_summary(matching_environment) -> None:
    service = matching_environment["matching_service"]
    repository = matching_environment["matching_repository"]
    match = service.create_draft()
    _confirm_all(matching_environment, int(match["id"]))
    service.update_decision(
        int(match["id"]),
        {
            "recommendation_status": "recommend",
            "application_priority": "P1",
            "summary_notes": "人工综合判断",
        },
    )
    confirmed = service.confirm_match(int(match["id"]))
    assert confirmed["status"] == "confirmed"
    summary = service.summary(int(match["id"]))
    assert summary.total == 6
    assert summary.status_counts["matched"] == 4
    assert summary.status_counts["partial"] == 1
    assert summary.status_counts["gap"] == 1
    assert summary.hard_gate_total == 2
    assert summary.hard_gate_risks == 0
    assert summary.resume_strategies
    assert summary.interview_strategies
    first_item = repository.list_match_items(int(match["id"]))[0]
    with pytest.raises(MatchLockedError):
        service.save_item(int(first_item["id"]), _item_values(), [])
    copied = service.create_draft(copy_from_match_id=int(match["id"]))
    assert copied["version_number"] == 2
    assert len(service.list_items(int(copied["id"]))) == 6
    assert any(item["evidence_count"] for item in service.list_items(int(copied["id"])))


def test_jd_and_structure_changes_mark_match_outdated(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    _confirm_all(matching_environment, int(match["id"]))
    service.confirm_match(int(match["id"]))
    matching_environment["job_service"].update_job(
        int(matching_environment["job"]["id"]),
        _job_values(
            int(matching_environment["job"]["role_family_id"]),
            raw_content="更新后的JD来源。",
        ),
    )
    decorated = service.get_current_match(int(matching_environment["job"]["id"]))
    assert decorated["job_version_outdated"] is True
    assert decorated["is_outdated"] is True


def test_new_confirmed_structure_marks_match_outdated(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    structure_service = matching_environment["structure_service"]
    new_structure = structure_service.create_draft(
        int(matching_environment["job"]["id"]),
        change_reason="补充新的人工结构化要求",
        copy_current=True,
    )
    structure_service.confirm_structure(int(new_structure["id"]))
    decorated = service.get_current_match(int(matching_environment["job"]["id"]))
    assert decorated["structure_outdated"] is True
    assert decorated["is_outdated"] is True


def test_profile_change_marks_match_outdated(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    assert service.decorate_match(match)["profile_outdated"] is False
    matching_environment["profiles"].update_profile(
        matching_environment["profile_id"],
        {
            "full_name": "匹配测试用户",
            "current_city": "郑州",
            "years_of_experience": 9,
            "highest_education": "本科",
        },
    )
    assert service.get_current_match(int(matching_environment["job"]["id"]))[
        "profile_outdated"
    ] is True
    with pytest.raises(JobValidationError, match="输入已经变化"):
        service.confirm_match(int(match["id"]))


def test_related_skill_change_marks_match_outdated(matching_environment) -> None:
    service = matching_environment["matching_service"]
    match = service.create_draft()
    matching_environment["profiles"].save_skill(
        matching_environment["profile_id"],
        {
            "skill_name": "Python",
            "skill_category": "开发语言",
            "proficiency_level": 5,
            "related_project_id": matching_environment["project_id"],
        },
        skill_id=matching_environment["python_id"],
    )
    assert service.get_current_match(int(matching_environment["job"]["id"]))[
        "profile_outdated"
    ] is True


def test_job_with_match_history_cannot_be_permanently_deleted(
    matching_environment,
) -> None:
    matching_environment["matching_service"].create_draft()
    job_id = int(matching_environment["job"]["id"])
    matching_environment["job_service"].archive_job(job_id)
    with pytest.raises(JobReferencedError, match="其他业务数据引用"):
        matching_environment["job_service"].delete_job(job_id)


def test_active_job_switch_and_archived_job_block_matching(matching_environment) -> None:
    service = matching_environment["matching_service"]
    jobs = matching_environment["jobs"]
    job_service = matching_environment["job_service"]
    family_id = int(matching_environment["job"]["role_family_id"])
    second = job_service.create_job(
        _job_values(family_id, job_title="第二岗位", raw_content="尚未结构化。")
    ).job
    job_service.activate_job(int(second["id"]))
    assert service.active_context()["job_id"] == second["id"]
    with pytest.raises(JobValidationError, match="尚未完成"):
        service.create_draft()
    job_service.activate_job(int(matching_environment["job"]["id"]))
    job_service.archive_job(int(matching_environment["job"]["id"]))
    assert jobs.get_active_job() is None
    with pytest.raises(JobValidationError, match="设置当前"):
        service.create_draft()
