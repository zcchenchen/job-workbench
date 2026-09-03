"""不依赖AI的明确技能、学历、年限和偏好规则。"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from job_workbench.database import database_connection
from job_workbench.matching.models import RuleSuggestion


SKILL_ALIASES = {
    "python": "Python",
    "playwright": "Playwright",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
}

EDUCATION_RANKS = {
    "初中": 1,
    "高中": 2,
    "中专": 2,
    "大专": 3,
    "专科": 3,
    "本科": 4,
    "学士": 4,
    "硕士": 5,
    "研究生": 5,
    "博士": 6,
}


def normalize_skill_name(value: str) -> str:
    normalized = " ".join(value.strip().split())
    return SKILL_ALIASES.get(normalized.casefold(), normalized)


def profile_snapshot_hash(database_path: Path, profile_id: int) -> str:
    """对匹配依赖的职业画像数据生成稳定指纹，不包含岗位库数据。"""
    payload: dict[str, list[dict[str, Any]]] = {}
    with database_connection(database_path) as connection:
        queries = {
            "candidate_profiles": (
                "SELECT * FROM candidate_profiles WHERE id = ? ORDER BY id",
                (profile_id,),
            ),
            "career_preferences": (
                "SELECT * FROM career_preferences WHERE profile_id = ? ORDER BY id",
                (profile_id,),
            ),
            "experiences": (
                "SELECT * FROM experiences WHERE profile_id = ? ORDER BY id",
                (profile_id,),
            ),
            "projects": (
                "SELECT * FROM projects WHERE profile_id = ? ORDER BY id",
                (profile_id,),
            ),
            "skills": (
                "SELECT * FROM skills WHERE profile_id = ? ORDER BY id",
                (profile_id,),
            ),
            "skill_evidence": (
                """
                SELECT se.* FROM skill_evidence se
                JOIN skills s ON s.id = se.skill_id
                WHERE s.profile_id = ? ORDER BY se.id
                """,
                (profile_id,),
            ),
            "source_documents": (
                """
                SELECT * FROM source_documents
                WHERE profile_id = ? AND document_type != 'job_description'
                ORDER BY id
                """,
                (profile_id,),
            ),
            "content_evidence_links": (
                """
                SELECT l.* FROM content_evidence_links l
                JOIN source_documents d ON d.id = l.source_document_id
                WHERE d.profile_id = ? AND d.document_type != 'job_description'
                ORDER BY l.id
                """,
                (profile_id,),
            ),
        }
        for name, (sql, parameters) in queries.items():
            payload[name] = [dict(row) for row in connection.execute(sql, parameters)]
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _requirement_text(requirement: dict[str, Any]) -> str:
    return " ".join(
        part
        for part in (
            str(requirement.get("structured_description", "")).strip(),
            str(requirement.get("original_text", "")).strip(),
        )
        if part
    )


def _education_rank(text: str) -> tuple[str, int] | None:
    found = [
        (label, rank) for label, rank in EDUCATION_RANKS.items() if label in text
    ]
    return max(found, key=lambda item: item[1]) if found else None


def suggest_education(
    requirement: dict[str, Any], profile: dict[str, Any]
) -> RuleSuggestion:
    required = _education_rank(_requirement_text(requirement))
    actual = _education_rank(str(profile.get("highest_education", "")))
    if required is None or actual is None:
        return RuleSuggestion("unverified", "学历信息不完整，需要人工确认。")
    if actual[1] >= required[1]:
        return RuleSuggestion(
            "matched", f"JD要求{required[0]}，职业画像记录为{actual[0]}。"
        )
    return RuleSuggestion(
        "gap", f"JD要求{required[0]}，职业画像记录为{actual[0]}。"
    )


def suggest_experience_years(
    requirement: dict[str, Any], profile: dict[str, Any]
) -> RuleSuggestion:
    match = re.search(r"(\d+(?:\.\d+)?)\s*年", _requirement_text(requirement))
    if match is None:
        return RuleSuggestion("unverified", "未发现明确的工作年限数字。")
    required = float(match.group(1))
    actual = float(profile.get("years_of_experience") or 0)
    if actual >= required:
        return RuleSuggestion(
            "matched", f"JD要求至少{required:g}年，职业画像记录为{actual:g}年。"
        )
    return RuleSuggestion(
        "gap", f"JD要求至少{required:g}年，职业画像记录为{actual:g}年。"
    )


def suggest_skill(
    requirement: dict[str, Any], evidence_data: dict[str, Any]
) -> RuleSuggestion:
    text = _requirement_text(requirement)
    skills = evidence_data["skills"]
    matched_skill = None
    for skill in skills:
        canonical = normalize_skill_name(str(skill["skill_name"]))
        aliases = {
            alias for alias, target in SKILL_ALIASES.items() if target == canonical
        }
        aliases.add(canonical.casefold())
        if any(alias in text.casefold() for alias in aliases):
            matched_skill = skill
            break
    if matched_skill is None:
        return RuleSuggestion("gap", "职业画像中未找到名称一致的技能。")
    skill_id = int(matched_skill["id"])
    evidence = evidence_data["skill_evidence_by_skill"].get(skill_id, [])
    real_evidence = [
        item
        for item in evidence
        if item.get("project_id") is not None or item.get("experience_id") is not None
    ]
    keys = [f"skill:{skill_id}"]
    for item in real_evidence:
        keys.append(f"skill_evidence:{item['id']}")
        if item.get("project_id") is not None:
            keys.append(f"project:{item['project_id']}")
        if item.get("experience_id") is not None:
            keys.append(f"experience:{item['experience_id']}")
    is_credible = (
        bool(matched_skill["has_real_project_usage"])
        and int(matched_skill["proficiency_level"]) >= 3
        and bool(real_evidence)
    )
    if is_credible:
        return RuleSuggestion(
            "matched",
            f"找到{matched_skill['skill_name']}及真实经历关联。",
            tuple(dict.fromkeys(keys)),
        )
    return RuleSuggestion(
        "partial",
        f"已记录{matched_skill['skill_name']}，但真实项目证据或熟练程度不足。",
        tuple(dict.fromkeys(keys)),
    )


def suggest_work_condition(
    requirement: dict[str, Any], preferences: dict[str, Any] | None
) -> RuleSuggestion:
    if not preferences:
        return RuleSuggestion("unverified", "职业偏好尚未填写。")
    text = _requirement_text(requirement)
    cities = preferences.get("target_cities", [])
    if isinstance(cities, str):
        try:
            cities = json.loads(cities)
        except json.JSONDecodeError:
            cities = []
    for city in cities:
        if str(city) and str(city) in text:
            return RuleSuggestion("matched", f"岗位地点与目标城市“{city}”一致。")
    schedule = str(preferences.get("work_schedule_preference", ""))
    known_schedules = ("双休", "大小周", "单休")
    required_schedule = next((item for item in known_schedules if item in text), None)
    if required_schedule and schedule and schedule != "不限":
        status = "matched" if required_schedule == schedule else "gap"
        return RuleSuggestion(
            status, f"岗位工作制为{required_schedule}，职业偏好为{schedule}。"
        )
    return RuleSuggestion("unverified", "没有可直接比较的地点或工作制信息。")


def suggest_requirement(
    requirement: dict[str, Any], evidence_data: dict[str, Any]
) -> RuleSuggestion:
    requirement_type = requirement["requirement_type"]
    if requirement_type == "skill":
        return suggest_skill(requirement, evidence_data)
    if requirement_type == "education":
        return suggest_education(requirement, evidence_data["profile"])
    if requirement_type == "experience":
        return suggest_experience_years(requirement, evidence_data["profile"])
    if requirement_type == "work_condition":
        return suggest_work_condition(requirement, evidence_data.get("preferences"))
    return RuleSuggestion(
        "unverified", "该要求需要人工选择真实经历、项目或其他证据。"
    )
