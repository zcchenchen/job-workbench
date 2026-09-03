"""岗位匹配版本、逐项结果和证据关联的数据访问层。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from job_workbench.database import database_connection
from job_workbench.jobs.validators import JobValidationError


class MatchNotFoundError(JobValidationError):
    """匹配版本或逐项结果不存在。"""


class MatchLockedError(JobValidationError):
    """已确认的匹配版本不可直接修改。"""


class MatchDraftExistsError(JobValidationError):
    """当前输入已经存在匹配草稿。"""


class MatchingRepository:
    """集中管理岗位匹配SQL，并以单条事务保存结果和证据。"""

    EVIDENCE_ID_COLUMNS = {
        "experience": "experience_id",
        "project": "project_id",
        "skill": "skill_id",
        "skill_evidence": "skill_evidence_id",
        "source_document": "source_document_id",
    }

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path.resolve()

    def get_active_context(self) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT j.id AS job_id, j.job_code, j.job_title, j.company_name,
                       j.city, j.archived_at,
                       s.id AS structure_version_id,
                       s.version_number AS structure_version_number,
                       s.job_version_id,
                       s.confirmation_status AS structure_status,
                       CASE WHEN s.job_version_id = (
                           SELECT id FROM job_description_versions
                           WHERE job_id = j.id
                           ORDER BY version_number DESC LIMIT 1
                       ) THEN 0 ELSE 1 END AS structure_outdated
                FROM active_job_state a
                JOIN job_descriptions j ON j.id = a.job_id
                LEFT JOIN job_structure_versions s
                  ON s.job_id = j.id
                 AND s.is_current = 1
                 AND s.archived_at IS NULL
                WHERE a.id = 1 AND a.job_id IS NOT NULL
                """
            ).fetchone()
        return dict(row) if row is not None else None

    def create_draft(
        self,
        *,
        job_id: int,
        job_version_id: int,
        structure_version_id: int,
        profile_id: int,
        profile_snapshot_hash: str,
        copy_from_match_id: int | None = None,
    ) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                """
                SELECT j.id FROM active_job_state a
                JOIN job_descriptions j ON j.id = a.job_id
                WHERE a.id = 1 AND j.id = ? AND j.archived_at IS NULL
                """,
                (job_id,),
            ).fetchone()
            if active is None:
                raise JobValidationError("只能为当前激活且未归档的岗位创建匹配版本。")
            structure = connection.execute(
                """
                SELECT id FROM job_structure_versions
                WHERE id = ? AND job_id = ? AND job_version_id = ?
                  AND confirmation_status = 'confirmed' AND archived_at IS NULL
                """,
                (structure_version_id, job_id, job_version_id),
            ).fetchone()
            if structure is None:
                raise JobValidationError("当前岗位缺少有效且已确认的JD结构化版本。")
            profile = connection.execute(
                "SELECT id FROM candidate_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            if profile is None:
                raise JobValidationError("职业画像不存在。")
            current = connection.execute(
                """
                SELECT * FROM job_match_versions
                WHERE job_id = ? AND is_current = 1 AND archived_at IS NULL
                """,
                (job_id,),
            ).fetchone()
            if (
                current is not None
                and current["status"] == "draft"
                and int(current["job_version_id"]) == job_version_id
                and int(current["jd_structure_version_id"]) == structure_version_id
                and current["profile_snapshot_hash"] == profile_snapshot_hash
            ):
                raise MatchDraftExistsError("当前输入已经存在匹配草稿，请继续编辑。")
            next_version = int(
                connection.execute(
                    """
                    SELECT COALESCE(MAX(version_number), 0) + 1
                    FROM job_match_versions WHERE job_id = ?
                    """,
                    (job_id,),
                ).fetchone()[0]
            )
            if current is not None:
                new_status = current["status"]
                archived_at = None
                if current["status"] == "draft":
                    new_status = "archived"
                    archived_at = "CURRENT_TIMESTAMP"
                elif (
                    int(current["job_version_id"]) != job_version_id
                    or int(current["jd_structure_version_id"]) != structure_version_id
                    or current["profile_snapshot_hash"] != profile_snapshot_hash
                ):
                    new_status = "outdated"
                connection.execute(
                    f"""
                    UPDATE job_match_versions
                    SET is_current = 0, status = ?,
                        superseded_at = CURRENT_TIMESTAMP,
                        archived_at = {archived_at or 'archived_at'},
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (new_status, int(current["id"])),
                )
            cursor = connection.execute(
                """
                INSERT INTO job_match_versions(
                    job_id, job_version_id, jd_structure_version_id,
                    profile_id, profile_snapshot_hash, version_number,
                    status, is_current
                ) VALUES (?, ?, ?, ?, ?, ?, 'draft', 1)
                """,
                (
                    job_id,
                    job_version_id,
                    structure_version_id,
                    profile_id,
                    profile_snapshot_hash,
                    next_version,
                ),
            )
            match_id = int(cursor.lastrowid)
            source_items = self._copy_source_items(connection, copy_from_match_id)
            requirements = connection.execute(
                """
                SELECT * FROM job_requirements
                WHERE structure_version_id = ?
                  AND archived_at IS NULL
                  AND confirmation_status = 'confirmed'
                ORDER BY display_order, id
                """,
                (structure_version_id,),
            ).fetchall()
            for requirement in requirements:
                key = (
                    requirement["requirement_type"],
                    requirement["original_text"].strip(),
                )
                source = source_items.get(key)
                values = (
                    source
                    if source is not None
                    else {
                        "match_status": "unverified",
                        "risk_level": "medium",
                        "evidence_summary": "",
                        "resume_strategy": "pending",
                        "resume_strategy_note": "",
                        "interview_strategy": "normal",
                        "interview_strategy_note": "",
                        "notes": "",
                        "user_confirmed": 0,
                        "evidence_links": [],
                    }
                )
                item_cursor = connection.execute(
                    """
                    INSERT INTO job_requirement_matches(
                        match_version_id, requirement_id, match_status,
                        risk_level, evidence_summary, resume_strategy,
                        resume_strategy_note, interview_strategy,
                        interview_strategy_note, notes, user_confirmed
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        match_id,
                        int(requirement["id"]),
                        values["match_status"],
                        values["risk_level"],
                        values["evidence_summary"],
                        values["resume_strategy"],
                        values["resume_strategy_note"],
                        values["interview_strategy"],
                        values["interview_strategy_note"],
                        values["notes"],
                        values["user_confirmed"],
                    ),
                )
                new_item_id = int(item_cursor.lastrowid)
                for link in values["evidence_links"]:
                    self._insert_evidence(connection, new_item_id, link)
        match = self.get_match(match_id)
        assert match is not None
        return match

    def _copy_source_items(
        self, connection: sqlite3.Connection, source_match_id: int | None
    ) -> dict[tuple[str, str], dict[str, Any]]:
        if source_match_id is None:
            return {}
        rows = connection.execute(
            """
            SELECT rm.*, r.requirement_type, r.original_text
            FROM job_requirement_matches rm
            JOIN job_requirements r ON r.id = rm.requirement_id
            WHERE rm.match_version_id = ?
            ORDER BY rm.id
            """,
            (source_match_id,),
        ).fetchall()
        result: dict[tuple[str, str], dict[str, Any]] = {}
        duplicate_keys: set[tuple[str, str]] = set()
        for row in rows:
            key = (row["requirement_type"], row["original_text"].strip())
            if key in result:
                duplicate_keys.add(key)
                continue
            item = dict(row)
            links = connection.execute(
                "SELECT * FROM requirement_evidence_links WHERE requirement_match_id = ?",
                (int(row["id"]),),
            ).fetchall()
            item["evidence_links"] = [dict(link) for link in links]
            result[key] = item
        for key in duplicate_keys:
            result.pop(key, None)
        return result

    @classmethod
    def _insert_evidence(
        cls,
        connection: sqlite3.Connection,
        requirement_match_id: int,
        link: dict[str, Any],
    ) -> None:
        evidence_type = link["evidence_type"]
        id_column = cls.EVIDENCE_ID_COLUMNS[evidence_type]
        columns = {
            "experience_id": None,
            "project_id": None,
            "skill_id": None,
            "skill_evidence_id": None,
            "source_document_id": None,
        }
        columns[id_column] = int(link.get(id_column) or link.get("evidence_id"))
        connection.execute(
            """
            INSERT INTO requirement_evidence_links(
                requirement_match_id, evidence_type, experience_id,
                project_id, skill_id, skill_evidence_id, source_document_id,
                relevance, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                requirement_match_id,
                evidence_type,
                columns["experience_id"],
                columns["project_id"],
                columns["skill_id"],
                columns["skill_evidence_id"],
                columns["source_document_id"],
                link.get("relevance", "medium"),
                str(link.get("notes", "")),
            ),
        )

    def get_match(self, match_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT mv.*, j.job_code, j.job_title, j.company_name, j.city,
                       s.version_number AS structure_version_number,
                       jv.version_number AS job_version_number,
                       p.full_name AS profile_name,
                       (SELECT id FROM job_description_versions
                        WHERE job_id = mv.job_id
                        ORDER BY version_number DESC LIMIT 1) AS latest_job_version_id,
                       (SELECT id FROM job_structure_versions
                        WHERE job_id = mv.job_id AND is_current = 1
                          AND confirmation_status = 'confirmed'
                          AND archived_at IS NULL LIMIT 1) AS current_structure_version_id
                FROM job_match_versions mv
                JOIN job_descriptions j ON j.id = mv.job_id
                JOIN job_description_versions jv ON jv.id = mv.job_version_id
                JOIN job_structure_versions s ON s.id = mv.jd_structure_version_id
                JOIN candidate_profiles p ON p.id = mv.profile_id
                WHERE mv.id = ?
                """,
                (match_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def get_current_match(self, job_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT id FROM job_match_versions
                WHERE job_id = ? AND is_current = 1 AND archived_at IS NULL
                """,
                (job_id,),
            ).fetchone()
        return self.get_match(int(row["id"])) if row is not None else None

    def list_matches(self, job_id: int) -> list[dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id FROM job_match_versions
                WHERE job_id = ? ORDER BY version_number DESC
                """,
                (job_id,),
            ).fetchall()
        return [
            match
            for row in rows
            if (match := self.get_match(int(row["id"]))) is not None
        ]

    def list_match_items(self, match_id: int) -> list[dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT rm.*, r.requirement_type, r.original_text,
                       r.structured_description, r.importance, r.is_mandatory,
                       r.source_location, r.display_order,
                       (SELECT COUNT(*) FROM requirement_evidence_links el
                        WHERE el.requirement_match_id = rm.id) AS evidence_count
                FROM job_requirement_matches rm
                JOIN job_requirements r ON r.id = rm.requirement_id
                WHERE rm.match_version_id = ?
                ORDER BY r.display_order, r.id
                """,
                (match_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_evidence_links(self, requirement_match_id: int) -> list[dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT el.*,
                       CASE el.evidence_type
                           WHEN 'experience' THEN e.company_name || '｜' || e.position
                           WHEN 'project' THEN p.project_name
                           WHEN 'skill' THEN s.skill_name
                           WHEN 'skill_evidence' THEN ss.skill_name || '｜' || se.evidence_description
                           WHEN 'source_document' THEN d.original_filename
                       END AS evidence_label
                FROM requirement_evidence_links el
                LEFT JOIN experiences e ON e.id = el.experience_id
                LEFT JOIN projects p ON p.id = el.project_id
                LEFT JOIN skills s ON s.id = el.skill_id
                LEFT JOIN skill_evidence se ON se.id = el.skill_evidence_id
                LEFT JOIN skills ss ON ss.id = se.skill_id
                LEFT JOIN source_documents d ON d.id = el.source_document_id
                WHERE el.requirement_match_id = ?
                ORDER BY el.id
                """,
                (requirement_match_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_item_bundle(
        self,
        requirement_match_id: int,
        values: dict[str, Any],
        evidence_links: list[dict[str, Any]],
    ) -> None:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT rm.match_version_id, mv.status
                FROM job_requirement_matches rm
                JOIN job_match_versions mv ON mv.id = rm.match_version_id
                WHERE rm.id = ?
                """,
                (requirement_match_id,),
            ).fetchone()
            if row is None:
                raise MatchNotFoundError("逐项匹配记录不存在。")
            if row["status"] != "draft":
                raise MatchLockedError("已确认的匹配版本不可直接修改，请复制为新草稿。")
            connection.execute(
                """
                UPDATE job_requirement_matches SET
                    match_status = ?, risk_level = ?, evidence_summary = ?,
                    resume_strategy = ?, resume_strategy_note = ?,
                    interview_strategy = ?, interview_strategy_note = ?,
                    notes = ?, user_confirmed = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    values["match_status"],
                    values["risk_level"],
                    values["evidence_summary"],
                    values["resume_strategy"],
                    values["resume_strategy_note"],
                    values["interview_strategy"],
                    values["interview_strategy_note"],
                    values["notes"],
                    values["user_confirmed"],
                    requirement_match_id,
                ),
            )
            connection.execute(
                "DELETE FROM requirement_evidence_links WHERE requirement_match_id = ?",
                (requirement_match_id,),
            )
            for link in evidence_links:
                self._insert_evidence(connection, requirement_match_id, link)
            if (
                values["match_status"] == "matched"
                and not evidence_links
                and not values["user_confirmed"]
            ):
                raise JobValidationError(
                    "标记为匹配时必须关联真实证据，或由用户明确确认。"
                )
            connection.execute(
                "UPDATE job_match_versions SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (int(row["match_version_id"]),),
            )

    def update_decision(self, match_id: int, values: dict[str, str]) -> None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT status FROM job_match_versions WHERE id = ?", (match_id,)
            ).fetchone()
            if row is None:
                raise MatchNotFoundError("匹配版本不存在。")
            if row["status"] != "draft":
                raise MatchLockedError("已确认的匹配版本不可直接修改。")
            connection.execute(
                """
                UPDATE job_match_versions SET
                    recommendation_status = ?, application_priority = ?,
                    summary_notes = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    values["recommendation_status"],
                    values["application_priority"],
                    values["summary_notes"],
                    match_id,
                ),
            )

    def confirm_match(self, match_id: int) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            match = connection.execute(
                "SELECT * FROM job_match_versions WHERE id = ?", (match_id,)
            ).fetchone()
            if match is None:
                raise MatchNotFoundError("匹配版本不存在。")
            if match["status"] != "draft":
                raise MatchLockedError("该匹配版本不是可确认的草稿。")
            counts = connection.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN user_confirmed = 1 THEN 1 ELSE 0 END) AS confirmed
                FROM job_requirement_matches WHERE match_version_id = ?
                """,
                (match_id,),
            ).fetchone()
            if int(counts["total"] or 0) == 0:
                raise JobValidationError("匹配版本没有可确认的JD要求。")
            if int(counts["confirmed"] or 0) != int(counts["total"]):
                raise JobValidationError("仍有逐项匹配尚未由用户确认。")
            connection.execute(
                """
                UPDATE job_match_versions
                SET status = 'confirmed', confirmed_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (match_id,),
            )
        result = self.get_match(match_id)
        assert result is not None
        return result

    def evidence_data(self, profile_id: int) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            profile_row = connection.execute(
                "SELECT * FROM candidate_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
            if profile_row is None:
                raise JobValidationError("职业画像不存在。")
            preference_row = connection.execute(
                "SELECT * FROM career_preferences WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()
            experiences = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT * FROM experiences
                    WHERE profile_id = ? AND archived_at IS NULL ORDER BY id
                    """,
                    (profile_id,),
                )
            ]
            projects = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT * FROM projects
                    WHERE profile_id = ? AND archived_at IS NULL ORDER BY id
                    """,
                    (profile_id,),
                )
            ]
            skills = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT * FROM skills
                    WHERE profile_id = ? AND archived_at IS NULL ORDER BY id
                    """,
                    (profile_id,),
                )
            ]
            skill_evidence = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT se.* FROM skill_evidence se
                    JOIN skills s ON s.id = se.skill_id
                    WHERE s.profile_id = ? AND se.archived_at IS NULL
                    ORDER BY se.id
                    """,
                    (profile_id,),
                )
            ]
            documents = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT * FROM source_documents
                    WHERE profile_id = ? AND document_type != 'job_description'
                      AND archived_at IS NULL ORDER BY id
                    """,
                    (profile_id,),
                )
            ]
        preferences = dict(preference_row) if preference_row is not None else None
        if preferences:
            for field in ("target_roles", "target_cities", "technical_direction_preference"):
                try:
                    preferences[field] = json.loads(preferences[field])
                except (TypeError, json.JSONDecodeError):
                    preferences[field] = []
        by_skill: dict[int, list[dict[str, Any]]] = {}
        for item in skill_evidence:
            by_skill.setdefault(int(item["skill_id"]), []).append(item)
        return {
            "profile": dict(profile_row),
            "preferences": preferences,
            "experiences": experiences,
            "projects": projects,
            "skills": skills,
            "skill_evidence": skill_evidence,
            "skill_evidence_by_skill": by_skill,
            "source_documents": documents,
        }

    def evidence_catalog(self, profile_id: int) -> list[dict[str, Any]]:
        data = self.evidence_data(profile_id)
        entries: list[dict[str, Any]] = []
        for item in data["experiences"]:
            entries.append(
                {
                    "key": f"experience:{item['id']}",
                    "evidence_type": "experience",
                    "evidence_id": int(item["id"]),
                    "label": f"工作经历｜{item['company_name']}｜{item['position']}",
                }
            )
        for item in data["projects"]:
            entries.append(
                {
                    "key": f"project:{item['id']}",
                    "evidence_type": "project",
                    "evidence_id": int(item["id"]),
                    "label": f"项目经历｜{item['project_name']}",
                }
            )
        for item in data["skills"]:
            entries.append(
                {
                    "key": f"skill:{item['id']}",
                    "evidence_type": "skill",
                    "evidence_id": int(item["id"]),
                    "label": f"技能｜{item['skill_name']}｜L{item['proficiency_level']}",
                }
            )
        skill_names = {int(item["id"]): item["skill_name"] for item in data["skills"]}
        for item in data["skill_evidence"]:
            entries.append(
                {
                    "key": f"skill_evidence:{item['id']}",
                    "evidence_type": "skill_evidence",
                    "evidence_id": int(item["id"]),
                    "label": (
                        f"技能证据｜{skill_names.get(int(item['skill_id']), '未知技能')}｜"
                        f"{item['evidence_description']}"
                    ),
                }
            )
        for item in data["source_documents"]:
            entries.append(
                {
                    "key": f"source_document:{item['id']}",
                    "evidence_type": "source_document",
                    "evidence_id": int(item["id"]),
                    "label": f"原始材料｜{item['original_filename']}",
                }
            )
        return entries
