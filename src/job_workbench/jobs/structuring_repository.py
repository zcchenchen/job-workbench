"""JD来源版本、结构化版本和要求条目的数据访问层。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from job_workbench.database import database_connection
from job_workbench.jobs.repository import JobNotFoundError
from job_workbench.jobs.validators import JobValidationError


class StructureNotFoundError(JobValidationError):
    """JD结构化版本不存在。"""


class StructureLockedError(JobValidationError):
    """已确认或已归档的结构化版本不可原地修改。"""


class DraftAlreadyExistsError(JobValidationError):
    """当前岗位已经存在待编辑草稿。"""


class JobStructureRepository:
    """通过事务维护单一当前结构版本和不可变确认版本。"""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path.resolve()

    def create_draft(
        self,
        job_id: int,
        *,
        change_reason: str = "",
        copy_current: bool = True,
    ) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = connection.execute(
                "SELECT id, archived_at FROM job_descriptions WHERE id = ?",
                (job_id,),
            ).fetchone()
            if job is None:
                raise JobNotFoundError("岗位不存在。")
            if job["archived_at"] is not None:
                raise JobValidationError("已归档岗位不能新建JD结构化草稿。")
            latest_job_version = connection.execute(
                """
                SELECT id FROM job_description_versions
                WHERE job_id = ?
                ORDER BY version_number DESC
                LIMIT 1
                """,
                (job_id,),
            ).fetchone()
            if latest_job_version is None:
                raise JobValidationError("岗位缺少JD来源版本，无法创建结构化草稿。")
            current = connection.execute(
                """
                SELECT * FROM job_structure_versions
                WHERE job_id = ? AND is_current = 1 AND archived_at IS NULL
                """,
                (job_id,),
            ).fetchone()
            if current is not None and current["confirmation_status"] == "draft":
                if int(current["job_version_id"]) == int(latest_job_version["id"]):
                    raise DraftAlreadyExistsError(
                        "当前岗位已有结构化草稿，请继续编辑该草稿。"
                    )
                # JD来源已更新时保留旧草稿为历史记录，避免用户被锁在过期版本。
                connection.execute(
                    """
                    UPDATE job_structure_versions
                    SET confirmation_status = 'rejected', is_current = 0,
                        archived_at = CURRENT_TIMESTAMP,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (int(current["id"]),),
                )
            next_version = int(
                connection.execute(
                    """
                    SELECT COALESCE(MAX(version_number), 0) + 1
                    FROM job_structure_versions WHERE job_id = ?
                    """,
                    (job_id,),
                ).fetchone()[0]
            )
            connection.execute(
                """
                UPDATE job_structure_versions
                SET is_current = 0, updated_at = CURRENT_TIMESTAMP
                WHERE job_id = ? AND is_current = 1 AND archived_at IS NULL
                """,
                (job_id,),
            )
            cursor = connection.execute(
                """
                INSERT INTO job_structure_versions(
                    job_id, job_version_id, version_number, change_reason,
                    content_origin, confirmation_status, is_current
                ) VALUES (?, ?, ?, ?, 'user', 'draft', 1)
                """,
                (
                    job_id,
                    int(latest_job_version["id"]),
                    next_version,
                    change_reason.strip(),
                ),
            )
            structure_id = int(cursor.lastrowid)
            if copy_current and current is not None:
                connection.execute(
                    """
                    INSERT INTO job_requirements(
                        structure_version_id, requirement_type, original_text,
                        structured_description, importance, is_mandatory,
                        source_location, confirmation_status, display_order, notes
                    )
                    SELECT ?, requirement_type, original_text,
                           structured_description, importance, is_mandatory,
                           source_location, confirmation_status, display_order, notes
                    FROM job_requirements
                    WHERE structure_version_id = ? AND archived_at IS NULL
                    ORDER BY display_order, id
                    """,
                    (structure_id, int(current["id"])),
                )
        structure = self.get_structure(structure_id)
        assert structure is not None
        return structure

    def get_structure(self, structure_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT s.*, j.job_code, j.job_title, j.company_name,
                       v.version_number AS job_version_number,
                       v.created_at AS job_version_created_at,
                       CASE WHEN v.id = (
                           SELECT id FROM job_description_versions
                           WHERE job_id = s.job_id
                           ORDER BY version_number DESC LIMIT 1
                       ) THEN 0 ELSE 1 END AS is_outdated
                FROM job_structure_versions s
                JOIN job_descriptions j ON j.id = s.job_id
                JOIN job_description_versions v ON v.id = s.job_version_id
                WHERE s.id = ?
                """,
                (structure_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def get_current_structure(self, job_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT id FROM job_structure_versions
                WHERE job_id = ? AND is_current = 1 AND archived_at IS NULL
                """,
                (job_id,),
            ).fetchone()
        return self.get_structure(int(row["id"])) if row is not None else None

    def list_structures(self, job_id: int) -> list[dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id FROM job_structure_versions
                WHERE job_id = ?
                ORDER BY version_number DESC
                """,
                (job_id,),
            ).fetchall()
        return [
            structure
            for row in rows
            if (structure := self.get_structure(int(row["id"]))) is not None
        ]

    def list_requirements(self, structure_id: int) -> list[dict[str, Any]]:
        with database_connection(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM job_requirements
                WHERE structure_version_id = ? AND archived_at IS NULL
                ORDER BY display_order, id
                """,
                (structure_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_requirement(self, requirement_id: int) -> dict[str, Any] | None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM job_requirements WHERE id = ?",
                (requirement_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _require_editable_structure(
        connection: sqlite3.Connection, structure_id: int
    ) -> sqlite3.Row:
        structure = connection.execute(
            """
            SELECT * FROM job_structure_versions
            WHERE id = ? AND archived_at IS NULL
            """,
            (structure_id,),
        ).fetchone()
        if structure is None:
            raise StructureNotFoundError("JD结构化版本不存在。")
        if structure["confirmation_status"] != "draft":
            raise StructureLockedError("已确认的JD结构化版本不可原地修改，请新建版本。")
        return structure

    def add_requirement(
        self, structure_id: int, values: dict[str, Any]
    ) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            self._require_editable_structure(connection, structure_id)
            cursor = connection.execute(
                """
                INSERT INTO job_requirements(
                    structure_version_id, requirement_type, original_text,
                    structured_description, importance, is_mandatory,
                    source_location, confirmation_status, display_order, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    structure_id,
                    values["requirement_type"],
                    values["original_text"],
                    values["structured_description"],
                    values["importance"],
                    values["is_mandatory"],
                    values["source_location"],
                    values["confirmation_status"],
                    values["display_order"],
                    values["notes"],
                ),
            )
            requirement_id = int(cursor.lastrowid)
            connection.execute(
                """
                UPDATE job_structure_versions
                SET updated_at = CURRENT_TIMESTAMP WHERE id = ?
                """,
                (structure_id,),
            )
        requirement = self.get_requirement(requirement_id)
        assert requirement is not None
        return requirement

    def update_requirement(
        self, requirement_id: int, values: dict[str, Any]
    ) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT structure_version_id FROM job_requirements WHERE id = ?",
                (requirement_id,),
            ).fetchone()
            if row is None:
                raise StructureNotFoundError("JD要求不存在。")
            structure_id = int(row["structure_version_id"])
            self._require_editable_structure(connection, structure_id)
            connection.execute(
                """
                UPDATE job_requirements SET
                    requirement_type = ?, original_text = ?,
                    structured_description = ?, importance = ?,
                    is_mandatory = ?, source_location = ?,
                    confirmation_status = ?, display_order = ?, notes = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    values["requirement_type"],
                    values["original_text"],
                    values["structured_description"],
                    values["importance"],
                    values["is_mandatory"],
                    values["source_location"],
                    values["confirmation_status"],
                    values["display_order"],
                    values["notes"],
                    requirement_id,
                ),
            )
            connection.execute(
                "UPDATE job_structure_versions SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (structure_id,),
            )
        requirement = self.get_requirement(requirement_id)
        assert requirement is not None
        return requirement

    def delete_requirement(self, requirement_id: int) -> None:
        with database_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT structure_version_id FROM job_requirements WHERE id = ?",
                (requirement_id,),
            ).fetchone()
            if row is None:
                raise StructureNotFoundError("JD要求不存在。")
            structure_id = int(row["structure_version_id"])
            self._require_editable_structure(connection, structure_id)
            connection.execute("DELETE FROM job_requirements WHERE id = ?", (requirement_id,))
            connection.execute(
                "UPDATE job_structure_versions SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (structure_id,),
            )

    def confirm_structure(self, structure_id: int) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_editable_structure(connection, structure_id)
            counts = connection.execute(
                """
                SELECT
                    SUM(CASE WHEN archived_at IS NULL AND confirmation_status != 'rejected'
                             THEN 1 ELSE 0 END) AS usable_count,
                    SUM(CASE WHEN archived_at IS NULL AND confirmation_status = 'pending'
                             THEN 1 ELSE 0 END) AS pending_count
                FROM job_requirements
                WHERE structure_version_id = ?
                """,
                (structure_id,),
            ).fetchone()
            if int(counts["usable_count"] or 0) == 0:
                raise JobValidationError("至少需要一条已确认或可采用的JD要求。")
            if int(counts["pending_count"] or 0) > 0:
                raise JobValidationError("仍有待确认的JD要求，请确认或标记为不采用。")
            connection.execute(
                """
                UPDATE job_structure_versions
                SET confirmation_status = 'confirmed',
                    confirmed_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (structure_id,),
            )
        structure = self.get_structure(structure_id)
        assert structure is not None
        return structure
