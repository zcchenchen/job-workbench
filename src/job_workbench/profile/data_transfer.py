"""职业画像 JSON 导入导出与事务化合并。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable

from job_workbench import __version__
from job_workbench.database import database_connection
from job_workbench.profile.validation import (
    EVIDENCE_TYPES,
    ValidationError,
    deserialize_string_list,
    normalize_string_list,
    serialize_string_list,
)


PROFILE_FORMAT_VERSION = "1.0"

DATASET_NAMES = (
    "career_preferences",
    "experiences",
    "projects",
    "skills",
    "skill_evidence",
    "source_documents",
    "content_evidence_links",
)
LIST_FIELDS = {
    "career_preferences": {
        "target_roles",
        "target_cities",
        "technical_direction_preference",
    },
    "experiences": {"business_domains"},
    "projects": {"technologies", "business_domains"},
}
BOOLEAN_FIELDS = {
    "career_preferences": {
        "accept_outsourcing",
        "accept_onsite",
        "accept_business_travel",
    },
    "experiences": {"is_current"},
    "skills": {
        "has_real_project_usage",
        "resume_allowed",
        "improvement_needed",
    },
    "skill_evidence": {"user_confirmed"},
}
PROFILE_COLUMNS = (
    "full_name",
    "phone",
    "email",
    "current_city",
    "years_of_experience",
    "highest_education",
    "major",
    "english_level",
    "job_search_status",
    "summary",
    "created_at",
    "updated_at",
)
PREFERENCE_COLUMNS = (
    "target_roles",
    "target_cities",
    "expected_salary_min",
    "expected_salary_max",
    "work_schedule_preference",
    "office_mode_preference",
    "company_type_preference",
    "accept_outsourcing",
    "accept_onsite",
    "accept_business_travel",
    "technical_direction_preference",
    "notes",
    "created_at",
    "updated_at",
)
EXPERIENCE_COLUMNS = (
    "company_name",
    "position",
    "start_date",
    "end_date",
    "is_current",
    "responsibilities",
    "achievements",
    "business_domains",
    "fact_status",
    "created_at",
    "updated_at",
    "archived_at",
)
PROJECT_COLUMNS = (
    "experience_id",
    "project_name",
    "role_name",
    "start_date",
    "end_date",
    "project_background",
    "responsibilities",
    "technologies",
    "business_domains",
    "achievements",
    "fact_status",
    "created_at",
    "updated_at",
    "archived_at",
)
SKILL_COLUMNS = (
    "skill_name",
    "skill_category",
    "proficiency_level",
    "last_used_at",
    "has_real_project_usage",
    "evidence_status",
    "confidence_level",
    "resume_allowed",
    "improvement_needed",
    "notes",
    "created_at",
    "updated_at",
    "archived_at",
)
DOCUMENT_COLUMNS = (
    "document_type",
    "original_filename",
    "stored_relative_path",
    "file_extension",
    "file_size",
    "sha256",
    "description",
    "uploaded_at",
    "archived_at",
)
EVIDENCE_COLUMNS = (
    "skill_id",
    "evidence_type",
    "experience_id",
    "project_id",
    "source_document_id",
    "evidence_description",
    "usage_context",
    "evidence_strength",
    "user_confirmed",
    "created_at",
    "updated_at",
    "archived_at",
)
LINK_COLUMNS = (
    "source_document_id",
    "target_type",
    "target_id",
    "relation_type",
    "created_at",
)


class ProfileDataError(ValidationError):
    """职业画像数据文件无效或导入失败。"""


class IncompatibleProfileVersionError(ProfileDataError):
    """职业画像数据版本不受支持。"""


@dataclass(frozen=True)
class ImportPreview:
    """导入前的安全预览，不包含完整职业画像正文。"""

    metadata: dict[str, Any]
    record_counts: dict[str, int]
    warnings: tuple[str, ...]
    conflicts: tuple[str, ...]
    payload: dict[str, Any]


@dataclass(frozen=True)
class ImportResult:
    """一次 JSON 导入的汇总结果。"""

    mode: str
    added: int
    updated: int
    skipped: int
    conflicts: int


def utc_now_text() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def timestamp_for_filename() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def json_export_filename() -> str:
    return f"career_profile_{timestamp_for_filename()}.json"


def _normalized_timestamp(value: Any) -> Any:
    if (
        isinstance(value, str)
        and len(value) == 19
        and value[4] == "-"
        and value[10] == " "
    ):
        return value.replace(" ", "T") + "Z"
    return value


def _normalize_export_row(table: str, row: sqlite3.Row) -> dict[str, Any]:
    result = {key: _normalized_timestamp(row[key]) for key in row.keys()}
    for field in LIST_FIELDS.get(table, set()):
        result[field] = deserialize_string_list(result.get(field))
    for field in BOOLEAN_FIELDS.get(table, set()):
        result[field] = bool(result.get(field))
    return result


def _safe_relative_path(value: str, *, required_root: str | None = None) -> str:
    normalized = value.strip()
    if (
        not normalized
        or "\x00" in normalized
        or "\\" in normalized
        or ":" in normalized
    ):
        raise ProfileDataError("数据文件中包含不安全的本地路径。")
    posix = PurePosixPath(normalized)
    windows = PureWindowsPath(normalized)
    if (
        posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or ".." in posix.parts
        or any(_is_windows_reserved_part(part) for part in posix.parts)
    ):
        raise ProfileDataError("数据文件中包含绝对路径或路径穿越。")
    result = posix.as_posix()
    if required_root is not None and (
        len(posix.parts) < 2 or posix.parts[0] != required_root
    ):
        raise ProfileDataError(f"数据文件路径必须位于 {required_root}/ 下。")
    return result


def _casefold(value: Any) -> str:
    return str(value or "").strip().casefold()


def _is_windows_reserved_part(value: str) -> bool:
    normalized = value.rstrip(" .")
    stem = normalized.split(".", maxsplit=1)[0].upper()
    return (
        normalized != value
        or stem in {"CON", "PRN", "AUX", "NUL"}
        or stem in {f"COM{number}" for number in range(1, 10)}
        or stem in {f"LPT{number}" for number in range(1, 10)}
    )


class ProfileDataService:
    """提供职业画像 JSON 的导出、预览、冲突分析和事务导入。"""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path.resolve()

    def export_payload(
        self, profile_id: int | None = None, *, allow_empty: bool = False
    ) -> dict[str, Any]:
        with database_connection(self.database_path) as connection:
            if profile_id is None:
                profile_row = connection.execute(
                    "SELECT * FROM candidate_profiles ORDER BY id LIMIT 1"
                ).fetchone()
            else:
                profile_row = connection.execute(
                    "SELECT * FROM candidate_profiles WHERE id = ?", (profile_id,)
                ).fetchone()
            if profile_row is None and not allow_empty:
                raise ProfileDataError("当前没有可导出的职业画像。")

            profile: dict[str, Any] | None = None
            data: dict[str, Any] = {name: [] for name in DATASET_NAMES}
            if profile_row is not None:
                profile = _normalize_export_row("candidate_profiles", profile_row)
                active_profile_id = int(profile_row["id"])
                preference = connection.execute(
                    "SELECT * FROM career_preferences WHERE profile_id = ?",
                    (active_profile_id,),
                ).fetchone()
                data["career_preferences"] = (
                    _normalize_export_row("career_preferences", preference)
                    if preference is not None
                    else None
                )
                for table in ("experiences", "projects", "skills", "source_documents"):
                    document_filter = (
                        " AND document_type != 'job_description'"
                        if table == "source_documents"
                        else ""
                    )
                    rows = connection.execute(
                        f"""
                        SELECT * FROM {table}
                        WHERE profile_id = ? {document_filter}
                        ORDER BY id
                        """,
                        (active_profile_id,),
                    ).fetchall()
                    data[table] = [
                        _normalize_export_row(table, row) for row in rows
                    ]
                skill_ids = [int(row["id"]) for row in data["skills"]]
                if skill_ids:
                    placeholders = ",".join("?" for _ in skill_ids)
                    rows = connection.execute(
                        f"""
                        SELECT * FROM skill_evidence
                        WHERE skill_id IN ({placeholders}) ORDER BY id
                        """,
                        skill_ids,
                    ).fetchall()
                    data["skill_evidence"] = [
                        _normalize_export_row("skill_evidence", row) for row in rows
                    ]
                document_ids = [int(row["id"]) for row in data["source_documents"]]
                document_id_set = set(document_ids)
                data["skill_evidence"] = [
                    row
                    for row in data["skill_evidence"]
                    if row.get("source_document_id") is None
                    or int(row["source_document_id"]) in document_id_set
                ]
                if document_ids:
                    placeholders = ",".join("?" for _ in document_ids)
                    rows = connection.execute(
                        f"""
                        SELECT * FROM content_evidence_links
                        WHERE source_document_id IN ({placeholders}) ORDER BY id
                        """,
                        document_ids,
                    ).fetchall()
                    data["content_evidence_links"] = [
                        _normalize_export_row("content_evidence_links", row)
                        for row in rows
                    ]
                    evidence_id_set = {
                        int(row["id"]) for row in data["skill_evidence"]
                    }
                    data["content_evidence_links"] = [
                        row
                        for row in data["content_evidence_links"]
                        if row.get("target_type") != "skill_evidence"
                        or int(row["target_id"]) in evidence_id_set
                    ]
                for document in data["source_documents"]:
                    document["stored_relative_path"] = _safe_relative_path(
                        str(document["stored_relative_path"]),
                        required_root="source_files",
                    )
            else:
                data["career_preferences"] = None

        record_counts = {
            "candidate_profiles": 1 if profile is not None else 0,
            "career_preferences": 1
            if data["career_preferences"] is not None
            else 0,
            **{
                name: len(data[name])
                for name in DATASET_NAMES
                if name != "career_preferences"
            },
        }
        return {
            "metadata": {
                "format_version": PROFILE_FORMAT_VERSION,
                "exported_at": utc_now_text(),
                "application_version": __version__,
                "profile_id": profile["id"] if profile is not None else None,
                "record_counts": record_counts,
            },
            "data": {"candidate_profile": profile, **data},
        }

    def export_json_bytes(
        self, profile_id: int | None = None, *, allow_empty: bool = False
    ) -> bytes:
        try:
            payload = self.export_payload(profile_id, allow_empty=allow_empty)
        except sqlite3.Error as exc:
            raise ProfileDataError("职业画像导出失败，无法读取SQLite数据库。") from exc
        return (
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")

    def preview_json(self, content: bytes) -> ImportPreview:
        if not content:
            raise ProfileDataError("导入文件为空。")
        try:
            payload = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProfileDataError("无法读取JSON文件，请确认文件使用UTF-8编码且格式正确。") from exc
        self._validate_payload(payload)
        metadata = dict(payload["metadata"])
        counts = self._actual_counts(payload)
        warnings: list[str] = []
        declared = metadata.get("record_counts")
        if declared != counts:
            warnings.append("文件声明的记录数量与实际内容不一致，已按实际内容预览。")
        for document in payload["data"]["source_documents"]:
            _safe_relative_path(
                str(document["stored_relative_path"]), required_root="source_files"
            )
            local_path = (
                self.database_path.parent.parent
                / str(document["stored_relative_path"])
            ).resolve()
            if not local_path.is_file():
                warnings.append("部分原始材料只有索引，当前数据目录中没有对应文件。")
                break
        try:
            conflicts = self._analyze_conflicts(payload)
        except sqlite3.Error as exc:
            raise ProfileDataError("冲突分析失败，无法读取SQLite数据库。") from exc
        return ImportPreview(
            metadata=metadata,
            record_counts=counts,
            warnings=tuple(warnings),
            conflicts=tuple(conflicts),
            payload=payload,
        )

    def import_json(self, content: bytes, *, mode: str = "merge") -> ImportResult:
        if mode not in {"merge", "replace"}:
            raise ProfileDataError("导入模式必须是merge或replace。")
        preview = self.preview_json(content)
        try:
            with database_connection(self.database_path) as connection:
                if mode == "replace":
                    result = self._replace(connection, preview.payload)
                else:
                    result = self._merge(connection, preview.payload)
        except ProfileDataError:
            raise
        except sqlite3.Error as exc:
            raise ProfileDataError("导入失败，数据库事务已完整回滚。") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise ProfileDataError("导入失败，数据引用无效且事务已完整回滚。") from exc
        return result

    def _validate_payload(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            raise ProfileDataError("JSON根节点必须是对象。")
        metadata = payload.get("metadata")
        data = payload.get("data")
        if not isinstance(metadata, dict) or not isinstance(data, dict):
            raise ProfileDataError("JSON缺少metadata或data对象。")
        version = metadata.get("format_version")
        if version != PROFILE_FORMAT_VERSION:
            raise IncompatibleProfileVersionError(
                f"不支持的数据版本：{version!r}，当前支持 {PROFILE_FORMAT_VERSION}。"
            )
        if not isinstance(data.get("candidate_profile"), (dict, type(None))):
            raise ProfileDataError("candidate_profile必须是对象或null。")
        preference = data.get("career_preferences")
        if not isinstance(preference, (dict, type(None))):
            raise ProfileDataError("career_preferences必须是对象或null。")
        for name in DATASET_NAMES:
            if name == "career_preferences":
                continue
            if not isinstance(data.get(name), list) or not all(
                isinstance(item, dict) for item in data[name]
            ):
                raise ProfileDataError(f"{name}必须是对象数组。")
        if data["candidate_profile"] is None and any(
            data[name]
            for name in DATASET_NAMES
            if name != "career_preferences"
        ):
            raise ProfileDataError("没有职业画像时不能包含关联业务数据。")
        self._validate_ids_and_references(data)

    def _validate_ids_and_references(self, data: dict[str, Any]) -> None:
        id_sets: dict[str, set[int]] = {}
        for name in ("experiences", "projects", "skills", "source_documents"):
            values: set[int] = set()
            for item in data[name]:
                try:
                    item_id = int(item["id"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise ProfileDataError(f"{name}中存在无效记录编号。") from exc
                if item_id in values:
                    raise ProfileDataError(f"{name}中存在重复记录编号。")
                values.add(item_id)
            id_sets[name] = values
        for project in data["projects"]:
            raw_experience_id = project.get("experience_id")
            if raw_experience_id is not None:
                try:
                    experience_id = int(raw_experience_id)
                except (TypeError, ValueError) as exc:
                    raise ProfileDataError("项目引用了无效的工作经历编号。") from exc
                if experience_id not in id_sets["experiences"]:
                    raise ProfileDataError("项目引用了不存在的工作经历。")
        evidence_ids: set[int] = set()
        for evidence in data["skill_evidence"]:
            try:
                evidence_id = int(evidence["id"])
                skill_id = int(evidence["skill_id"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ProfileDataError("技能关联中存在无效记录编号。") from exc
            if evidence_id in evidence_ids or skill_id not in id_sets["skills"]:
                raise ProfileDataError("技能关联引用无效或编号重复。")
            evidence_ids.add(evidence_id)
            evidence_type = evidence.get("evidence_type")
            if evidence_type not in EVIDENCE_TYPES:
                raise ProfileDataError("技能关联类型无效。")
            for field, target in (
                ("experience_id", "experiences"),
                ("project_id", "projects"),
                ("source_document_id", "source_documents"),
            ):
                raw = evidence.get(field)
                if raw is not None:
                    try:
                        reference_id = int(raw)
                    except (TypeError, ValueError) as exc:
                        raise ProfileDataError("技能关联包含无效记录编号。") from exc
                    if reference_id not in id_sets[target]:
                        raise ProfileDataError("技能关联引用了不存在的记录。")
            required_field = {
                "work_experience": "experience_id",
                "project_experience": "project_id",
                "source_document": "source_document_id",
            }.get(evidence_type)
            if required_field is not None and evidence.get(required_field) is None:
                raise ProfileDataError("技能关联缺少对应的经历或材料记录。")
        link_ids: set[int] = set()
        for link in data["content_evidence_links"]:
            try:
                link_id = int(link["id"])
                source_id = int(link["source_document_id"])
                target_id = int(link["target_id"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ProfileDataError("内容关联中存在无效记录编号。") from exc
            if link_id in link_ids or source_id not in id_sets["source_documents"]:
                raise ProfileDataError("内容关联引用无效或编号重复。")
            link_ids.add(link_id)
            target_type = link.get("target_type")
            if target_type not in {
                "experience",
                "project",
                "skill_evidence",
                "fact_confirmation",
            }:
                raise ProfileDataError("内容关联类型无效。")
            expected = {
                "experience": id_sets["experiences"],
                "project": id_sets["projects"],
                "skill_evidence": evidence_ids,
            }.get(target_type)
            if expected is not None and target_id not in expected:
                raise ProfileDataError("内容关联引用了不存在的目标记录。")
        for document in data["source_documents"]:
            _safe_relative_path(
                str(document.get("stored_relative_path", "")),
                required_root="source_files",
            )

    @staticmethod
    def _actual_counts(payload: dict[str, Any]) -> dict[str, int]:
        data = payload["data"]
        return {
            "candidate_profiles": 1 if data["candidate_profile"] is not None else 0,
            "career_preferences": 1
            if data["career_preferences"] is not None
            else 0,
            **{
                name: len(data[name])
                for name in DATASET_NAMES
                if name != "career_preferences"
            },
        }

    def _analyze_conflicts(self, payload: dict[str, Any]) -> list[str]:
        data = payload["data"]
        conflicts: list[str] = []
        with database_connection(self.database_path) as connection:
            existing_experiences = {
                (
                    _casefold(row["company_name"]),
                    _casefold(row["position"]),
                    row["start_date"],
                )
                for row in connection.execute(
                    "SELECT company_name, position, start_date FROM experiences"
                )
            }
            existing_projects = {
                (_casefold(row["project_name"]), row["start_date"])
                for row in connection.execute(
                    "SELECT project_name, start_date FROM projects"
                )
            }
            existing_skills = {
                _casefold(row["skill_name"])
                for row in connection.execute("SELECT skill_name FROM skills")
            }
            existing_hashes = {
                _casefold(row["sha256"])
                for row in connection.execute("SELECT sha256 FROM source_documents")
            }
        duplicate_counts = {
            "工作经历": sum(
                (
                    _casefold(item.get("company_name")),
                    _casefold(item.get("position")),
                    item.get("start_date"),
                )
                in existing_experiences
                for item in data["experiences"]
            ),
            "项目经历": sum(
                (_casefold(item.get("project_name")), item.get("start_date"))
                in existing_projects
                for item in data["projects"]
            ),
            "技能": sum(
                _casefold(item.get("skill_name")) in existing_skills
                for item in data["skills"]
            ),
            "原始材料索引": sum(
                _casefold(item.get("sha256")) in existing_hashes
                for item in data["source_documents"]
            ),
        }
        for label, count in duplicate_counts.items():
            if count:
                conflicts.append(f"{label}发现 {count} 条可能重复记录。")
        return conflicts

    def _replace(
        self, connection: sqlite3.Connection, payload: dict[str, Any]
    ) -> ImportResult:
        data = payload["data"]
        old_profile = connection.execute(
            "SELECT id FROM candidate_profiles ORDER BY id LIMIT 1"
        ).fetchone()
        old_profile_id = int(old_profile["id"]) if old_profile is not None else None
        job_count = int(
            connection.execute("SELECT COUNT(*) FROM job_descriptions").fetchone()[0]
        )
        job_document_count = int(
            connection.execute(
                """
                SELECT COUNT(*) FROM source_documents
                WHERE document_type = 'job_description'
                """
            ).fetchone()[0]
        )
        match_version_count = int(
            connection.execute("SELECT COUNT(*) FROM job_match_versions").fetchone()[0]
        )
        if match_version_count:
            raise ProfileDataError(
                "已存在岗位匹配版本，不能使用replace替换职业画像；"
                "请使用merge，完整迁移请使用ZIP备份。"
            )
        if data["candidate_profile"] is None and (job_count or job_document_count):
            raise ProfileDataError(
                "岗位库存在时不能用空职业画像删除基础身份数据；岗位库完整迁移请使用ZIP备份。"
            )
        connection.execute(
            """
            DELETE FROM content_evidence_links
            WHERE source_document_id IN (
                SELECT id FROM source_documents
                WHERE document_type != 'job_description'
            )
               OR target_type IN (
                   'experience', 'project', 'skill_evidence', 'fact_confirmation'
               )
            """
        )
        for table in ("skill_evidence", "projects", "experiences", "skills"):
            connection.execute(f"DELETE FROM {table}")
        connection.execute(
            "DELETE FROM source_documents WHERE document_type != 'job_description'"
        )
        connection.execute("DELETE FROM career_preferences")
        if data["candidate_profile"] is None:
            connection.execute("DELETE FROM candidate_profiles")
            added = 0
        else:
            added = self._insert_all(connection, data)
            new_profile = connection.execute(
                "SELECT id FROM candidate_profiles ORDER BY id DESC LIMIT 1"
            ).fetchone()
            assert new_profile is not None
            new_profile_id = int(new_profile["id"])
            if old_profile_id is not None:
                connection.execute(
                    """
                    UPDATE source_documents
                    SET profile_id = ?
                    WHERE profile_id = ? AND document_type = 'job_description'
                    """,
                    (new_profile_id, old_profile_id),
                )
                connection.execute(
                    "DELETE FROM candidate_profiles WHERE id = ?",
                    (old_profile_id,),
                )
        return ImportResult("replace", added, 0, 0, 0)

    def _merge(
        self, connection: sqlite3.Connection, payload: dict[str, Any]
    ) -> ImportResult:
        data = payload["data"]
        imported_profile = data["candidate_profile"]
        if imported_profile is None:
            return ImportResult("merge", 0, 0, 0, 0)
        current_profile = connection.execute(
            "SELECT * FROM candidate_profiles ORDER BY id LIMIT 1"
        ).fetchone()
        added = updated = skipped = conflicts = 0
        if current_profile is None:
            added = self._insert_all(connection, data)
            return ImportResult("merge", added, 0, 0, 0)

        profile_id = int(current_profile["id"])
        changes: dict[str, Any] = {}
        for column in PROFILE_COLUMNS:
            if column in {"created_at", "updated_at"}:
                continue
            incoming = imported_profile.get(column)
            current = current_profile[column]
            if incoming not in (None, "") and current in (None, ""):
                changes[column] = incoming
            elif incoming not in (None, "") and incoming != current:
                conflicts += 1
        if changes:
            self._update_columns(
                connection, "candidate_profiles", profile_id, changes
            )
            updated += 1
        else:
            skipped += 1

        preference = data["career_preferences"]
        if preference is not None:
            current_preference = connection.execute(
                "SELECT * FROM career_preferences WHERE profile_id = ?", (profile_id,)
            ).fetchone()
            if current_preference is None:
                self._insert_record(
                    connection,
                    "career_preferences",
                    {**preference, "profile_id": profile_id},
                    ("profile_id", *PREFERENCE_COLUMNS),
                )
                added += 1
            else:
                merged: dict[str, Any] = {}
                for field in LIST_FIELDS["career_preferences"]:
                    current_values = deserialize_string_list(current_preference[field])
                    incoming_values = normalize_string_list(preference.get(field, []))
                    merged[field] = serialize_string_list(
                        [*current_values, *incoming_values]
                    )
                for field in PREFERENCE_COLUMNS:
                    if field in LIST_FIELDS["career_preferences"] or field in {
                        "created_at",
                        "updated_at",
                    }:
                        continue
                    incoming = preference.get(field)
                    current = current_preference[field]
                    if field in BOOLEAN_FIELDS["career_preferences"]:
                        merged[field] = int(bool(current) or bool(incoming))
                    elif current in (None, "") and incoming not in (None, ""):
                        merged[field] = incoming
                    else:
                        merged[field] = current
                        if (
                            incoming not in (None, "")
                            and current not in (None, "")
                            and incoming != current
                        ):
                            conflicts += 1
                if any(
                    merged[field] != current_preference[field] for field in merged
                ):
                    self._update_columns(
                        connection,
                        "career_preferences",
                        int(current_preference["id"]),
                        merged,
                    )
                    updated += 1
                else:
                    skipped += 1

        experience_map, counts = self._merge_simple_records(
            connection,
            data["experiences"],
            table="experiences",
            columns=EXPERIENCE_COLUMNS,
            profile_id=profile_id,
            key_fields=("company_name", "position", "start_date"),
        )
        added += counts[0]
        skipped += counts[1]
        conflicts += counts[2]

        project_map: dict[int, int] = {}
        for item in data["projects"]:
            imported_id = int(item["id"])
            key = (_casefold(item.get("project_name")), item.get("start_date"))
            existing = connection.execute(
                """
                SELECT * FROM projects
                WHERE profile_id = ? AND lower(trim(project_name)) = ?
                  AND start_date = ?
                ORDER BY id LIMIT 1
                """,
                (profile_id, key[0], key[1]),
            ).fetchone()
            record = dict(item)
            imported_experience_id = record.get("experience_id")
            record["experience_id"] = (
                experience_map.get(int(imported_experience_id))
                if imported_experience_id is not None
                else None
            )
            if existing is not None:
                project_map[imported_id] = int(existing["id"])
                skipped += 1
                if not self._record_matches(existing, record, PROJECT_COLUMNS):
                    conflicts += 1
                continue
            new_id = self._insert_record(
                connection,
                "projects",
                {**record, "profile_id": profile_id},
                ("profile_id", *PROJECT_COLUMNS),
            )
            project_map[imported_id] = new_id
            added += 1

        skill_map, counts = self._merge_simple_records(
            connection,
            data["skills"],
            table="skills",
            columns=SKILL_COLUMNS,
            profile_id=profile_id,
            key_fields=("skill_name",),
        )
        added += counts[0]
        skipped += counts[1]
        conflicts += counts[2]

        document_map: dict[int, int] = {}
        for item in data["source_documents"]:
            imported_id = int(item["id"])
            existing = connection.execute(
                """
                SELECT * FROM source_documents
                WHERE profile_id = ? AND lower(sha256) = ?
                ORDER BY id LIMIT 1
                """,
                (profile_id, _casefold(item.get("sha256"))),
            ).fetchone()
            if existing is not None:
                document_map[imported_id] = int(existing["id"])
                skipped += 1
                if not self._record_matches(existing, item, DOCUMENT_COLUMNS):
                    conflicts += 1
                continue
            new_id = self._insert_record(
                connection,
                "source_documents",
                {**item, "profile_id": profile_id},
                ("profile_id", *DOCUMENT_COLUMNS),
            )
            document_map[imported_id] = new_id
            added += 1

        evidence_map: dict[int, int] = {}
        for item in data["skill_evidence"]:
            record = dict(item)
            imported_id = int(record["id"])
            record["skill_id"] = skill_map[int(record["skill_id"])]
            for field, mapping in (
                ("experience_id", experience_map),
                ("project_id", project_map),
                ("source_document_id", document_map),
            ):
                if record.get(field) is not None:
                    record[field] = mapping[int(record[field])]
            existing = connection.execute(
                """
                SELECT * FROM skill_evidence
                WHERE skill_id = ? AND evidence_type = ?
                  AND ifnull(experience_id, -1) = ifnull(?, -1)
                  AND ifnull(project_id, -1) = ifnull(?, -1)
                  AND ifnull(source_document_id, -1) = ifnull(?, -1)
                  AND evidence_description = ?
                ORDER BY id LIMIT 1
                """,
                (
                    record["skill_id"],
                    record.get("evidence_type"),
                    record.get("experience_id"),
                    record.get("project_id"),
                    record.get("source_document_id"),
                    record.get("evidence_description", ""),
                ),
            ).fetchone()
            if existing is not None:
                evidence_map[imported_id] = int(existing["id"])
                skipped += 1
            else:
                evidence_map[imported_id] = self._insert_record(
                    connection,
                    "skill_evidence",
                    record,
                    EVIDENCE_COLUMNS,
                )
                added += 1

        for item in data["content_evidence_links"]:
            record = dict(item)
            record["source_document_id"] = document_map[
                int(record["source_document_id"])
            ]
            target_mapping = {
                "experience": experience_map,
                "project": project_map,
                "skill_evidence": evidence_map,
            }.get(record.get("target_type"))
            if target_mapping is not None:
                record["target_id"] = target_mapping[int(record["target_id"])]
            existing = connection.execute(
                """
                SELECT id FROM content_evidence_links
                WHERE source_document_id = ? AND target_type = ?
                  AND target_id = ? AND relation_type = ?
                """,
                (
                    record["source_document_id"],
                    record.get("target_type"),
                    record.get("target_id"),
                    record.get("relation_type", "supports"),
                ),
            ).fetchone()
            if existing is not None:
                skipped += 1
            else:
                self._insert_record(
                    connection,
                    "content_evidence_links",
                    record,
                    LINK_COLUMNS,
                )
                added += 1
        return ImportResult("merge", added, updated, skipped, conflicts)

    def _insert_all(
        self, connection: sqlite3.Connection, data: dict[str, Any]
    ) -> int:
        profile = data["candidate_profile"]
        if profile is None:
            return 0
        profile_id = self._insert_record(
            connection, "candidate_profiles", profile, PROFILE_COLUMNS
        )
        added = 1
        preference = data["career_preferences"]
        if preference is not None:
            self._insert_record(
                connection,
                "career_preferences",
                {**preference, "profile_id": profile_id},
                ("profile_id", *PREFERENCE_COLUMNS),
            )
            added += 1
        maps: dict[str, dict[int, int]] = {
            "experiences": {},
            "projects": {},
            "skills": {},
            "source_documents": {},
            "skill_evidence": {},
        }
        for item in data["experiences"]:
            maps["experiences"][int(item["id"])] = self._insert_record(
                connection,
                "experiences",
                {**item, "profile_id": profile_id},
                ("profile_id", *EXPERIENCE_COLUMNS),
            )
            added += 1
        for item in data["projects"]:
            record = dict(item)
            if record.get("experience_id") is not None:
                record["experience_id"] = maps["experiences"][
                    int(record["experience_id"])
                ]
            maps["projects"][int(item["id"])] = self._insert_record(
                connection,
                "projects",
                {**record, "profile_id": profile_id},
                ("profile_id", *PROJECT_COLUMNS),
            )
            added += 1
        for item in data["skills"]:
            maps["skills"][int(item["id"])] = self._insert_record(
                connection,
                "skills",
                {**item, "profile_id": profile_id},
                ("profile_id", *SKILL_COLUMNS),
            )
            added += 1
        for item in data["source_documents"]:
            maps["source_documents"][int(item["id"])] = self._insert_record(
                connection,
                "source_documents",
                {**item, "profile_id": profile_id},
                ("profile_id", *DOCUMENT_COLUMNS),
            )
            added += 1
        for item in data["skill_evidence"]:
            record = dict(item)
            record["skill_id"] = maps["skills"][int(record["skill_id"])]
            for field, map_name in (
                ("experience_id", "experiences"),
                ("project_id", "projects"),
                ("source_document_id", "source_documents"),
            ):
                if record.get(field) is not None:
                    record[field] = maps[map_name][int(record[field])]
            maps["skill_evidence"][int(item["id"])] = self._insert_record(
                connection, "skill_evidence", record, EVIDENCE_COLUMNS
            )
            added += 1
        for item in data["content_evidence_links"]:
            record = dict(item)
            record["source_document_id"] = maps["source_documents"][
                int(record["source_document_id"])
            ]
            map_name = {
                "experience": "experiences",
                "project": "projects",
                "skill_evidence": "skill_evidence",
            }.get(record.get("target_type"))
            if map_name is not None:
                record["target_id"] = maps[map_name][int(record["target_id"])]
            self._insert_record(
                connection, "content_evidence_links", record, LINK_COLUMNS
            )
            added += 1
        return added

    def _merge_simple_records(
        self,
        connection: sqlite3.Connection,
        records: list[dict[str, Any]],
        *,
        table: str,
        columns: tuple[str, ...],
        profile_id: int,
        key_fields: tuple[str, ...],
    ) -> tuple[dict[int, int], tuple[int, int, int]]:
        mapping: dict[int, int] = {}
        added = skipped = conflicts = 0
        existing_rows = connection.execute(
            f"SELECT * FROM {table} WHERE profile_id = ?", (profile_id,)
        ).fetchall()
        existing_by_key = {
            tuple(_casefold(row[field]) for field in key_fields): row
            for row in existing_rows
        }
        for item in records:
            imported_id = int(item["id"])
            key = tuple(_casefold(item.get(field)) for field in key_fields)
            existing = existing_by_key.get(key)
            if existing is not None:
                mapping[imported_id] = int(existing["id"])
                skipped += 1
                if not self._record_matches(existing, item, columns):
                    conflicts += 1
                continue
            new_id = self._insert_record(
                connection,
                table,
                {**item, "profile_id": profile_id},
                ("profile_id", *columns),
            )
            mapping[imported_id] = new_id
            added += 1
        return mapping, (added, skipped, conflicts)

    @staticmethod
    def _record_matches(
        existing: sqlite3.Row, incoming: dict[str, Any], columns: Iterable[str]
    ) -> bool:
        ignored = {"created_at", "updated_at"}
        for column in columns:
            if column in ignored or column not in incoming:
                continue
            current = existing[column]
            candidate = incoming[column]
            if column in {
                field for fields in LIST_FIELDS.values() for field in fields
            }:
                current = deserialize_string_list(current)
                candidate = normalize_string_list(candidate)
            if column in {
                field for fields in BOOLEAN_FIELDS.values() for field in fields
            }:
                current = bool(current)
                candidate = bool(candidate)
            if current != candidate:
                return False
        return True

    @staticmethod
    def _insert_record(
        connection: sqlite3.Connection,
        table: str,
        record: dict[str, Any],
        columns: Iterable[str],
    ) -> int:
        allowed = [column for column in columns if column in record and column != "id"]
        values: list[Any] = []
        for column in allowed:
            value = record[column]
            if column in {
                field for fields in LIST_FIELDS.values() for field in fields
            }:
                value = serialize_string_list(value)
            elif column in {
                field for fields in BOOLEAN_FIELDS.values() for field in fields
            }:
                value = int(bool(value))
            values.append(value)
        placeholders = ", ".join("?" for _ in allowed)
        cursor = connection.execute(
            f"INSERT INTO {table}({', '.join(allowed)}) VALUES ({placeholders})",
            values,
        )
        return int(cursor.lastrowid)

    @staticmethod
    def _update_columns(
        connection: sqlite3.Connection,
        table: str,
        record_id: int,
        changes: dict[str, Any],
    ) -> None:
        assignments = ", ".join(f"{column} = ?" for column in changes)
        connection.execute(
            f"UPDATE {table} SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (*changes.values(), record_id),
        )
