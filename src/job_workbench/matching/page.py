"""岗位匹配与职业画像证据映射的中文 Streamlit 页面。"""

from __future__ import annotations

from typing import Any

import streamlit as st

from job_workbench.config import AppPaths
from job_workbench.jobs.structuring_validators import (
    IMPORTANCE_LABELS,
    REQUIREMENT_TYPE_LABELS,
)
from job_workbench.jobs.validators import JobValidationError
from job_workbench.matching.repository import MatchingRepository
from job_workbench.matching.service import MatchingService
from job_workbench.matching.validators import (
    INTERVIEW_STRATEGY_LABELS,
    MATCH_STATUS_LABELS,
    PRIORITY_LABELS,
    RECOMMENDATION_LABELS,
    RESUME_STRATEGY_LABELS,
    RISK_LEVEL_LABELS,
)


MATCH_VERSION_STATUS_LABELS = {
    "draft": "草稿",
    "confirmed": "已确认",
    "outdated": "已过期",
    "archived": "已归档",
}


def _remember(message: str, *, error: bool = False) -> None:
    st.session_state["_matching_message"] = (message, error)
    st.rerun()


def _show_message() -> None:
    message = st.session_state.pop("_matching_message", None)
    if message is None:
        return
    text, error = message
    (st.error if error else st.success)(text)


def _select(
    label: str,
    options: dict[str, str],
    current: str,
    *,
    key: str,
    disabled: bool,
) -> str:
    values = list(options)
    index = values.index(current) if current in values else 0
    return st.selectbox(
        label,
        values,
        index=index,
        format_func=lambda value: options[value],
        key=key,
        disabled=disabled,
    )


def _evidence_key(link: dict[str, Any]) -> str:
    column = {
        "experience": "experience_id",
        "project": "project_id",
        "skill": "skill_id",
        "skill_evidence": "skill_evidence_id",
        "source_document": "source_document_id",
    }[str(link["evidence_type"])]
    return f"{link['evidence_type']}:{link[column]}"


def _render_summary(service: MatchingService, match: dict[str, Any]) -> None:
    summary = service.summary(int(match["id"]))
    st.subheader("匹配概览")
    columns = st.columns(6)
    values = (
        ("要求总数", summary.total),
        ("已确认", summary.confirmed),
        ("匹配", summary.status_counts["matched"]),
        ("部分匹配", summary.status_counts["partial"]),
        ("缺口", summary.status_counts["gap"]),
        ("待确认", summary.status_counts["unverified"]),
    )
    for column, (label, value) in zip(columns, values, strict=True):
        column.metric(label, value)
    hard = st.columns(3)
    hard[0].metric("硬门槛", summary.hard_gate_total)
    hard[1].metric("满足", summary.hard_gate_satisfied)
    hard[2].metric("存在风险", summary.hard_gate_risks)

    blocks = (
        ("核心匹配优势", summary.advantages),
        ("主要风险短板", summary.risks),
        ("简历强化建议", summary.resume_strategies),
        ("面试准备重点", summary.interview_strategies),
    )
    for title, entries in blocks:
        with st.expander(title, expanded=False):
            if entries:
                for entry in entries:
                    st.write(f"- {entry}")
            else:
                st.caption("暂无已确认内容。")


def _render_hard_gates(items: list[dict[str, Any]]) -> None:
    hard_items = [item for item in items if item["is_mandatory"]]
    st.subheader("硬门槛")
    if not hard_items:
        st.info("当前结构化JD没有标记硬门槛。")
        return
    for item in hard_items:
        status = MATCH_STATUS_LABELS[item["match_status"]]
        risk = RISK_LEVEL_LABELS[item["risk_level"]]
        st.write(f"- {item['original_text']}｜状态：{status}｜风险：{risk}")


def _render_item(
    item: dict[str, Any],
    suggestion: Any,
    catalog: list[dict[str, Any]],
    *,
    disabled: bool,
) -> dict[str, Any]:
    item_id = int(item["id"])
    key = f"match-item-{item_id}"
    hard_text = "｜硬门槛" if item["is_mandatory"] else ""
    st.markdown(f"**{item['original_text']}**")
    st.caption(
        f"{REQUIREMENT_TYPE_LABELS[item['requirement_type']]}｜"
        f"重要程度：{IMPORTANCE_LABELS[item['importance']]}{hard_text}"
    )
    st.info(
        f"规则候选：{MATCH_STATUS_LABELS[suggestion.suggested_status]}。"
        f"{suggestion.reason}（仅供参考，不会自动确认）"
    )
    columns = st.columns(2)
    with columns[0]:
        status = _select(
            "匹配状态",
            MATCH_STATUS_LABELS,
            str(item["match_status"]),
            key=f"{key}-status",
            disabled=disabled,
        )
    with columns[1]:
        risk = _select(
            "风险等级",
            RISK_LEVEL_LABELS,
            str(item["risk_level"]),
            key=f"{key}-risk",
            disabled=disabled,
        )
    catalog_by_key = {entry["key"]: entry for entry in catalog}
    current_keys = [
        evidence_key
        for link in item["evidence_links"]
        if (evidence_key := _evidence_key(link)) in catalog_by_key
    ]
    selected_keys = st.multiselect(
        "关联真实证据",
        list(catalog_by_key),
        default=current_keys,
        format_func=lambda value: catalog_by_key[value]["label"],
        key=f"{key}-evidence",
        disabled=disabled,
    )
    evidence_summary = st.text_input(
        "证据说明（选填）",
        value=str(item["evidence_summary"] or ""),
        key=f"{key}-evidence-summary",
        disabled=disabled,
        placeholder="用一句话说明这项经历如何证明符合要求",
    )
    with st.expander("简历策略、面试策略和备注", expanded=False):
        resume_strategy = _select(
            "简历策略",
            RESUME_STRATEGY_LABELS,
            str(item["resume_strategy"]),
            key=f"{key}-resume",
            disabled=disabled,
        )
        resume_note = st.text_input(
            "简历策略说明（选填）",
            value=str(item["resume_strategy_note"] or ""),
            key=f"{key}-resume-note",
            disabled=disabled,
        )
        interview_strategy = _select(
            "面试策略",
            INTERVIEW_STRATEGY_LABELS,
            str(item["interview_strategy"]),
            key=f"{key}-interview",
            disabled=disabled,
        )
        interview_note = st.text_input(
            "面试策略说明（选填）",
            value=str(item["interview_strategy_note"] or ""),
            key=f"{key}-interview-note",
            disabled=disabled,
        )
        notes = st.text_area(
            "备注（选填）",
            value=str(item["notes"] or ""),
            key=f"{key}-notes",
            disabled=disabled,
        )
    confirmed = st.checkbox(
        "我已核对本条结论",
        value=bool(item["user_confirmed"]),
        key=f"{key}-confirmed",
        disabled=disabled,
    )
    st.divider()
    return {
        "requirement_match_id": item_id,
        "values": {
            "match_status": status,
            "risk_level": risk,
            "evidence_summary": evidence_summary,
            "resume_strategy": resume_strategy,
            "resume_strategy_note": resume_note,
            "interview_strategy": interview_strategy,
            "interview_strategy_note": interview_note,
            "notes": notes,
            "user_confirmed": confirmed,
        },
        "evidence_links": [
            {
                "evidence_type": catalog_by_key[value]["evidence_type"],
                "evidence_id": catalog_by_key[value]["evidence_id"],
                "relevance": "medium",
                "notes": "",
            }
            for value in selected_keys
        ],
    }


def _render_match(service: MatchingService, match: dict[str, Any]) -> None:
    match_id = int(match["id"])
    st.subheader("岗位信息")
    columns = st.columns(5)
    for column, label, value in (
        (columns[0], "JD编号", match["job_code"]),
        (columns[1], "岗位", match["job_title"]),
        (columns[2], "公司", match["company_name"]),
        (columns[3], "结构化版本", f"V{match['structure_version_number']}"),
        (columns[4], "匹配版本", f"V{match['version_number']}"),
    ):
        column.metric(label, value or "未填写")
    if match["is_outdated"]:
        st.warning("当前匹配结果可能已过期。请复制旧匹配为新草稿后重新核对。")
    locked = match["status"] != "draft"
    st.caption(f"版本状态：{MATCH_VERSION_STATUS_LABELS[match['status']]}")
    _render_summary(service, match)
    items = service.list_items(match_id)
    _render_hard_gates(items)

    st.subheader("逐项匹配")
    filters = st.columns(4)
    only_unconfirmed = filters[0].checkbox("只看未确认", key="match-unconfirmed")
    only_gap = filters[1].checkbox("只看缺口", key="match-gap")
    only_hard = filters[2].checkbox("只看硬门槛", key="match-hard")
    only_high = filters[3].checkbox("只看高重要性", key="match-high")
    filtered = [
        item
        for item in items
        if (not only_unconfirmed or not item["user_confirmed"])
        and (not only_gap or item["match_status"] in {"partial", "gap"})
        and (not only_hard or item["is_mandatory"])
        and (not only_high or item["importance"] in {"critical", "high"})
    ]
    suggestions = service.suggestions(match_id)
    catalog = service.evidence_catalog(int(match["profile_id"]))
    pending: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in filtered:
        groups.setdefault(str(item["requirement_type"]), []).append(item)
    for requirement_type, group in groups.items():
        st.markdown(f"### {REQUIREMENT_TYPE_LABELS[requirement_type]}")
        for item in group:
            pending.append(
                _render_item(
                    item,
                    suggestions[int(item["id"])],
                    catalog,
                    disabled=locked,
                )
            )
    if not filtered:
        st.info("没有符合当前筛选条件的要求。")
    if not locked and st.button("全部保存", type="primary", key="save-all-matches"):
        result = service.save_many(pending)
        if result.errors:
            st.error(
                f"已保存 {result.saved} 条，{len(result.errors)} 条失败："
                + "；".join(result.errors.values())
            )
        else:
            _remember(f"已保存 {result.saved} 条逐项匹配。")

    st.subheader("岗位判断")
    decision = st.columns(2)
    with decision[0]:
        recommendation = _select(
            "投递建议",
            RECOMMENDATION_LABELS,
            str(match["recommendation_status"]),
            key=f"match-{match_id}-recommendation",
            disabled=locked,
        )
    with decision[1]:
        priority = _select(
            "投递优先级",
            PRIORITY_LABELS,
            str(match["application_priority"]),
            key=f"match-{match_id}-priority",
            disabled=locked,
        )
    summary_notes = st.text_area(
        "岗位判断备注（选填）",
        value=str(match["summary_notes"] or ""),
        key=f"match-{match_id}-summary-notes",
        disabled=locked,
    )
    if not locked and st.button("保存岗位判断", key="save-match-decision"):
        try:
            service.update_decision(
                match_id,
                {
                    "recommendation_status": recommendation,
                    "application_priority": priority,
                    "summary_notes": summary_notes,
                },
            )
            _remember("岗位判断已保存。")
        except JobValidationError as exc:
            st.error(str(exc))
    if not locked and st.button("确认并锁定匹配版本", key="confirm-match"):
        try:
            service.confirm_match(match_id)
            _remember("匹配版本已确认并锁定。")
        except JobValidationError as exc:
            st.error(str(exc))
    if locked or match["is_outdated"]:
        if st.button("复制为新草稿", key=f"copy-match-{match_id}"):
            try:
                service.create_draft(copy_from_match_id=match_id)
                _remember("已复制为新匹配草稿，请重新核对。")
            except JobValidationError as exc:
                st.error(str(exc))


def _render_history_detail(
    service: MatchingService, history: list[dict[str, Any]]
) -> None:
    """以只读方式查看历史匹配的逐项结论和证据，不复用编辑组件。"""
    selected_id = st.selectbox(
        "选择历史版本",
        [int(item["id"]) for item in history],
        format_func=lambda value: next(
            (
                f"V{item['version_number']}｜"
                f"{MATCH_VERSION_STATUS_LABELS[item['status']]}"
                + ("｜当前输入已变化" if item["is_outdated"] else "")
            )
            for item in history
            if int(item["id"]) == value
        ),
        key="matching-history-version",
    )
    selected = next(item for item in history if int(item["id"]) == selected_id)
    st.caption(
        f"JD来源V{selected['job_version_number']}｜"
        f"结构化V{selected['structure_version_number']}｜"
        f"投递建议：{RECOMMENDATION_LABELS[selected['recommendation_status']]}｜"
        f"优先级：{PRIORITY_LABELS[selected['application_priority']]}"
    )
    for item in service.list_items(selected_id):
        evidence = "、".join(
            str(link["evidence_label"]) for link in item["evidence_links"]
        ) or "未关联"
        st.write(
            f"- {item['original_text']}｜"
            f"{MATCH_STATUS_LABELS[item['match_status']]}｜"
            f"风险{RISK_LEVEL_LABELS[item['risk_level']]}｜证据：{evidence}"
        )


def render_matching_page(paths: AppPaths) -> None:
    """渲染当前激活JD的匹配工作台和历史版本。"""
    service = MatchingService(MatchingRepository(paths.database_path))
    st.title("岗位匹配")
    st.caption("基于结构化JD和真实职业画像逐条核对；当前不使用AI，也不计算总分。")
    _show_message()
    context = service.active_context()
    if context is None:
        st.info("请先在岗位库中设置当前激活JD。")
        return
    if (
        context["structure_version_id"] is None
        or context["structure_status"] != "confirmed"
        or context["structure_outdated"]
    ):
        st.info("当前岗位尚未完成JD结构化，请先完成JD结构化。")
        return
    current = service.get_current_match(int(context["job_id"]))
    if current is None:
        st.info("当前岗位尚未建立匹配版本。")
        if st.button("创建匹配草稿", type="primary"):
            try:
                service.create_draft()
                _remember("匹配草稿已创建。")
            except JobValidationError as exc:
                st.error(str(exc))
        return
    _render_match(service, current)

    with st.expander("历史匹配版本", expanded=False):
        history = service.list_matches(int(context["job_id"]))
        _render_history_detail(service, history)
