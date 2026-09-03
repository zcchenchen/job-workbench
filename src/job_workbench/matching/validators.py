"""岗位匹配状态、策略和证据关联的输入校验。"""

from __future__ import annotations

from typing import Any

from job_workbench.jobs.validators import JobValidationError, normalize_optional_text


MATCH_STATUS_LABELS = {
    "matched": "匹配",
    "partial": "部分匹配",
    "gap": "暂不匹配",
    "unverified": "待确认",
    "not_applicable": "不适用",
}

RISK_LEVEL_LABELS = {
    "low": "低",
    "medium": "中",
    "high": "高",
    "critical": "核心风险",
}

RESUME_STRATEGY_LABELS = {
    "strengthen": "强化",
    "keep": "保留",
    "downplay": "弱化",
    "omit": "不写",
    "pending": "待确认",
}

INTERVIEW_STRATEGY_LABELS = {
    "focus": "重点准备",
    "normal": "正常准备",
    "overview": "简单了解",
    "disclose_gap": "主动说明短板",
    "not_applicable": "不涉及",
}

RECOMMENDATION_LABELS = {
    "strongly_recommend": "强烈建议投递",
    "recommend": "建议投递",
    "consider": "可以尝试",
    "cautious": "谨慎投递",
    "not_recommend": "不建议投递",
    "pending": "待评估",
}

PRIORITY_LABELS = {
    "P0": "P0",
    "P1": "P1",
    "P2": "P2",
    "P3": "P3",
    "pending": "待定",
}

RELEVANCE_LABELS = {"high": "高", "medium": "中", "low": "低"}
EVIDENCE_TYPES = {
    "experience",
    "project",
    "skill",
    "skill_evidence",
    "source_document",
}


def prepare_match_item(values: dict[str, Any]) -> dict[str, Any]:
    match_status = str(values.get("match_status", "unverified"))
    if match_status not in MATCH_STATUS_LABELS:
        raise JobValidationError("匹配状态无效。")
    risk_level = str(values.get("risk_level", "medium"))
    if risk_level not in RISK_LEVEL_LABELS:
        raise JobValidationError("风险等级无效。")
    resume_strategy = str(values.get("resume_strategy", "pending"))
    if resume_strategy not in RESUME_STRATEGY_LABELS:
        raise JobValidationError("简历处理策略无效。")
    interview_strategy = str(values.get("interview_strategy", "normal"))
    if interview_strategy not in INTERVIEW_STRATEGY_LABELS:
        raise JobValidationError("面试处理策略无效。")
    return {
        "match_status": match_status,
        "risk_level": risk_level,
        "evidence_summary": normalize_optional_text(values.get("evidence_summary")),
        "resume_strategy": resume_strategy,
        "resume_strategy_note": normalize_optional_text(
            values.get("resume_strategy_note")
        ),
        "interview_strategy": interview_strategy,
        "interview_strategy_note": normalize_optional_text(
            values.get("interview_strategy_note")
        ),
        "notes": normalize_optional_text(values.get("notes")),
        "user_confirmed": 1 if bool(values.get("user_confirmed", False)) else 0,
    }


def prepare_evidence_link(value: dict[str, Any]) -> dict[str, Any]:
    evidence_type = str(value.get("evidence_type", ""))
    if evidence_type not in EVIDENCE_TYPES:
        raise JobValidationError("证据类型无效。")
    evidence_id = value.get("evidence_id")
    if evidence_id in (None, ""):
        raise JobValidationError("请选择有效的职业画像证据。")
    relevance = str(value.get("relevance", "medium"))
    if relevance not in RELEVANCE_LABELS:
        raise JobValidationError("证据相关度无效。")
    return {
        "evidence_type": evidence_type,
        "evidence_id": int(evidence_id),
        "relevance": relevance,
        "notes": normalize_optional_text(value.get("notes")),
    }


def prepare_match_decision(values: dict[str, Any]) -> dict[str, str]:
    recommendation = str(values.get("recommendation_status", "pending"))
    if recommendation not in RECOMMENDATION_LABELS:
        raise JobValidationError("投递建议状态无效。")
    priority = str(values.get("application_priority", "pending"))
    if priority not in PRIORITY_LABELS:
        raise JobValidationError("投递优先级无效。")
    return {
        "recommendation_status": recommendation,
        "application_priority": priority,
        "summary_notes": normalize_optional_text(values.get("summary_notes")),
    }
