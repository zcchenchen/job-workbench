"""JD结构化字段的中文枚举和输入校验。"""

from __future__ import annotations

from typing import Any

from job_workbench.jobs.validators import JobValidationError, normalize_optional_text


REQUIREMENT_TYPE_LABELS = {
    "responsibility": "岗位职责",
    "must_have": "必备要求",
    "preferred": "加分项",
    "skill": "技能要求",
    "experience": "经验要求",
    "education": "学历要求",
    "domain": "业务领域",
    "work_condition": "工作条件",
    "other": "其他",
}

IMPORTANCE_LABELS = {
    "critical": "关键",
    "high": "高",
    "medium": "中",
    "low": "低",
}

REQUIREMENT_CONFIRMATION_LABELS = {
    "pending": "待确认",
    "confirmed": "已确认",
    "rejected": "不采用",
}

STRUCTURE_STATUS_LABELS = {
    "draft": "草稿",
    "confirmed": "已确认",
    "rejected": "已拒绝",
}


def prepare_requirement(values: dict[str, Any]) -> dict[str, Any]:
    requirement_type = str(values.get("requirement_type", ""))
    if requirement_type not in REQUIREMENT_TYPE_LABELS:
        raise JobValidationError("要求类型无效。")
    original_text = normalize_optional_text(values.get("original_text"))
    if not original_text:
        raise JobValidationError("JD要求原文不能为空。")
    importance = str(values.get("importance", "medium"))
    if importance not in IMPORTANCE_LABELS:
        raise JobValidationError("重要程度无效。")
    confirmation_status = str(values.get("confirmation_status", "confirmed"))
    if confirmation_status not in REQUIREMENT_CONFIRMATION_LABELS:
        raise JobValidationError("确认状态无效。")
    try:
        display_order = int(values.get("display_order", 0))
    except (TypeError, ValueError) as exc:
        raise JobValidationError("显示顺序必须是整数。") from exc
    return {
        "requirement_type": requirement_type,
        "original_text": original_text,
        "structured_description": normalize_optional_text(
            values.get("structured_description")
        ),
        "importance": importance,
        "is_mandatory": 1 if bool(values.get("is_mandatory", False)) else 0,
        "source_location": normalize_optional_text(values.get("source_location")),
        "confirmation_status": confirmation_status,
        "display_order": display_order,
        "notes": normalize_optional_text(values.get("notes")),
    }
