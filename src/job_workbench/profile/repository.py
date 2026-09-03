"""职业画像数据访问层，集中管理参数化 SQL。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

from job_workbench.database import database_connection
from job_workbench.profile.validation import (
    ValidationError,
    deserialize_string_list,
    parse_iso_date,
    serialize_string_list,
    validate_date_range,
    validate_email,
    validate_fact_status,
    validate_phone,
    validate_proficiency_level,
    validate_years_of_experience,
)


class ProfileLimitError(ValidationError):
    """V1 单职业画像限制。"""


class RecordNotFoundError(ValidationError):
    """目标记录不存在。"""


class DuplicateSkillError(ValidationError):
    """同一画像中存在同名有效技能。"""


class InvalidReferenceError(ValidationError):
    """关联记录不存在或不属于当前职业画像。"""


def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class ProfileRepository:
    """职业画像阶段的最小数据访问接口。"""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def get_profile(self) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    "SELECT * FROM candidate_profiles ORDER BY id LIMIT 1"
                ).fetchone()
            )

    def create_profile(self, values: dict[str, Any]) -> int:
        payload = self._validate_profile(values)
        with database_connection(self.database_path) as connection:
            if connection.execute("SELECT COUNT(*) FROM candidate_profiles").fetchone()[0]:
                raise ProfileLimitError("V1 只允许维护一个职业画像。")
            cursor = connection.execute(
                """
                INSERT INTO candidate_profiles(
                    full_name, phone, email, current_city, years_of_experience,
                    highest_education, major, english_level, job_search_status, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                tuple(payload.values()),
            )
            return int(cursor.lastrowid)

    def update_profile(self, profile_id: int, values: dict[str, Any]) -> None:
        payload = self._validate_profile(values)
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE candidate_profiles SET
                    full_name = ?, phone = ?, email = ?, current_city = ?,
                    years_of_experience = ?, highest_education = ?, major = ?,
                    english_level = ?, job_search_status = ?, summary = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (*payload.values(), profile_id),
            )
            if cursor.rowcount != 1:
                raise RecordNotFoundError("职业画像不存在。")

    @staticmethod
    def _validate_profile(values: dict[str, Any]) -> dict[str, Any]:
        return {
            "full_name": str(values.get("full_name", "")).strip(),
            "phone": validate_phone(str(values.get("phone", ""))),
            "email": validate_email(str(values.get("email", ""))),
            "current_city": str(values.get("current_city", "")).strip(),
            "years_of_experience": validate_years_of_experience(
                values.get("years_of_experience", 0)
            ),
            "highest_education": str(values.get("highest_education", "")).strip(),
            "major": str(values.get("major", "")).strip(),
            "english_level": str(values.get("english_level", "")).strip(),
            "job_search_status": str(values.get("job_search_status", "")).strip(),
            "summary": str(values.get("summary", "")).strip(),
        }

    def get_preferences(self, profile_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            result = _dict(
                connection.execute(
                    "SELECT * FROM career_preferences WHERE profile_id = ?",
                    (profile_id,),
                ).fetchone()
            )
        if result is not None:
            for field in ("target_roles", "target_cities", "technical_direction_preference"):
                result[field] = deserialize_string_list(result[field])
            for field in ("accept_outsourcing", "accept_onsite", "accept_business_travel"):
                result[field] = bool(result[field])
        return result

    def save_preferences(self, profile_id: int, values: dict[str, Any]) -> None:
        salary_min = values.get("expected_salary_min")
        salary_max = values.get("expected_salary_max")
        salary_min = None if salary_min in (None, "") else float(salary_min)
        salary_max = None if salary_max in (None, "") else float(salary_max)
        if salary_min is not None and salary_min < 0:
            raise ValidationError("最低期望薪资不能为负数。")
        if salary_max is not None and salary_max < 0:
            raise ValidationError("最高期望薪资不能为负数。")
        if salary_min is not None and salary_max is not None and salary_min > salary_max:
            raise ValidationError("最低期望薪资不能高于最高期望薪资。")
        payload = (
            serialize_string_list(values.get("target_roles", [])),
            serialize_string_list(values.get("target_cities", [])),
            salary_min,
            salary_max,
            str(values.get("work_schedule_preference", "")).strip(),
            str(values.get("office_mode_preference", "")).strip(),
            str(values.get("company_type_preference", "")).strip(),
            int(bool(values.get("accept_outsourcing", False))),
            int(bool(values.get("accept_onsite", False))),
            int(bool(values.get("accept_business_travel", False))),
            serialize_string_list(values.get("technical_direction_preference", [])),
            str(values.get("notes", "")).strip(),
        )
        with database_connection(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO career_preferences(
                    profile_id, target_roles, target_cities, expected_salary_min,
                    expected_salary_max, work_schedule_preference,
                    office_mode_preference, company_type_preference,
                    accept_outsourcing, accept_onsite, accept_business_travel,
                    technical_direction_preference, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    target_roles = excluded.target_roles,
                    target_cities = excluded.target_cities,
                    expected_salary_min = excluded.expected_salary_min,
                    expected_salary_max = excluded.expected_salary_max,
                    work_schedule_preference = excluded.work_schedule_preference,
                    office_mode_preference = excluded.office_mode_preference,
                    company_type_preference = excluded.company_type_preference,
                    accept_outsourcing = excluded.accept_outsourcing,
                    accept_onsite = excluded.accept_onsite,
                    accept_business_travel = excluded.accept_business_travel,
                    technical_direction_preference = excluded.technical_direction_preference,
                    notes = excluded.notes,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (profile_id, *payload),
            )

    def list_experiences(self, profile_id: int, *, include_archived: bool = False) -> list[dict[str, Any]]:
        condition = "" if include_archived else "AND archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM experiences
                WHERE profile_id = ? {condition}
                ORDER BY start_date DESC, id DESC
                """,
                (profile_id,),
            ).fetchall()
        result = [dict(row) for row in rows]
        for item in result:
            item["is_current"] = bool(item["is_current"])
            item["business_domains"] = deserialize_string_list(item["business_domains"])
        return result

    def save_experience(
        self, profile_id: int, values: dict[str, Any], *, experience_id: int | None = None
    ) -> int:
        start, end = validate_date_range(
            str(values.get("start_date", "")),
            values.get("end_date"),
            is_current=bool(values.get("is_current", False)),
        )
        existing_fact_status = "confirmed"
        if experience_id is not None and "fact_status" not in values:
            with database_connection(self.database_path) as connection:
                existing = connection.execute(
                    """
                    SELECT fact_status FROM experiences
                    WHERE id = ? AND profile_id = ?
                    """,
                    (experience_id, profile_id),
                ).fetchone()
            if existing is None:
                raise RecordNotFoundError("工作经历不存在。")
            existing_fact_status = str(existing["fact_status"])
        fact_status = validate_fact_status(
            str(values.get("fact_status", existing_fact_status))
        )
        if fact_status == "archived":
            raise ValidationError("请使用归档操作归档工作经历。")
        company_name = str(values.get("company_name", "")).strip()
        position = str(values.get("position", "")).strip()
        if not company_name or not position:
            raise ValidationError("公司名称和职位不能为空。")
        payload = (
            company_name,
            position,
            start,
            end,
            int(bool(values.get("is_current", False))),
            str(values.get("responsibilities", "")).strip(),
            str(values.get("achievements", "")).strip(),
            serialize_string_list(values.get("business_domains", [])),
            fact_status,
        )
        with database_connection(self.database_path) as connection:
            if experience_id is None:
                cursor = connection.execute(
                    """
                    INSERT INTO experiences(
                        profile_id, company_name, position, start_date, end_date,
                        is_current, responsibilities, achievements, business_domains,
                        fact_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (profile_id, *payload),
                )
                return int(cursor.lastrowid)
            cursor = connection.execute(
                """
                UPDATE experiences SET
                    company_name = ?, position = ?, start_date = ?, end_date = ?,
                    is_current = ?, responsibilities = ?, achievements = ?,
                    business_domains = ?, fact_status = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND profile_id = ?
                """,
                (*payload, experience_id, profile_id),
            )
            if cursor.rowcount != 1:
                raise RecordNotFoundError("工作经历不存在。")
            return experience_id

    def archive_experience(self, profile_id: int, experience_id: int) -> None:
        self._archive("experiences", profile_id, experience_id)

    def list_projects(self, profile_id: int, *, include_archived: bool = False) -> list[dict[str, Any]]:
        condition = "" if include_archived else "AND p.archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT p.*, e.company_name
                FROM projects p
                LEFT JOIN experiences e ON e.id = p.experience_id
                WHERE p.profile_id = ? {condition}
                ORDER BY p.start_date DESC, p.id DESC
                """,
                (profile_id,),
            ).fetchall()
        result = [dict(row) for row in rows]
        for item in result:
            item["technologies"] = deserialize_string_list(item["technologies"])
            item["business_domains"] = deserialize_string_list(item["business_domains"])
        return result

    def save_project(
        self, profile_id: int, values: dict[str, Any], *, project_id: int | None = None
    ) -> int:
        start = parse_iso_date(str(values.get("start_date", "")), field_name="开始日期")
        if start is None:
            raise ValidationError("开始日期不能为空。")
        end = parse_iso_date(values.get("end_date"), field_name="结束日期")
        if end is not None and start > end:
            raise ValidationError("开始日期不能晚于结束日期。")
        experience_id = values.get("experience_id")
        experience_id = int(experience_id) if experience_id not in (None, "") else None
        if experience_id is not None and not self._belongs_to_profile(
            "experiences", experience_id, profile_id
        ):
            raise InvalidReferenceError("关联的工作经历不存在或不属于当前职业画像。")
        project_name = str(values.get("project_name", "")).strip()
        if not project_name:
            raise ValidationError("项目名称不能为空。")
        existing: dict[str, Any] | None = None
        if project_id is not None:
            with database_connection(self.database_path) as connection:
                existing = _dict(
                    connection.execute(
                        """
                        SELECT business_domains, fact_status
                        FROM projects
                        WHERE id = ? AND profile_id = ?
                        """,
                        (project_id, profile_id),
                    ).fetchone()
                )
            if existing is None:
                raise RecordNotFoundError("项目经历不存在。")
        business_domains = (
            values["business_domains"]
            if "business_domains" in values
            else deserialize_string_list(
                str(existing["business_domains"]) if existing is not None else "[]"
            )
        )
        fact_status = validate_fact_status(
            str(
                values.get(
                    "fact_status",
                    existing["fact_status"] if existing is not None else "confirmed",
                )
            )
        )
        payload = (
            experience_id,
            project_name,
            str(values.get("role_name", "")).strip(),
            start,
            end,
            str(values.get("project_background", "")).strip(),
            str(values.get("responsibilities", "")).strip(),
            serialize_string_list(values.get("technologies", [])),
            serialize_string_list(business_domains),
            str(values.get("achievements", "")).strip(),
            fact_status,
        )
        if payload[-1] == "archived":
            raise ValidationError("请使用归档操作归档项目经历。")
        with database_connection(self.database_path) as connection:
            if project_id is None:
                cursor = connection.execute(
                    """
                    INSERT INTO projects(
                        profile_id, experience_id, project_name, role_name,
                        start_date, end_date, project_background, responsibilities,
                        technologies, business_domains, achievements, fact_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (profile_id, *payload),
                )
                return int(cursor.lastrowid)
            cursor = connection.execute(
                """
                UPDATE projects SET
                    experience_id = ?, project_name = ?, role_name = ?,
                    start_date = ?, end_date = ?, project_background = ?,
                    responsibilities = ?, technologies = ?, business_domains = ?,
                    achievements = ?, fact_status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND profile_id = ?
                """,
                (*payload, project_id, profile_id),
            )
            if cursor.rowcount != 1:
                raise RecordNotFoundError("项目经历不存在。")
            return project_id

    def archive_project(self, profile_id: int, project_id: int) -> None:
        self._archive("projects", profile_id, project_id)

    def list_skills(self, profile_id: int, *, include_archived: bool = False) -> list[dict[str, Any]]:
        condition = "" if include_archived else "AND archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM skills
                WHERE profile_id = ? {condition}
                ORDER BY skill_category, skill_name
                """,
                (profile_id,),
            ).fetchall()
        result = [dict(row) for row in rows]
        for item in result:
            for field in ("has_real_project_usage", "resume_allowed", "improvement_needed"):
                item[field] = bool(item[field])
        return result

    def save_skill(
        self, profile_id: int, values: dict[str, Any], *, skill_id: int | None = None
    ) -> int:
        skill_name = str(values.get("skill_name", "")).strip()
        if not skill_name:
            raise ValidationError("技能名称不能为空。")
        existing: dict[str, Any] | None = None
        if skill_id is not None:
            with database_connection(self.database_path) as connection:
                existing = _dict(
                    connection.execute(
                        "SELECT * FROM skills WHERE id = ? AND profile_id = ?",
                        (skill_id, profile_id),
                    ).fetchone()
                )
            if existing is None:
                raise RecordNotFoundError("技能不存在。")

        relation_provided = (
            "related_experience_id" in values or "related_project_id" in values
        )
        experience_id = values.get("related_experience_id")
        project_id = values.get("related_project_id")
        experience_id = int(experience_id) if experience_id not in (None, "") else None
        project_id = int(project_id) if project_id not in (None, "") else None
        if experience_id is not None and project_id is not None:
            raise ValidationError("一项技能一次只能关联一条工作经历或项目经历。")
        if experience_id is not None and not self._belongs_to_profile(
            "experiences", experience_id, profile_id
        ):
            raise InvalidReferenceError("关联的工作经历不存在或不属于当前职业画像。")
        if project_id is not None and not self._belongs_to_profile(
            "projects", project_id, profile_id
        ):
            raise InvalidReferenceError("关联的项目经历不存在或不属于当前职业画像。")
        has_relation = experience_id is not None or project_id is not None

        confidence_level = str(
            values.get(
                "confidence_level",
                existing["confidence_level"] if existing is not None else "low",
            )
        )
        if confidence_level not in {"low", "medium", "high"}:
            raise ValidationError("技能可信度无效。")
        if "last_used_at" in values:
            last_used_at = str(values.get("last_used_at", "")).strip() or None
        else:
            last_used_at = existing["last_used_at"] if existing is not None else None
        has_real_project_usage = bool(
            values.get(
                "has_real_project_usage",
                existing["has_real_project_usage"] if existing is not None else False,
            )
        ) or has_relation
        if "resume_allowed" in values:
            resume_allowed = bool(values["resume_allowed"])
        elif existing is not None:
            resume_allowed = bool(existing["resume_allowed"])
        else:
            resume_allowed = has_relation
        improvement_needed = bool(
            values.get(
                "improvement_needed",
                existing["improvement_needed"] if existing is not None else False,
            )
        )
        payload = (
            skill_name,
            str(values.get("skill_category", "")).strip(),
            validate_proficiency_level(
                int(
                    values.get(
                        "proficiency_level",
                        existing["proficiency_level"] if existing is not None else 1,
                    )
                )
            ),
            last_used_at,
            int(has_real_project_usage),
            confidence_level,
            int(resume_allowed),
            int(improvement_needed),
            str(values.get("notes", "")).strip(),
        )
        try:
            with database_connection(self.database_path) as connection:
                if skill_id is None:
                    cursor = connection.execute(
                        """
                        INSERT INTO skills(
                            profile_id, skill_name, skill_category, proficiency_level,
                            last_used_at, has_real_project_usage, confidence_level,
                            resume_allowed, improvement_needed, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (profile_id, *payload),
                    )
                    saved_skill_id = int(cursor.lastrowid)
                else:
                    cursor = connection.execute(
                        """
                        UPDATE skills SET
                            skill_name = ?, skill_category = ?, proficiency_level = ?,
                            last_used_at = ?, has_real_project_usage = ?,
                            confidence_level = ?, resume_allowed = ?,
                            improvement_needed = ?, notes = ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = ? AND profile_id = ?
                        """,
                        (*payload, skill_id, profile_id),
                    )
                    if cursor.rowcount != 1:
                        raise RecordNotFoundError("技能不存在。")
                    saved_skill_id = skill_id
        except sqlite3.IntegrityError as exc:
            if "ux_skills_profile_name_active" in str(exc) or "skills.profile_id" in str(exc):
                raise DuplicateSkillError("当前职业画像中已存在同名有效技能。") from exc
            raise
        if relation_provided:
            self._sync_automatic_skill_relation(
                saved_skill_id,
                experience_id=experience_id,
                project_id=project_id,
            )
        return saved_skill_id

    def _sync_automatic_skill_relation(
        self,
        skill_id: int,
        *,
        experience_id: int | None,
        project_id: int | None,
    ) -> None:
        """同步技能表单产生的一条关联，不改动用户已有的手工证据。"""
        evidence_type = (
            "work_experience"
            if experience_id is not None
            else "project_experience"
            if project_id is not None
            else None
        )
        with database_connection(self.database_path) as connection:
            automatic = connection.execute(
                """
                SELECT id FROM skill_evidence
                WHERE skill_id = ? AND usage_context = 'system:auto_skill_relation'
                  AND archived_at IS NULL
                ORDER BY id
                """,
                (skill_id,),
            ).fetchall()
            if evidence_type is None:
                connection.execute(
                    """
                    UPDATE skill_evidence
                    SET archived_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                    WHERE skill_id = ? AND usage_context = 'system:auto_skill_relation'
                      AND archived_at IS NULL
                    """,
                    (skill_id,),
                )
            else:
                reference_column = (
                    "experience_id" if experience_id is not None else "project_id"
                )
                reference_id = experience_id if experience_id is not None else project_id
                existing_relation = connection.execute(
                    f"""
                    SELECT id FROM skill_evidence
                    WHERE skill_id = ? AND evidence_type = ?
                      AND {reference_column} = ? AND archived_at IS NULL
                    ORDER BY id LIMIT 1
                    """,
                    (skill_id, evidence_type, reference_id),
                ).fetchone()
                if existing_relation is not None:
                    connection.execute(
                        """
                        UPDATE skill_evidence
                        SET archived_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                        WHERE skill_id = ? AND usage_context = 'system:auto_skill_relation'
                          AND archived_at IS NULL AND id != ?
                        """,
                        (skill_id, int(existing_relation["id"])),
                    )
                elif automatic:
                    evidence_id = int(automatic[0]["id"])
                    connection.execute(
                        """
                        UPDATE skill_evidence SET
                            evidence_type = ?, experience_id = ?, project_id = ?,
                            source_document_id = NULL,
                            evidence_description = '由技能表单自动关联的真实经历。',
                            evidence_strength = 'medium', user_confirmed = 1,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (evidence_type, experience_id, project_id, evidence_id),
                    )
                    connection.execute(
                        """
                        UPDATE skill_evidence
                        SET archived_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                        WHERE skill_id = ? AND usage_context = 'system:auto_skill_relation'
                          AND archived_at IS NULL AND id != ?
                        """,
                        (skill_id, evidence_id),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO skill_evidence(
                            skill_id, evidence_type, experience_id, project_id,
                            evidence_description, usage_context, evidence_strength,
                            user_confirmed
                        ) VALUES (?, ?, ?, ?,
                            '由技能表单自动关联的真实经历。',
                            'system:auto_skill_relation', 'medium', 1)
                        """,
                        (skill_id, evidence_type, experience_id, project_id),
                    )
        self._refresh_evidence_status(skill_id)

    def archive_skill(self, profile_id: int, skill_id: int) -> None:
        self._archive("skills", profile_id, skill_id)

    def list_skill_evidence(self, skill_id: int, *, include_archived: bool = False) -> list[dict[str, Any]]:
        condition = "" if include_archived else "AND se.archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT se.*, e.company_name, e.position, p.project_name,
                       sd.original_filename
                FROM skill_evidence se
                LEFT JOIN experiences e ON e.id = se.experience_id
                LEFT JOIN projects p ON p.id = se.project_id
                LEFT JOIN source_documents sd ON sd.id = se.source_document_id
                WHERE se.skill_id = ? {condition}
                ORDER BY se.created_at DESC, se.id DESC
                """,
                (skill_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_skill_evidence(self, skill_id: int, values: dict[str, Any]) -> int:
        profile_id = self._skill_profile_id(skill_id)
        evidence_type = str(values.get("evidence_type", ""))
        if evidence_type not in {
            "work_experience",
            "project_experience",
            "source_document",
            "learning_practice",
            "user_confirmation",
        }:
            raise ValidationError("技能证据类型无效。")
        references = {
            "experience_id": ("experiences", values.get("experience_id")),
            "project_id": ("projects", values.get("project_id")),
            "source_document_id": ("source_documents", values.get("source_document_id")),
        }
        normalized_refs: dict[str, int | None] = {}
        for field, (table, raw_id) in references.items():
            normalized = int(raw_id) if raw_id not in (None, "") else None
            if normalized is not None and not self._belongs_to_profile(table, normalized, profile_id):
                raise InvalidReferenceError(f"{field} 指向的记录不存在或不属于当前职业画像。")
            normalized_refs[field] = normalized
        required_reference = {
            "work_experience": "experience_id",
            "project_experience": "project_id",
            "source_document": "source_document_id",
        }.get(evidence_type)
        if required_reference is not None and normalized_refs[required_reference] is None:
            raise ValidationError("该证据类型必须选择对应的关联记录。")
        description = str(values.get("evidence_description", "")).strip()
        if not description:
            raise ValidationError("证据描述不能为空。")
        evidence_strength = str(values.get("evidence_strength", "low"))
        if evidence_strength not in {"low", "medium", "high"}:
            raise ValidationError("证据强度无效。")
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO skill_evidence(
                    skill_id, evidence_type, experience_id, project_id,
                    source_document_id, evidence_description, usage_context,
                    evidence_strength, user_confirmed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    skill_id,
                    evidence_type,
                    normalized_refs["experience_id"],
                    normalized_refs["project_id"],
                    normalized_refs["source_document_id"],
                    description,
                    str(values.get("usage_context", "")).strip(),
                    evidence_strength,
                    int(bool(values.get("user_confirmed", False))),
                ),
            )
            evidence_id = int(cursor.lastrowid)
        self._refresh_evidence_status(skill_id)
        return evidence_id

    def archive_skill_evidence(self, evidence_id: int) -> None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT skill_id FROM skill_evidence WHERE id = ?", (evidence_id,)
            ).fetchone()
            if row is None:
                raise RecordNotFoundError("技能证据不存在。")
            connection.execute(
                """
                UPDATE skill_evidence
                SET archived_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (evidence_id,),
            )
            skill_id = int(row["skill_id"])
        self._refresh_evidence_status(skill_id)

    def _refresh_evidence_status(self, skill_id: int) -> None:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT evidence_type, user_confirmed
                FROM skill_evidence
                WHERE skill_id = ? AND archived_at IS NULL
                """,
                (skill_id,),
            ).fetchall()
            if any(
                bool(row["user_confirmed"])
                and row["evidence_type"] in {"work_experience", "project_experience", "source_document"}
                for row in rows
            ):
                status = "credible"
            elif rows:
                status = "learning_only"
            else:
                status = "insufficient"
            connection.execute(
                """
                UPDATE skills
                SET evidence_status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (status, skill_id),
            )

    def add_source_document_record(self, profile_id: int, values: dict[str, Any]) -> int:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO source_documents(
                    profile_id, document_type, original_filename,
                    stored_relative_path, file_extension, file_size,
                    sha256, description
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    values["document_type"],
                    values["original_filename"],
                    values["stored_relative_path"],
                    values["file_extension"],
                    values["file_size"],
                    values["sha256"],
                    values.get("description", ""),
                ),
            )
            return int(cursor.lastrowid)

    def find_source_document_by_sha256(self, profile_id: int, sha256: str) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    """
                    SELECT * FROM source_documents
                    WHERE profile_id = ? AND sha256 = ?
                    """,
                    (profile_id, sha256),
                ).fetchone()
            )

    def get_source_document(self, document_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    "SELECT * FROM source_documents WHERE id = ?", (document_id,)
                ).fetchone()
            )

    def list_source_documents(
        self, profile_id: int, *, include_archived: bool = True
    ) -> list[dict[str, Any]]:
        condition = "" if include_archived else "AND archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM source_documents
                WHERE profile_id = ? {condition}
                ORDER BY uploaded_at DESC, id DESC
                """,
                (profile_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def archive_source_document(self, document_id: int) -> None:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE source_documents SET archived_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (document_id,),
            )
            if cursor.rowcount != 1:
                raise RecordNotFoundError("原始材料记录不存在。")

    def add_content_evidence_link(
        self, document_id: int, target_type: str, target_id: int, relation_type: str = "supports"
    ) -> int:
        allowed_tables = {
            "experience": "experiences",
            "project": "projects",
            "skill_evidence": "skill_evidence",
        }
        if target_type not in {*allowed_tables, "fact_confirmation"}:
            raise ValidationError("引用目标类型无效。")
        if self.get_source_document(document_id) is None:
            raise InvalidReferenceError("原始材料不存在。")
        if target_type in allowed_tables:
            with database_connection(self.database_path) as connection:
                target = connection.execute(
                    f"SELECT id FROM {allowed_tables[target_type]} WHERE id = ?",
                    (target_id,),
                ).fetchone()
            if target is None:
                raise InvalidReferenceError("引用目标不存在。")
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO content_evidence_links(
                    source_document_id, target_type, target_id, relation_type
                ) VALUES (?, ?, ?, ?)
                """,
                (document_id, target_type, target_id, relation_type),
            )
            return int(cursor.lastrowid)

    def source_document_reference_count(self, document_id: int) -> int:
        with database_connection(self.database_path) as connection:
            direct = connection.execute(
                "SELECT COUNT(*) FROM content_evidence_links WHERE source_document_id = ?",
                (document_id,),
            ).fetchone()[0]
            evidence = connection.execute(
                """
                SELECT COUNT(*) FROM skill_evidence
                WHERE source_document_id = ?
                """,
                (document_id,),
            ).fetchone()[0]
            job_references = connection.execute(
                """
                SELECT COUNT(*) FROM job_descriptions
                WHERE source_document_id = ?
                """,
                (document_id,),
            ).fetchone()[0]
            job_version_references = connection.execute(
                """
                SELECT COUNT(*) FROM job_description_versions
                WHERE source_document_id = ?
                """,
                (document_id,),
            ).fetchone()[0]
            match_evidence_references = connection.execute(
                """
                SELECT COUNT(*) FROM requirement_evidence_links
                WHERE source_document_id = ?
                """,
                (document_id,),
            ).fetchone()[0]
        return (
            int(direct)
            + int(evidence)
            + int(job_references)
            + int(job_version_references)
            + int(match_evidence_references)
        )

    def delete_source_document_record(self, document_id: int) -> None:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                "DELETE FROM source_documents WHERE id = ?", (document_id,)
            )
            if cursor.rowcount != 1:
                raise RecordNotFoundError("原始材料记录不存在。")

    def overview(self, profile_id: int) -> dict[str, int | bool]:
        with database_connection(self.database_path) as connection:
            profile = connection.execute(
                "SELECT * FROM candidate_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
            preference = connection.execute(
                "SELECT id FROM career_preferences WHERE profile_id = ?", (profile_id,)
            ).fetchone()
            counts = {
                "experience_count": connection.execute(
                    "SELECT COUNT(*) FROM experiences WHERE profile_id = ? AND archived_at IS NULL",
                    (profile_id,),
                ).fetchone()[0],
                "project_count": connection.execute(
                    "SELECT COUNT(*) FROM projects WHERE profile_id = ? AND archived_at IS NULL",
                    (profile_id,),
                ).fetchone()[0],
                "skill_count": connection.execute(
                    "SELECT COUNT(*) FROM skills WHERE profile_id = ? AND archived_at IS NULL",
                    (profile_id,),
                ).fetchone()[0],
                "linked_skill_count": connection.execute(
                    """
                    SELECT COUNT(DISTINCT s.id)
                    FROM skills s
                    WHERE s.profile_id = ? AND s.archived_at IS NULL
                      AND EXISTS (
                          SELECT 1 FROM skill_evidence se
                          WHERE se.skill_id = s.id AND se.archived_at IS NULL
                            AND se.evidence_type IN (
                                'work_experience', 'project_experience'
                            )
                      )
                    """,
                    (profile_id,),
                ).fetchone()[0],
                "unlinked_skill_count": connection.execute(
                    """
                    SELECT COUNT(*) FROM skills s
                    WHERE s.profile_id = ? AND s.archived_at IS NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM skill_evidence se
                          WHERE se.skill_id = s.id AND se.archived_at IS NULL
                            AND se.evidence_type IN (
                                'work_experience', 'project_experience'
                            )
                      )
                    """,
                    (profile_id,),
                ).fetchone()[0],
                "source_document_count": connection.execute(
                    """
                    SELECT COUNT(*) FROM source_documents
                    WHERE profile_id = ? AND archived_at IS NULL
                    """,
                    (profile_id,),
                ).fetchone()[0],
                "archived_count": sum(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE {where} AND archived_at IS NOT NULL",
                        params,
                    ).fetchone()[0]
                    for table, where, params in (
                        ("experiences", "profile_id = ?", (profile_id,)),
                        ("projects", "profile_id = ?", (profile_id,)),
                        ("skills", "profile_id = ?", (profile_id,)),
                        ("source_documents", "profile_id = ?", (profile_id,)),
                        (
                            "skill_evidence",
                            "skill_id IN (SELECT id FROM skills WHERE profile_id = ?)",
                            (profile_id,),
                        ),
                    )
                ),
            }
        complete_fields = ("full_name", "current_city", "job_search_status")
        # 保留旧键名，避免已有调用方因概览文案简化而中断。
        counts["evidenced_skill_count"] = counts["linked_skill_count"]
        counts["insufficient_skill_count"] = counts["unlinked_skill_count"]
        counts["profile_complete"] = bool(profile) and all(profile[field] for field in complete_fields)
        counts["preferences_complete"] = preference is not None
        return counts

    def _archive(self, table: str, profile_id: int, record_id: int) -> None:
        if table not in {"experiences", "projects", "skills"}:
            raise ValueError("不允许归档该表。")
        status_update = ", fact_status = 'archived'" if table in {"experiences", "projects"} else ""
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                f"""
                UPDATE {table}
                SET archived_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                    {status_update}
                WHERE id = ? AND profile_id = ?
                """,
                (record_id, profile_id),
            )
            if cursor.rowcount != 1:
                raise RecordNotFoundError("记录不存在。")

    def _belongs_to_profile(self, table: str, record_id: int, profile_id: int) -> bool:
        if table not in {"experiences", "projects", "source_documents"}:
            raise ValueError("不允许检查该表。")
        with database_connection(self.database_path) as connection:
            return (
                connection.execute(
                    f"SELECT id FROM {table} WHERE id = ? AND profile_id = ?",
                    (record_id, profile_id),
                ).fetchone()
                is not None
            )

    def _skill_profile_id(self, skill_id: int) -> int:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT profile_id FROM skills WHERE id = ? AND archived_at IS NULL",
                (skill_id,),
            ).fetchone()
        if row is None:
            raise RecordNotFoundError("技能不存在或已归档。")
        return int(row["profile_id"])
