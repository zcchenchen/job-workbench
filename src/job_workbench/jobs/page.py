"""岗位库与当前激活JD的中文Streamlit页面。"""

from __future__ import annotations

import hashlib
from typing import Any

import streamlit as st

from job_workbench.config import AppPaths
from job_workbench.jobs.file_service import JobAttachmentService
from job_workbench.jobs.models import AttachmentInput, JobFilters
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobReferencedError, JobService
from job_workbench.jobs.structuring_repository import JobStructureRepository
from job_workbench.jobs.structuring_service import JobStructuringService
from job_workbench.jobs.structuring_validators import (
    IMPORTANCE_LABELS,
    REQUIREMENT_CONFIRMATION_LABELS,
    REQUIREMENT_TYPE_LABELS,
    STRUCTURE_STATUS_LABELS,
)
from job_workbench.jobs.validators import (
    INTEREST_LABELS,
    MANAGEMENT_STATUS_LABELS,
    JobValidationError,
)


ARCHIVE_FILTER_LABELS = {
    "active": "仅未归档",
    "archived": "仅已归档",
    "all": "全部",
}
CURRENT_FILTER_LABELS = {
    "all": "全部",
    "current": "仅当前JD",
    "not_current": "排除当前JD",
}
SORT_LABELS = {
    "created_at": "创建时间",
    "updated_at": "更新时间",
    "interest_level": "兴趣程度",
    "job_code": "岗位编号",
}


def _remember_message(message: str, *, warning: bool = False) -> None:
    st.session_state["_job_library_message"] = (message, warning)
    st.rerun()


def _show_message() -> None:
    message = st.session_state.pop("_job_library_message", None)
    if message is None:
        return
    text, warning = message
    if warning:
        st.warning(text)
    else:
        st.success(text)


def _interest_text(value: Any) -> str:
    if value is None:
        return "未设置"
    return INTEREST_LABELS.get(int(value), f"{value}星")


def render_active_job_card(service: JobService, *, allow_cancel: bool = False) -> None:
    """首页和岗位库共用的当前JD卡片。"""
    active = service.get_active_job()
    st.subheader("当前激活JD")
    if active is None:
        st.info("当前尚未设置激活岗位。")
        return
    columns = st.columns(3)
    columns[0].metric("岗位编号", active["job_code"])
    columns[1].metric("岗位名称", active["job_title"])
    columns[2].metric("公司", active["company_name"])
    st.write(
        f"城市：{active['city'] or '未填写'}｜"
        f"兴趣程度：{_interest_text(active['interest_level'])}｜"
        f"状态：{MANAGEMENT_STATUS_LABELS.get(active['management_status'], active['management_status'])}"
    )
    st.caption(f"激活时间：{active['activated_at'] or '未记录'}")
    if allow_cancel and st.button("取消当前JD", key="cancel-active-job-top"):
        service.cancel_active_job()
        _remember_message("已取消当前激活JD。")


def render_job_library(paths: AppPaths) -> None:
    """渲染岗位库的激活区、录入、列表、详情和分类管理。"""
    repository = JobRepository(paths.database_path)
    attachment_service = JobAttachmentService(paths)
    service = JobService(repository, attachment_service=attachment_service)
    structure_repository = JobStructureRepository(paths.database_path)
    structure_service = JobStructuringService(structure_repository)
    st.title("岗位库与JD管理")
    st.caption("当前阶段只保存和管理岗位资料，不进行AI解析、匹配或推荐。")
    _show_message()
    render_active_job_card(service, allow_cancel=True)
    _render_pending_activation(service, repository)
    _render_pending_archive(service, repository)

    tabs = st.tabs(
        ("新增岗位", "岗位列表", "岗位详情", "JD结构化", "岗位分类管理")
    )
    with tabs[0]:
        _render_create_job(repository, service, attachment_service)
    with tabs[1]:
        _render_job_list(repository, service)
    with tabs[2]:
        _render_job_details(repository, service, attachment_service)
    with tabs[3]:
        _render_job_structuring(repository, structure_repository, structure_service)
    with tabs[4]:
        _render_categories(repository)


def _attachment_input(uploaded: Any) -> AttachmentInput | None:
    if uploaded is None:
        return None
    return AttachmentInput(uploaded.name, uploaded.getvalue())


def _render_job_form(
    repository: JobRepository,
    attachment_service: JobAttachmentService,
    *,
    prefix: str,
    current: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, object], AttachmentInput | None, bool]:
    values = current or {}
    families = repository.list_role_families()
    if not families:
        st.error("当前没有可用岗位族，请先在“岗位分类管理”中新增。")
        return False, {}, None, False
    family_ids = [int(item["id"]) for item in families]
    default_family = int(values.get("role_family_id") or family_ids[0])
    if default_family not in family_ids:
        default_family = family_ids[0]
    family_id = st.selectbox(
        "岗位族",
        family_ids,
        index=family_ids.index(default_family),
        format_func=lambda item: next(
            row["name"] for row in families if int(row["id"]) == item
        ),
        key=f"{prefix}-family",
    )
    directions = repository.list_role_directions(family_id)
    direction_ids: list[int | None] = [None, *[int(item["id"]) for item in directions]]
    default_direction = values.get("role_direction_id")
    default_direction = int(default_direction) if default_direction is not None else None
    if default_direction not in direction_ids:
        default_direction = None
    direction_id = st.selectbox(
        "岗位方向（选填）",
        direction_ids,
        index=direction_ids.index(default_direction),
        format_func=lambda item: "暂不选择" if item is None else next(
            row["name"] for row in directions if int(row["id"]) == item
        ),
        key=f"{prefix}-direction",
    )
    uploaded = st.file_uploader(
        "JD原始附件（选填）",
        type=("md", "txt", "pdf", "docx", "png", "jpg", "jpeg", "webp"),
        key=f"{prefix}-attachment",
    )
    attachment = _attachment_input(uploaded)
    raw_key = f"{prefix}-raw-content"
    if raw_key not in st.session_state:
        st.session_state[raw_key] = str(values.get("raw_content", ""))
    if attachment is not None:
        digest = hashlib.sha256(attachment.content).hexdigest()
        digest_key = f"{prefix}-attachment-digest"
        if st.session_state.get(digest_key) != digest:
            try:
                extracted, warning = attachment_service.preview_text(attachment)
                if extracted and not str(st.session_state.get(raw_key, "")).strip():
                    st.session_state[raw_key] = extracted
                if warning:
                    st.info(warning)
            except JobValidationError as exc:
                st.error(str(exc))
            st.session_state[digest_key] = digest
    if values.get("original_filename"):
        st.caption(f"当前关联附件：{values['original_filename']}")

    with st.form(f"{prefix}-job-form"):
        title = st.text_input("岗位名称", value=str(values.get("job_title", "")))
        company = st.text_input("公司名称", value=str(values.get("company_name", "")))
        city = st.text_input("城市", value=str(values.get("city", "")))
        salary_text = st.text_input("薪资", value=str(values.get("salary_text", "")))
        raw_content = st.text_area(
            "JD原文",
            height=280,
            key=raw_key,
            help="保存用户提供的完整文本，只统一换行和首尾空白，不做AI改写。",
        )
        interest = st.selectbox(
            "兴趣程度",
            (1, 2, 3, 4, 5),
            index=max(0, int(values.get("interest_level") or 3) - 1),
            format_func=INTEREST_LABELS.get,
        )
        statuses = ("new", "reviewing", "target", "paused")
        current_status = str(values.get("management_status", "new"))
        if current_status not in statuses:
            current_status = "new"
        status = st.selectbox(
            "管理状态",
            statuses,
            index=statuses.index(current_status),
            format_func=MANAGEMENT_STATUS_LABELS.get,
        )
        with st.expander("更多信息（选填）"):
            salary_min = st.number_input(
                "最低薪资", min_value=0.0, value=float(values.get("salary_min") or 0)
            )
            salary_max = st.number_input(
                "最高薪资", min_value=0.0, value=float(values.get("salary_max") or 0)
            )
            salary_period = st.text_input(
                "薪资周期", value=str(values.get("salary_period") or "")
            )
            source_platform = st.text_input(
                "来源平台", value=str(values.get("source_platform", ""))
            )
            source_url = st.text_input(
                "来源链接", value=str(values.get("source_url", ""))
            )
            notes = st.text_area("备注", value=str(values.get("notes", "")))
            version_change_reason = st.text_input(
                "JD内容变更原因",
                value="",
                help="仅当JD原文、附件、来源、岗位名称或公司发生变化时用于新版本说明。",
                disabled=current is None,
            )
            clear_attachment = st.checkbox(
                "取消当前附件关联",
                value=False,
                disabled=not bool(values.get("source_document_id")),
            )
        submitted = st.form_submit_button("保存岗位")
    payload: dict[str, object] = {
        "job_title": title,
        "company_name": company,
        "city": city,
        "salary_text": salary_text,
        "salary_min": salary_min or None,
        "salary_max": salary_max or None,
        "salary_period": salary_period,
        "role_family_id": family_id,
        "role_direction_id": direction_id,
        "source_platform": source_platform,
        "source_url": source_url,
        "raw_content": raw_content,
        "interest_level": interest,
        "management_status": status,
        "notes": notes,
        "version_change_reason": version_change_reason,
    }
    return submitted, payload, attachment, clear_attachment


def _render_create_job(
    repository: JobRepository,
    service: JobService,
    attachment_service: JobAttachmentService,
) -> None:
    st.subheader("新增岗位")
    st.write("可以粘贴JD文本、上传原始附件，或同时提供两者。")
    submitted, payload, attachment, _ = _render_job_form(
        repository, attachment_service, prefix="new-job"
    )
    if not submitted:
        return
    try:
        result = service.create_job(payload, attachment=attachment)
        message = f"岗位已保存，系统编号：{result.job['job_code']}。"
        if result.warnings:
            message += " " + " ".join(result.warnings)
        _remember_message(message, warning=bool(result.warnings))
    except JobValidationError as exc:
        st.error(str(exc))


def _render_job_list(repository: JobRepository, service: JobService) -> None:
    st.subheader("岗位列表")
    families = repository.list_role_families(include_inactive=True)
    family_options: list[int | None] = [None, *[int(item["id"]) for item in families]]
    columns = st.columns(3)
    keyword = columns[0].text_input("关键词")
    company = columns[1].text_input("公司筛选")
    city = columns[2].text_input("城市筛选")
    columns = st.columns(4)
    family_id = columns[0].selectbox(
        "岗位族筛选",
        family_options,
        format_func=lambda item: "全部" if item is None else next(
            row["name"] for row in families if int(row["id"]) == item
        ),
    )
    status = columns[1].selectbox(
        "管理状态筛选",
        (None, "new", "reviewing", "target", "paused", "archived"),
        format_func=lambda item: "全部" if item is None else MANAGEMENT_STATUS_LABELS[item],
    )
    archive_filter = columns[2].selectbox(
        "归档筛选", tuple(ARCHIVE_FILTER_LABELS), format_func=ARCHIVE_FILTER_LABELS.get
    )
    current_filter = columns[3].selectbox(
        "当前JD筛选", tuple(CURRENT_FILTER_LABELS), format_func=CURRENT_FILTER_LABELS.get
    )
    columns = st.columns(2)
    sort_by = columns[0].selectbox(
        "排序字段", tuple(SORT_LABELS), format_func=SORT_LABELS.get
    )
    descending = columns[1].checkbox("倒序", value=True)
    jobs = service.list_jobs(
        JobFilters(
            keyword=keyword,
            company_name=company,
            city=city,
            role_family_id=family_id,
            management_status=status,
            archive_filter=archive_filter,
            current_filter=current_filter,
            sort_by=sort_by,
            descending=descending,
        )
    )
    if not jobs:
        st.info("没有符合条件的岗位。")
        return
    st.dataframe(
        [
            {
                "岗位编号": job["job_code"],
                "岗位名称": job["job_title"],
                "公司": job["company_name"],
                "城市": job["city"],
                "岗位族": job["role_family_name"],
                "兴趣程度": _interest_text(job["interest_level"]),
                "管理状态": MANAGEMENT_STATUS_LABELS[job["management_status"]],
                "当前JD": "是" if job["is_active_job"] else "否",
                "创建时间": job["created_at"],
            }
            for job in jobs
        ],
        use_container_width=True,
        hide_index=True,
    )
    selected_id = st.selectbox(
        "选择岗位进行操作",
        [int(job["id"]) for job in jobs],
        format_func=lambda item: next(
            f"{job['job_code']}｜{job['company_name']}｜{job['job_title']}"
            for job in jobs
            if int(job["id"]) == item
        ),
    )
    selected = next(job for job in jobs if int(job["id"]) == selected_id)
    actions = st.columns(3)
    if actions[0].button("查看或编辑详情", key="list-view-job"):
        st.session_state["_selected_job_id"] = selected_id
        st.info("已选择该岗位，请打开“岗位详情”页签。")
    if actions[1].button(
        "设为当前JD",
        key="list-activate-job",
        disabled=bool(selected["archived_at"]),
    ):
        st.session_state["_pending_active_job_id"] = selected_id
        st.rerun()
    if actions[2].button(
        "归档岗位",
        key="list-archive-job",
        disabled=bool(selected["archived_at"]),
    ):
        st.session_state["_pending_archive_job_id"] = selected_id
        st.rerun()


def _render_job_details(
    repository: JobRepository,
    service: JobService,
    attachment_service: JobAttachmentService,
) -> None:
    jobs = repository.list_jobs(JobFilters(archive_filter="all"))
    st.subheader("岗位详情")
    if not jobs:
        st.info("暂无岗位。")
        return
    ids = [int(item["id"]) for item in jobs]
    selected = st.session_state.get("_selected_job_id", ids[0])
    if selected not in ids:
        selected = ids[0]
    selected_id = st.selectbox(
        "选择岗位",
        ids,
        index=ids.index(selected),
        format_func=lambda item: next(
            f"{job['job_code']}｜{job['company_name']}｜{job['job_title']}"
            for job in jobs
            if int(job["id"]) == item
        ),
        key="job-detail-selection",
    )
    st.session_state["_selected_job_id"] = selected_id
    job = repository.get_job(selected_id)
    if job is None:
        st.error("岗位不存在。")
        return
    _show_job_detail(job)
    if job["archived_at"] is None:
        with st.expander("编辑岗位"):
            st.caption(f"岗位编号 {job['job_code']} 和原始创建时间不可修改。")
            submitted, payload, attachment, clear_attachment = _render_job_form(
                repository,
                attachment_service,
                prefix=f"edit-job-{selected_id}",
                current=job,
            )
            if submitted:
                try:
                    result = service.update_job(
                        selected_id,
                        payload,
                        attachment=attachment,
                        clear_attachment=clear_attachment,
                        version_change_reason=str(
                            payload.pop("version_change_reason", "")
                        ),
                    )
                    message = f"{result.job['job_code']} 已更新。"
                    if result.warnings:
                        message += " " + " ".join(result.warnings)
                    _remember_message(message, warning=bool(result.warnings))
                except JobValidationError as exc:
                    st.error(str(exc))
    actions = st.columns(3)
    if job["archived_at"] is None:
        if actions[0].button("设为当前JD", key=f"detail-activate-{selected_id}"):
            st.session_state["_pending_active_job_id"] = selected_id
            st.rerun()
        if actions[1].button("归档岗位", key=f"detail-archive-{selected_id}"):
            st.session_state["_pending_archive_job_id"] = selected_id
            st.rerun()
        if job["is_active_job"] and actions[2].button(
            "取消当前JD", key=f"detail-cancel-{selected_id}"
        ):
            service.cancel_active_job()
            _remember_message("已取消当前激活JD。")
    elif actions[0].button("取消归档", key=f"detail-unarchive-{selected_id}"):
        try:
            service.unarchive_job(selected_id)
            _remember_message(f"{job['job_code']} 已取消归档。")
        except JobValidationError as exc:
            st.error(str(exc))
    with st.expander("永久删除岗位"):
        st.warning("永久删除不可恢复，默认保留JD原始附件。")
        confirmed = st.checkbox(
            f"确认永久删除 {job['job_code']}｜{job['company_name']}",
            key=f"confirm-delete-job-{selected_id}",
        )
        delete_attachment = st.checkbox(
            "同时删除未被其他内容引用的原始附件",
            key=f"delete-job-attachment-{selected_id}",
        )
        if st.button(
            "永久删除",
            disabled=not confirmed,
            key=f"delete-job-{selected_id}",
        ):
            try:
                result = service.delete_job(
                    selected_id,
                    delete_unreferenced_attachment=delete_attachment,
                )
                _remember_message(f"{result.job_code} 已永久删除。")
            except (JobValidationError, JobReferencedError) as exc:
                st.error(str(exc))


def _show_job_detail(job: dict[str, Any]) -> None:
    columns = st.columns(3)
    columns[0].metric("岗位编号", job["job_code"])
    columns[1].metric("岗位名称", job["job_title"])
    columns[2].metric("公司", job["company_name"])
    st.write(f"城市：{job['city'] or '未填写'}")
    st.write(f"薪资：{job['salary_text'] or '未填写'}")
    st.write(
        f"岗位族：{job['role_family_name']}｜"
        f"岗位方向：{job['role_direction_name'] or '未选择'}"
    )
    st.write(
        f"兴趣程度：{_interest_text(job['interest_level'])}｜"
        f"管理状态：{MANAGEMENT_STATUS_LABELS[job['management_status']]}｜"
        f"当前JD：{'是' if job['is_active_job'] else '否'}"
    )
    st.write(f"来源平台：{job['source_platform'] or '未填写'}")
    st.write(f"来源链接：{job['source_url'] or '未填写'}")
    st.write(f"原始附件：{job['original_filename'] or '未上传'}")
    st.write(f"备注：{job['notes'] or '无'}")
    st.write(f"创建时间：{job['created_at']}｜更新时间：{job['updated_at']}")
    st.subheader("JD原文")
    if job["raw_content"]:
        st.code(job["raw_content"], language=None)
    else:
        st.info("该岗位只保存了原始附件，当前版本不自动解析正文。")


def _render_job_structuring(
    job_repository: JobRepository,
    structure_repository: JobStructureRepository,
    service: JobStructuringService,
) -> None:
    """人工维护JD结构化版本及其要求条目。"""
    st.subheader("JD结构化管理")
    st.caption("本阶段仅支持人工录入和确认，不进行AI提取或岗位匹配。")
    jobs = job_repository.list_jobs(JobFilters(archive_filter="all"))
    if not jobs:
        st.info("请先新增岗位，再维护JD结构化内容。")
        return
    job_ids = [int(item["id"]) for item in jobs]
    selected_id = st.selectbox(
        "选择岗位进行结构化",
        job_ids,
        format_func=lambda item: next(
            f"{job['job_code']}｜{job['company_name']}｜{job['job_title']}"
            for job in jobs
            if int(job["id"]) == item
        ),
        key="structure-job-selection",
    )
    job = job_repository.get_job(selected_id)
    assert job is not None
    current = service.get_current_structure(selected_id)
    versions = job_repository.list_job_versions(selected_id)
    columns = st.columns(3)
    columns[0].metric("岗位编号", job["job_code"])
    columns[1].metric("JD来源版本", f"V{versions[0]['version_number']}")
    columns[2].metric(
        "结构化状态",
        "未建立"
        if current is None
        else STRUCTURE_STATUS_LABELS[current["confirmation_status"]],
    )
    if current is not None and current["is_outdated"]:
        st.warning("JD来源内容已经更新，当前结构化版本可能过期，请建立新草稿复核。")
    if job["archived_at"] is not None:
        st.info("该岗位已归档，结构化历史只能查看。取消归档后才能新建或编辑草稿。")
    elif (
        current is None
        or current["confirmation_status"] != "draft"
        or bool(current["is_outdated"])
    ):
        with st.form(f"create-structure-{selected_id}"):
            reason = st.text_input(
                "新版本原因",
                value=(
                    "首次人工结构化"
                    if current is None
                    else "JD来源已更新，重新复核结构化要求"
                    if current["is_outdated"]
                    else "复核或修正JD要求"
                ),
            )
            copy_current = st.checkbox(
                "复制当前结构化要求",
                value=current is not None,
                disabled=current is None,
            )
            create_draft = st.form_submit_button("新建结构化草稿")
        if create_draft:
            try:
                draft = service.create_draft(
                    selected_id,
                    change_reason=reason,
                    copy_current=copy_current,
                )
                _remember_message(f"结构化草稿 V{draft['version_number']} 已建立。")
            except JobValidationError as exc:
                st.error(str(exc))

    current = service.get_current_structure(selected_id)
    if current is not None:
        _show_structure_header(current)
        requirements = service.list_requirements(int(current["id"]))
        _show_requirements(requirements)
        if (
            current["confirmation_status"] == "draft"
            and not current["is_outdated"]
            and job["archived_at"] is None
        ):
            _render_requirement_editor(service, int(current["id"]), requirements)
            st.divider()
            st.warning("确认后该版本将锁定；后续修改需要新建结构化版本。")
            confirmed = st.checkbox(
                "我已复核所有JD要求",
                key=f"confirm-structure-check-{current['id']}",
            )
            if st.button(
                "确认结构化版本",
                disabled=not confirmed,
                key=f"confirm-structure-{current['id']}",
            ):
                try:
                    service.confirm_structure(int(current["id"]))
                    _remember_message(
                        f"结构化版本 V{current['version_number']} 已确认。"
                    )
                except JobValidationError as exc:
                    st.error(str(exc))

    st.subheader("版本历史")
    structures = service.list_structures(selected_id)
    if not structures:
        st.info("暂无结构化版本。")
    else:
        st.dataframe(
            [
                {
                    "结构版本": f"V{item['version_number']}",
                    "绑定JD版本": f"V{item['job_version_number']}",
                    "状态": STRUCTURE_STATUS_LABELS[item["confirmation_status"]],
                    "当前": "是" if item["is_current"] else "否",
                    "可能过期": "是" if item["is_outdated"] else "否",
                    "变更原因": item["change_reason"],
                    "创建时间": item["created_at"],
                }
                for item in structures
            ],
            hide_index=True,
            use_container_width=True,
        )
    with st.expander("查看JD来源版本"):
        st.dataframe(
            [
                {
                    "版本": f"V{item['version_number']}",
                    "岗位名称": item["job_title"],
                    "公司": item["company_name"],
                    "原始附件": item["original_filename"] or "无",
                    "变更原因": item["change_reason"],
                    "创建时间": item["created_at"],
                }
                for item in versions
            ],
            hide_index=True,
            use_container_width=True,
        )


def _show_structure_header(structure: dict[str, Any]) -> None:
    st.subheader(f"当前结构化版本 V{structure['version_number']}")
    st.write(
        f"绑定JD来源版本：V{structure['job_version_number']}｜"
        f"状态：{STRUCTURE_STATUS_LABELS[structure['confirmation_status']]}｜"
        f"来源：用户人工维护"
    )
    st.caption(f"变更原因：{structure['change_reason'] or '未填写'}")


def _show_requirements(requirements: list[dict[str, Any]]) -> None:
    if not requirements:
        st.info("当前版本还没有JD要求，请逐条添加。")
        return
    st.dataframe(
        [
            {
                "顺序": item["display_order"],
                "类型": REQUIREMENT_TYPE_LABELS[item["requirement_type"]],
                "要求原文": item["original_text"],
                "结构化说明": item["structured_description"],
                "重要程度": IMPORTANCE_LABELS[item["importance"]],
                "硬门槛": "是" if item["is_mandatory"] else "否",
                "原文位置": item["source_location"],
                "确认状态": REQUIREMENT_CONFIRMATION_LABELS[
                    item["confirmation_status"]
                ],
            }
            for item in requirements
        ],
        hide_index=True,
        use_container_width=True,
    )


def _requirement_fields(prefix: str, current: dict[str, Any] | None = None) -> dict[str, Any]:
    values = current or {}
    requirement_types = tuple(REQUIREMENT_TYPE_LABELS)
    importance_values = tuple(IMPORTANCE_LABELS)
    confirmation_values = tuple(REQUIREMENT_CONFIRMATION_LABELS)
    requirement_type = st.selectbox(
        "要求类型",
        requirement_types,
        index=requirement_types.index(str(values.get("requirement_type", "must_have"))),
        format_func=REQUIREMENT_TYPE_LABELS.get,
        key=f"{prefix}-type",
    )
    original_text = st.text_area(
        "JD要求原文",
        value=str(values.get("original_text", "")),
        key=f"{prefix}-original",
    )
    structured_description = st.text_area(
        "结构化说明（选填）",
        value=str(values.get("structured_description", "")),
        help="用简洁语言说明该要求，不改变原文事实。",
        key=f"{prefix}-description",
    )
    columns = st.columns(3)
    importance = columns[0].selectbox(
        "重要程度",
        importance_values,
        index=importance_values.index(str(values.get("importance", "medium"))),
        format_func=IMPORTANCE_LABELS.get,
        key=f"{prefix}-importance",
    )
    mandatory = columns[1].checkbox(
        "是否硬门槛",
        value=bool(values.get("is_mandatory", False)),
        key=f"{prefix}-mandatory",
    )
    confirmation = columns[2].selectbox(
        "确认状态",
        confirmation_values,
        index=confirmation_values.index(
            str(values.get("confirmation_status", "confirmed"))
        ),
        format_func=REQUIREMENT_CONFIRMATION_LABELS.get,
        key=f"{prefix}-confirmation",
    )
    source_location = st.text_input(
        "原文位置（选填）",
        value=str(values.get("source_location", "")),
        placeholder="例如：任职要求第3条",
        key=f"{prefix}-location",
    )
    display_order = st.number_input(
        "显示顺序",
        value=int(values.get("display_order", 0)),
        step=1,
        key=f"{prefix}-order",
    )
    notes = st.text_input(
        "备注（选填）",
        value=str(values.get("notes", "")),
        key=f"{prefix}-notes",
    )
    return {
        "requirement_type": requirement_type,
        "original_text": original_text,
        "structured_description": structured_description,
        "importance": importance,
        "is_mandatory": mandatory,
        "source_location": source_location,
        "confirmation_status": confirmation,
        "display_order": display_order,
        "notes": notes,
    }


def _render_requirement_editor(
    service: JobStructuringService,
    structure_id: int,
    requirements: list[dict[str, Any]],
) -> None:
    with st.expander("新增JD要求", expanded=not requirements):
        with st.form(f"add-requirement-{structure_id}"):
            values = _requirement_fields(f"add-requirement-{structure_id}")
            submitted = st.form_submit_button("新增要求")
        if submitted:
            try:
                service.add_requirement(structure_id, values)
                _remember_message("JD要求已新增。")
            except JobValidationError as exc:
                st.error(str(exc))
    if not requirements:
        return
    with st.expander("编辑或删除JD要求"):
        requirement_id = st.selectbox(
            "选择要求",
            [int(item["id"]) for item in requirements],
            format_func=lambda item: next(
                f"{REQUIREMENT_TYPE_LABELS[row['requirement_type']]}｜{row['original_text'][:40]}"
                for row in requirements
                if int(row["id"]) == item
            ),
            key=f"edit-requirement-selection-{structure_id}",
        )
        selected = next(
            row for row in requirements if int(row["id"]) == requirement_id
        )
        with st.form(f"edit-requirement-{requirement_id}"):
            values = _requirement_fields(
                f"edit-requirement-{requirement_id}", selected
            )
            submitted = st.form_submit_button("保存要求修改")
        if submitted:
            try:
                service.update_requirement(requirement_id, values)
                _remember_message("JD要求已更新。")
            except JobValidationError as exc:
                st.error(str(exc))
        delete_confirmed = st.checkbox(
            "确认删除所选要求",
            key=f"delete-requirement-confirm-{requirement_id}",
        )
        if st.button(
            "删除所选要求",
            disabled=not delete_confirmed,
            key=f"delete-requirement-{requirement_id}",
        ):
            try:
                service.delete_requirement(requirement_id)
                _remember_message("JD要求已删除。")
            except JobValidationError as exc:
                st.error(str(exc))


def _render_pending_activation(service: JobService, repository: JobRepository) -> None:
    pending = st.session_state.get("_pending_active_job_id")
    if pending is None:
        return
    target = repository.get_job(int(pending))
    if target is None:
        st.session_state.pop("_pending_active_job_id", None)
        return
    current = service.get_active_job()
    st.warning(
        f"准备切换当前JD：{current['job_code'] + '｜' + current['job_title'] if current else '当前未设置'}"
        f" → {target['job_code']}｜{target['job_title']}"
    )
    confirmed = st.checkbox("确认切换当前激活JD", key="confirm-active-job-switch")
    columns = st.columns(2)
    if columns[0].button("确认切换", disabled=not confirmed):
        try:
            result = service.activate_job(int(pending))
            st.session_state.pop("_pending_active_job_id", None)
            _remember_message(
                "当前JD已切换。" if result.changed else "该岗位已经是当前JD。"
            )
        except JobValidationError as exc:
            st.error(str(exc))
    if columns[1].button("取消切换"):
        st.session_state.pop("_pending_active_job_id", None)
        st.rerun()


def _render_pending_archive(service: JobService, repository: JobRepository) -> None:
    pending = st.session_state.get("_pending_archive_job_id")
    if pending is None:
        return
    job = repository.get_job(int(pending))
    if job is None:
        st.session_state.pop("_pending_archive_job_id", None)
        return
    message = f"确认归档 {job['job_code']}｜{job['company_name']}｜{job['job_title']}？"
    if job["is_active_job"]:
        message += " 该岗位是当前JD，归档后会自动取消激活。"
    st.warning(message)
    confirmed = st.checkbox("确认归档该岗位", key="confirm-archive-job")
    columns = st.columns(2)
    if columns[0].button("确认归档", disabled=not confirmed):
        try:
            was_active = service.archive_job(int(pending))
            st.session_state.pop("_pending_archive_job_id", None)
            text = f"{job['job_code']} 已归档。"
            if was_active:
                text += " 当前JD状态已自动清空。"
            _remember_message(text)
        except JobValidationError as exc:
            st.error(str(exc))
    if columns[1].button("取消归档操作"):
        st.session_state.pop("_pending_archive_job_id", None)
        st.rerun()


def _render_categories(repository: JobRepository) -> None:
    st.subheader("新增自定义岗位族")
    with st.form("new-role-family"):
        family_name = st.text_input("岗位族名称")
        family_description = st.text_input("岗位族说明（选填）")
        add_family = st.form_submit_button("新增岗位族")
    if add_family:
        try:
            repository.create_role_family(family_name, description=family_description)
            _remember_message("自定义岗位族已新增。")
        except JobValidationError as exc:
            st.error(str(exc))

    families = repository.list_role_families()
    st.subheader("新增自定义岗位方向")
    if families:
        with st.form("new-role-direction"):
            family_id = st.selectbox(
                "所属岗位族",
                [int(item["id"]) for item in families],
                format_func=lambda item: next(
                    row["name"] for row in families if int(row["id"]) == item
                ),
            )
            direction_name = st.text_input("岗位方向名称")
            direction_description = st.text_input("岗位方向说明（选填）")
            add_direction = st.form_submit_button("新增岗位方向")
        if add_direction:
            try:
                repository.create_role_direction(
                    family_id,
                    direction_name,
                    description=direction_description,
                )
                _remember_message("自定义岗位方向已新增。")
            except JobValidationError as exc:
                st.error(str(exc))

    st.subheader("现有岗位分类")
    for family in repository.list_role_families(include_inactive=True):
        status = "可用" if family["is_active"] and family["archived_at"] is None else "已停用"
        with st.expander(f"{family['name']}｜{status}"):
            directions = repository.list_role_directions(
                int(family["id"]), include_inactive=True
            )
            if directions:
                st.write("岗位方向：" + "、".join(item["name"] for item in directions))
            else:
                st.write("暂无岗位方向。")
