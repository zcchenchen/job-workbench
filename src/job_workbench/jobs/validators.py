"""岗位字段、JD正文和上传文件校验。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.parse import urlparse

from job_workbench.profile.validation import ValidationError


MANAGEMENT_STATUSES = {"new", "reviewing", "target", "paused", "archived"}
EDITABLE_MANAGEMENT_STATUSES = {"new", "reviewing", "target", "paused"}
MANAGEMENT_STATUS_LABELS = {
    "new": "新录入",
    "reviewing": "查看中",
    "target": "重点关注",
    "paused": "暂缓",
    "archived": "已归档",
}
INTEREST_LABELS = {
    1: "1星：兴趣较低",
    2: "2星：一般",
    3: "3星：可以考虑",
    4: "4星：重点关注",
    5: "5星：优先投递",
}
ALLOWED_JOB_ATTACHMENT_EXTENSIONS = {
    ".md",
    ".txt",
    ".pdf",
    ".docx",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
}
TEXT_JOB_ATTACHMENT_EXTENSIONS = {".md", ".txt"}


class JobValidationError(ValidationError):
    """岗位资料不符合本阶段业务规则。"""


def normalize_name(value: object, *, field_name: str) -> str:
    normalized = " ".join(str(value or "").strip().split())
    if not normalized:
        raise JobValidationError(f"{field_name}不能为空。")
    return normalized


def normalize_optional_text(value: object) -> str:
    return str(value or "").strip()


def normalize_raw_content(value: object) -> str:
    """只统一换行并去除正文首尾空白，不重写实际内容。"""
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def content_hash(raw_content: str) -> str | None:
    normalized = normalize_raw_content(raw_content)
    if not normalized:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def validate_interest_level(value: object) -> int | None:
    if value in (None, ""):
        return None
    level = int(value)
    if level < 1 or level > 5:
        raise JobValidationError("兴趣程度必须在1至5星之间。")
    return level


def validate_management_status(value: object, *, allow_archived: bool = False) -> str:
    status = str(value or "new")
    allowed = MANAGEMENT_STATUSES if allow_archived else EDITABLE_MANAGEMENT_STATUSES
    if status not in allowed:
        raise JobValidationError("岗位管理状态无效。")
    return status


def validate_salary_range(
    minimum: object, maximum: object
) -> tuple[float | None, float | None]:
    salary_min = None if minimum in (None, "") else float(minimum)
    salary_max = None if maximum in (None, "") else float(maximum)
    if salary_min is not None and salary_min < 0:
        raise JobValidationError("最低薪资不能为负数。")
    if salary_max is not None and salary_max < 0:
        raise JobValidationError("最高薪资不能为负数。")
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        raise JobValidationError("最低薪资不能高于最高薪资。")
    return salary_min, salary_max


def validate_source_url(value: object) -> str:
    normalized = normalize_optional_text(value)
    if not normalized:
        return ""
    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise JobValidationError("来源链接必须是有效的http或https地址。")
    return normalized


def validate_attachment_filename(filename: str) -> str:
    normalized = filename.strip()
    if not normalized or "/" in normalized or "\\" in normalized or "\x00" in normalized:
        raise JobValidationError("附件文件名无效或包含路径字符。")
    extension = Path(normalized).suffix.lower()
    if extension not in ALLOWED_JOB_ATTACHMENT_EXTENSIONS:
        raise JobValidationError(
            "仅支持md、txt、pdf、docx、png、jpg、jpeg和webp格式。"
        )
    return normalized


def prepare_job_values(values: dict[str, object]) -> dict[str, object]:
    raw_content = normalize_raw_content(values.get("raw_content", ""))
    source_document_id = values.get("source_document_id")
    source_document_id = (
        int(source_document_id) if source_document_id not in (None, "") else None
    )
    if not raw_content and source_document_id is None:
        raise JobValidationError("请粘贴JD原文或上传JD原始附件。")
    family_id = values.get("role_family_id")
    if family_id in (None, ""):
        raise JobValidationError("请选择岗位族。")
    direction_id = values.get("role_direction_id")
    salary_min, salary_max = validate_salary_range(
        values.get("salary_min"), values.get("salary_max")
    )
    return {
        "job_title": normalize_name(values.get("job_title"), field_name="岗位名称"),
        "company_name": normalize_name(values.get("company_name"), field_name="公司名称"),
        "city": normalize_optional_text(values.get("city")),
        "salary_text": normalize_optional_text(values.get("salary_text")),
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_period": normalize_optional_text(values.get("salary_period")) or None,
        "role_family_id": int(family_id),
        "role_direction_id": (
            int(direction_id) if direction_id not in (None, "") else None
        ),
        "source_platform": normalize_optional_text(values.get("source_platform")),
        "source_url": validate_source_url(values.get("source_url")),
        "raw_content": raw_content,
        "normalized_content_hash": content_hash(raw_content),
        "source_document_id": source_document_id,
        "interest_level": validate_interest_level(values.get("interest_level", 3)),
        "management_status": validate_management_status(
            values.get("management_status", "new")
        ),
        "notes": normalize_optional_text(values.get("notes")),
    }
