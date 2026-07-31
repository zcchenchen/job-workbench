"""职业画像字段校验、序列化和脱敏。"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Iterable


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_PATTERN = re.compile(r"^[0-9+\-()\s.]{7,30}$")
FACT_STATUSES = {"confirmed", "draft", "disputed", "archived"}
DOCUMENT_TYPES = {"resume", "job_description", "project_material", "certificate", "other"}
EVIDENCE_TYPES = {
    "work_experience",
    "project_experience",
    "source_document",
    "learning_practice",
    "user_confirmation",
}


class ValidationError(ValueError):
    """用户输入不符合业务规则。"""


def validate_email(value: str) -> str:
    value = value.strip()
    if value and EMAIL_PATTERN.fullmatch(value) is None:
        raise ValidationError("邮箱格式不正确。")
    return value


def validate_phone(value: str) -> str:
    value = value.strip()
    if not value:
        return value
    if PHONE_PATTERN.fullmatch(value) is None:
        raise ValidationError("手机号格式不正确。")
    digits = sum(character.isdigit() for character in value)
    if digits < 7 or digits > 20:
        raise ValidationError("手机号应包含 7 至 20 位数字。")
    return value


def validate_years_of_experience(value: float | int) -> float:
    years = float(value)
    if years < 0:
        raise ValidationError("工作年限不能为负数。")
    if years > 80:
        raise ValidationError("工作年限超出合理范围。")
    return years


def parse_iso_date(value: str | None, *, field_name: str) -> str | None:
    if value is None or not value.strip():
        return None
    normalized = value.strip()
    try:
        date.fromisoformat(normalized)
    except ValueError as exc:
        raise ValidationError(f"{field_name}必须使用 YYYY-MM-DD 格式。") from exc
    return normalized


def validate_date_range(
    start_date: str,
    end_date: str | None,
    *,
    is_current: bool = False,
) -> tuple[str, str | None]:
    start = parse_iso_date(start_date, field_name="开始日期")
    if start is None:
        raise ValidationError("开始日期不能为空。")
    end = parse_iso_date(end_date, field_name="结束日期")
    if is_current:
        end = None
    elif end is None:
        raise ValidationError("非当前经历必须填写结束日期。")
    if end is not None and start > end:
        raise ValidationError("开始日期不能晚于结束日期。")
    return start, end


def validate_fact_status(value: str) -> str:
    if value not in FACT_STATUSES:
        raise ValidationError("事实状态无效。")
    return value


def validate_proficiency_level(value: int) -> int:
    level = int(value)
    if level < 0 or level > 5:
        raise ValidationError("技能熟练度必须在 L0 至 L5 之间。")
    return level


def normalize_string_list(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = str(value).strip()
        key = normalized.casefold()
        if normalized and key not in seen:
            result.append(normalized)
            seen.add(key)
    return result


def serialize_string_list(values: Iterable[str]) -> str:
    return json.dumps(normalize_string_list(values), ensure_ascii=False)


def deserialize_string_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValidationError("数据库中的多选字段格式无效。") from exc
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        raise ValidationError("数据库中的多选字段必须是字符串列表。")
    return normalize_string_list(parsed)


def mask_phone(value: str) -> str:
    value = value.strip()
    digits = [index for index, character in enumerate(value) if character.isdigit()]
    if len(digits) < 7:
        return "*" * len(value) if value else ""
    prefix_count = 5 if len(digits) >= 10 else 3
    keep = set(digits[:prefix_count] + digits[-2:])
    return "".join(character if index in keep or not character.isdigit() else "*" for index, character in enumerate(value))


def mask_email(value: str) -> str:
    value = value.strip()
    if not value or "@" not in value:
        return ""
    local, domain = value.split("@", 1)
    visible = local[:1]
    return f"{visible}{'*' * max(3, len(local) - 1)}@{domain}"


def skill_risk_messages(skill: dict[str, object]) -> list[str]:
    """根据等级、证据和简历许可返回中文风险提示。"""
    messages: list[str] = []
    level = int(skill["proficiency_level"])
    status = str(skill["evidence_status"])
    resume_allowed = bool(skill["resume_allowed"])
    if level >= 3 and status != "credible":
        messages.append("L3 及以上但缺少可信的真实证据。")
    if resume_allowed and level < 3:
        messages.append("技能低于 L3，写入简历存在熟练度风险。")
    if resume_allowed and status != "credible":
        messages.append("已允许写入简历，但当前证据不足。")
    if status == "learning_only":
        messages.append("当前只有学习或练习类证据。")
    if status == "credible":
        messages.append("已有可信证据。")
    return messages
