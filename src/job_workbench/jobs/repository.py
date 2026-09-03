"""岗位库、岗位分类与当前激活JD的数据访问层。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from job_workbench.database import database_connection
from job_workbench.jobs.models import JobFilters
from job_workbench.jobs.validators import (
    JobValidationError,
    normalize_name,
)


class JobNotFoundError(JobValidationError):
    """岗位不存在。"""


class DuplicateCategoryError(JobValidationError):
    """岗位族或岗位方向重复。"""


class InvalidCategoryReferenceError(JobValidationError):
    """岗位分类关联无效。"""


class ActiveJobError(JobValidationError):
    """当前激活JD状态不允许目标操作。"""


class CategoryReferencedError(JobValidationError):
    """岗位分类仍被引用。"""


def _dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class JobRepository:
    """集中管理岗位库参数化SQL和事务边界。"""

    SORT_COLUMNS = {
        "created_at": "j.created_at",
        "updated_at": "j.updated_at",
        "interest_level": "j.interest_level",
        "job_code": "CAST(substr(j.job_code, 3) AS INTEGER)",
    }

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path.resolve()

    def list_role_families(
        self, *, include_inactive: bool = False
    ) -> list[dict[str, Any]]:
        condition = "" if include_inactive else "WHERE is_active = 1 AND archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM role_families
                {condition}
                ORDER BY display_order, name, id
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_role_family(self, family_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    "SELECT * FROM role_families WHERE id = ?", (family_id,)
                ).fetchone()
            )

    def create_role_family(
        self, name: str, *, description: str = "", display_order: int = 0
    ) -> int:
        normalized = normalize_name(name, field_name="岗位族名称")
        try:
            with database_connection(self.database_path) as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO role_families(name, description, display_order)
                    VALUES (?, ?, ?)
                    """,
                    (normalized, description.strip(), int(display_order)),
                )
                return int(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            raise DuplicateCategoryError("已存在同名岗位族。") from exc

    def list_role_directions(
        self, family_id: int, *, include_inactive: bool = False
    ) -> list[dict[str, Any]]:
        condition = "" if include_inactive else "AND is_active = 1 AND archived_at IS NULL"
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM role_directions
                WHERE role_family_id = ? {condition}
                ORDER BY display_order, name, id
                """,
                (family_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_role_direction(self, direction_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    "SELECT * FROM role_directions WHERE id = ?", (direction_id,)
                ).fetchone()
            )

    def create_role_direction(
        self,
        family_id: int,
        name: str,
        *,
        description: str = "",
        display_order: int = 0,
    ) -> int:
        normalized = normalize_name(name, field_name="岗位方向名称")
        family = self.get_role_family(family_id)
        if family is None or not family["is_active"] or family["archived_at"] is not None:
            raise InvalidCategoryReferenceError("岗位族不存在或已停用。")
        try:
            with database_connection(self.database_path) as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO role_directions(
                        role_family_id, name, description, display_order
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        family_id,
                        normalized,
                        description.strip(),
                        int(display_order),
                    ),
                )
                return int(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            raise DuplicateCategoryError("该岗位族下已存在同名岗位方向。") from exc

    def archive_role_family(self, family_id: int) -> None:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE role_families
                SET is_active = 0, archived_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND archived_at IS NULL
                """,
                (family_id,),
            )
            if cursor.rowcount != 1:
                raise InvalidCategoryReferenceError("岗位族不存在或已归档。")

    def archive_role_direction(self, direction_id: int) -> None:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE role_directions
                SET is_active = 0, archived_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND archived_at IS NULL
                """,
                (direction_id,),
            )
            if cursor.rowcount != 1:
                raise InvalidCategoryReferenceError("岗位方向不存在或已归档。")

    def delete_role_family(self, family_id: int) -> None:
        with database_connection(self.database_path) as connection:
            references = connection.execute(
                "SELECT COUNT(*) FROM job_descriptions WHERE role_family_id = ?",
                (family_id,),
            ).fetchone()[0]
            directions = connection.execute(
                "SELECT COUNT(*) FROM role_directions WHERE role_family_id = ?",
                (family_id,),
            ).fetchone()[0]
            if references or directions:
                raise CategoryReferencedError("岗位族仍被岗位或岗位方向引用，只能停用或归档。")
            cursor = connection.execute(
                "DELETE FROM role_families WHERE id = ?", (family_id,)
            )
            if cursor.rowcount != 1:
                raise InvalidCategoryReferenceError("岗位族不存在。")

    def delete_role_direction(self, direction_id: int) -> None:
        with database_connection(self.database_path) as connection:
            references = connection.execute(
                "SELECT COUNT(*) FROM job_descriptions WHERE role_direction_id = ?",
                (direction_id,),
            ).fetchone()[0]
            if references:
                raise CategoryReferencedError("岗位方向仍被岗位引用，只能停用或归档。")
            cursor = connection.execute(
                "DELETE FROM role_directions WHERE id = ?", (direction_id,)
            )
            if cursor.rowcount != 1:
                raise InvalidCategoryReferenceError("岗位方向不存在。")

    def create_job(self, values: dict[str, Any]) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._validate_job_references(connection, values)
            connection.execute(
                """
                UPDATE job_code_sequence
                SET last_value = last_value + 1, updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """
            )
            sequence = int(
                connection.execute(
                    "SELECT last_value FROM job_code_sequence WHERE id = 1"
                ).fetchone()[0]
            )
            job_code = f"JD{sequence:03d}"
            cursor = connection.execute(
                """
                INSERT INTO job_descriptions(
                    job_code, job_title, company_name, city, salary_text,
                    salary_min, salary_max, salary_period, role_family_id,
                    role_direction_id, source_platform, source_url, raw_content,
                    normalized_content_hash, source_document_id, interest_level,
                    management_status, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (job_code, *self._job_payload(values)),
            )
            job_id = int(cursor.lastrowid)
            self._insert_job_version(
                connection,
                job_id,
                values,
                change_reason="首次保存JD",
            )
        job = self.get_job(job_id)
        assert job is not None
        return job

    def update_job(
        self,
        job_id: int,
        values: dict[str, Any],
        *,
        version_change_reason: str = "",
    ) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._validate_job_references(connection, values)
            current = connection.execute(
                "SELECT archived_at FROM job_descriptions WHERE id = ?", (job_id,)
            ).fetchone()
            if current is None:
                raise JobNotFoundError("岗位不存在。")
            if current["archived_at"] is not None:
                raise JobValidationError("已归档岗位需要先取消归档后才能编辑。")
            cursor = connection.execute(
                """
                UPDATE job_descriptions SET
                    job_title = ?, company_name = ?, city = ?, salary_text = ?,
                    salary_min = ?, salary_max = ?, salary_period = ?,
                    role_family_id = ?, role_direction_id = ?,
                    source_platform = ?, source_url = ?, raw_content = ?,
                    normalized_content_hash = ?, source_document_id = ?,
                    interest_level = ?, management_status = ?, notes = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (*self._job_payload(values), job_id),
            )
            if cursor.rowcount != 1:
                raise JobNotFoundError("岗位不存在。")
            latest_version = connection.execute(
                """
                SELECT * FROM job_description_versions
                WHERE job_id = ?
                ORDER BY version_number DESC
                LIMIT 1
                """,
                (job_id,),
            ).fetchone()
            if latest_version is None or self._job_source_changed(latest_version, values):
                self._insert_job_version(
                    connection,
                    job_id,
                    values,
                    change_reason=version_change_reason or "JD来源内容发生变化",
                )
        job = self.get_job(job_id)
        assert job is not None
        return job

    @staticmethod
    def _job_payload(values: dict[str, Any]) -> tuple[Any, ...]:
        return tuple(
            values[field]
            for field in (
                "job_title",
                "company_name",
                "city",
                "salary_text",
                "salary_min",
                "salary_max",
                "salary_period",
                "role_family_id",
                "role_direction_id",
                "source_platform",
                "source_url",
                "raw_content",
                "normalized_content_hash",
                "source_document_id",
                "interest_level",
                "management_status",
                "notes",
            )
        )

    @staticmethod
    def _job_source_changed(
        latest_version: sqlite3.Row, values: dict[str, Any]
    ) -> bool:
        """只在JD来源快照发生变化时创建新版本。"""
        return any(
            latest_version[field] != values[field]
            for field in (
                "job_title",
                "company_name",
                "source_platform",
                "source_url",
                "raw_content",
                "normalized_content_hash",
                "source_document_id",
            )
        )

    @staticmethod
    def _insert_job_version(
        connection: sqlite3.Connection,
        job_id: int,
        values: dict[str, Any],
        *,
        change_reason: str,
    ) -> int:
        """在当前事务中保存不可变的JD来源快照。"""
        next_version = int(
            connection.execute(
                """
                SELECT COALESCE(MAX(version_number), 0) + 1
                FROM job_description_versions
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()[0]
        )
        cursor = connection.execute(
            """
            INSERT INTO job_description_versions(
                job_id, version_number, job_title, company_name,
                source_platform, source_url, raw_content,
                normalized_content_hash, source_document_id, change_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                next_version,
                values["job_title"],
                values["company_name"],
                values["source_platform"],
                values["source_url"],
                values["raw_content"],
                values["normalized_content_hash"],
                values["source_document_id"],
                change_reason.strip(),
            ),
        )
        return int(cursor.lastrowid)

    def list_job_versions(self, job_id: int) -> list[dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT v.*, sd.original_filename
                FROM job_description_versions v
                LEFT JOIN source_documents sd ON sd.id = v.source_document_id
                WHERE v.job_id = ?
                ORDER BY v.version_number DESC
                """,
                (job_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_job_version(self, version_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    """
                    SELECT v.*, sd.original_filename
                    FROM job_description_versions v
                    LEFT JOIN source_documents sd ON sd.id = v.source_document_id
                    WHERE v.id = ?
                    """,
                    (version_id,),
                ).fetchone()
            )

    def get_latest_job_version(self, job_id: int) -> dict[str, Any] | None:
        versions = self.list_job_versions(job_id)
        return versions[0] if versions else None

    @staticmethod
    def _validate_job_references(
        connection: sqlite3.Connection, values: dict[str, Any]
    ) -> None:
        family = connection.execute(
            """
            SELECT id FROM role_families
            WHERE id = ? AND is_active = 1 AND archived_at IS NULL
            """,
            (values["role_family_id"],),
        ).fetchone()
        if family is None:
            raise InvalidCategoryReferenceError("所选岗位族不存在或已停用。")
        direction_id = values.get("role_direction_id")
        if direction_id is not None:
            direction = connection.execute(
                """
                SELECT id FROM role_directions
                WHERE id = ? AND role_family_id = ?
                  AND is_active = 1 AND archived_at IS NULL
                """,
                (direction_id, values["role_family_id"]),
            ).fetchone()
            if direction is None:
                raise InvalidCategoryReferenceError("岗位方向不属于所选岗位族或已停用。")
        document_id = values.get("source_document_id")
        if document_id is not None:
            document = connection.execute(
                """
                SELECT id FROM source_documents
                WHERE id = ? AND document_type = 'job_description'
                  AND archived_at IS NULL
                """,
                (document_id,),
            ).fetchone()
            if document is None:
                raise JobValidationError("JD原始附件不存在、已归档或类型不正确。")

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            return _dict(
                connection.execute(
                    """
                    SELECT j.*, rf.name AS role_family_name,
                           rd.name AS role_direction_name,
                           sd.original_filename, sd.file_size AS source_file_size,
                           sd.sha256 AS source_file_sha256,
                           CASE WHEN a.job_id = j.id THEN 1 ELSE 0 END AS is_active_job,
                           a.activated_at
                    FROM job_descriptions j
                    JOIN role_families rf ON rf.id = j.role_family_id
                    LEFT JOIN role_directions rd ON rd.id = j.role_direction_id
                    LEFT JOIN source_documents sd ON sd.id = j.source_document_id
                    LEFT JOIN active_job_state a ON a.id = 1
                    WHERE j.id = ?
                    """,
                    (job_id,),
                ).fetchone()
            )

    def get_job_by_code(self, job_code: str) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT id FROM job_descriptions WHERE job_code = ?",
                (job_code.strip().upper(),),
            ).fetchone()
        return self.get_job(int(row["id"])) if row is not None else None

    def list_jobs(self, filters: JobFilters | None = None) -> list[dict[str, Any]]:
        current = filters or JobFilters()
        conditions: list[str] = []
        parameters: list[Any] = []
        if current.keyword.strip():
            keyword = f"%{current.keyword.strip()}%"
            conditions.append(
                "(j.job_code LIKE ? OR j.job_title LIKE ? OR j.company_name LIKE ? "
                "OR j.city LIKE ? OR j.raw_content LIKE ?)"
            )
            parameters.extend([keyword] * 5)
        if current.company_name.strip():
            conditions.append("j.company_name LIKE ?")
            parameters.append(f"%{current.company_name.strip()}%")
        if current.city.strip():
            conditions.append("j.city LIKE ?")
            parameters.append(f"%{current.city.strip()}%")
        if current.role_family_id is not None:
            conditions.append("j.role_family_id = ?")
            parameters.append(current.role_family_id)
        if current.management_status is not None:
            conditions.append("j.management_status = ?")
            parameters.append(current.management_status)
        if current.archive_filter == "active":
            conditions.append("j.archived_at IS NULL")
        elif current.archive_filter == "archived":
            conditions.append("j.archived_at IS NOT NULL")
        elif current.archive_filter != "all":
            raise JobValidationError("归档筛选条件无效。")
        if current.current_filter == "current":
            conditions.append("a.job_id = j.id")
        elif current.current_filter == "not_current":
            conditions.append("(a.job_id IS NULL OR a.job_id != j.id)")
        elif current.current_filter != "all":
            raise JobValidationError("当前JD筛选条件无效。")
        sort_column = self.SORT_COLUMNS.get(current.sort_by)
        if sort_column is None:
            raise JobValidationError("岗位排序字段无效。")
        direction = "DESC" if current.descending else "ASC"
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT j.id, j.job_code, j.job_title, j.company_name, j.city,
                       j.interest_level, j.management_status, j.created_at,
                       j.updated_at, j.archived_at,
                       rf.name AS role_family_name,
                       rd.name AS role_direction_name,
                       CASE WHEN a.job_id = j.id THEN 1 ELSE 0 END AS is_active_job
                FROM job_descriptions j
                JOIN role_families rf ON rf.id = j.role_family_id
                LEFT JOIN role_directions rd ON rd.id = j.role_direction_id
                LEFT JOIN active_job_state a ON a.id = 1
                {where}
                ORDER BY {sort_column} {direction}, j.id {direction}
                """,
                parameters,
            ).fetchall()
        return [dict(row) for row in rows]

    def duplicate_candidates(
        self,
        normalized_content_hash: str | None,
        *,
        exclude_job_id: int | None = None,
    ) -> list[dict[str, Any]]:
        if normalized_content_hash is None:
            return []
        condition = "" if exclude_job_id is None else "AND id != ?"
        parameters: tuple[Any, ...] = (
            (normalized_content_hash,)
            if exclude_job_id is None
            else (normalized_content_hash, exclude_job_id)
        )
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT id, job_code, job_title, company_name
                FROM job_descriptions
                WHERE normalized_content_hash = ? {condition}
                ORDER BY id
                """,
                parameters,
            ).fetchall()
        return [dict(row) for row in rows]

    def get_active_job(self) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT job_id FROM active_job_state WHERE id = 1"
            ).fetchone()
        if row is None or row["job_id"] is None:
            return None
        return self.get_job(int(row["job_id"]))

    def activate_job(
        self, job_id: int
    ) -> tuple[bool, dict[str, Any] | None, dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            target = connection.execute(
                "SELECT id FROM job_descriptions WHERE id = ? AND archived_at IS NULL",
                (job_id,),
            ).fetchone()
            if target is None:
                raise ActiveJobError("岗位不存在或已归档，不能设为当前JD。")
            state = connection.execute(
                "SELECT job_id FROM active_job_state WHERE id = 1"
            ).fetchone()
            previous_id = int(state["job_id"]) if state and state["job_id"] is not None else None
            if previous_id == job_id:
                changed = False
            else:
                connection.execute(
                    """
                    UPDATE active_job_state
                    SET job_id = ?, activated_at = CURRENT_TIMESTAMP,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = 1
                    """,
                    (job_id,),
                )
                changed = True
        previous = self.get_job(previous_id) if previous_id is not None else None
        active = self.get_job(job_id)
        assert active is not None
        return changed, previous, active

    def cancel_active_job(self) -> bool:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE active_job_state
                SET job_id = NULL, activated_at = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = 1 AND job_id IS NOT NULL
                """
            )
            return cursor.rowcount == 1

    def archive_job(self, job_id: int) -> bool:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT archived_at FROM job_descriptions WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise JobNotFoundError("岗位不存在。")
            if row["archived_at"] is not None:
                return False
            state = connection.execute(
                "SELECT job_id FROM active_job_state WHERE id = 1"
            ).fetchone()
            was_active = state is not None and state["job_id"] == job_id
            if was_active:
                connection.execute(
                    """
                    UPDATE active_job_state
                    SET job_id = NULL, activated_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = 1
                    """
                )
            connection.execute(
                """
                UPDATE job_descriptions
                SET management_status = 'archived',
                    archived_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (job_id,),
            )
            return was_active

    def unarchive_job(self, job_id: int) -> None:
        with database_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE job_descriptions
                SET management_status = 'new', archived_at = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND archived_at IS NOT NULL
                """,
                (job_id,),
            )
            if cursor.rowcount != 1:
                raise JobValidationError("岗位不存在或尚未归档。")

    def delete_job(self, job_id: int) -> int | None:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT j.source_document_id, a.job_id AS active_job_id
                FROM job_descriptions j
                LEFT JOIN active_job_state a ON a.id = 1
                WHERE j.id = ?
                """,
                (job_id,),
            ).fetchone()
            if row is None:
                raise JobNotFoundError("岗位不存在。")
            if row["active_job_id"] == job_id:
                raise ActiveJobError("当前激活JD必须先取消激活，才能永久删除。")
            connection.execute("DELETE FROM job_descriptions WHERE id = ?", (job_id,))
            return (
                int(row["source_document_id"])
                if row["source_document_id"] is not None
                else None
            )

    def count_jobs(self) -> int:
        with database_connection(self.database_path) as connection:
            return int(
                connection.execute("SELECT COUNT(*) FROM job_descriptions").fetchone()[0]
            )

    def sequence_value(self) -> int:
        with database_connection(self.database_path) as connection:
            return int(
                connection.execute(
                    "SELECT last_value FROM job_code_sequence WHERE id = 1"
                ).fetchone()[0]
            )

    def count_match_versions(self, job_id: int) -> int:
        """返回岗位的下游匹配版本数量，供永久删除保护使用。"""
        with database_connection(self.database_path) as connection:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_match_versions'"
            ).fetchone()
            if exists is None:
                return 0
            return int(
                connection.execute(
                    "SELECT COUNT(*) FROM job_match_versions WHERE job_id = ?",
                    (job_id,),
                ).fetchone()[0]
            )
