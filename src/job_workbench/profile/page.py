"""职业画像 Streamlit 页面。"""

from __future__ import annotations

from typing import Any

import streamlit as st

from job_workbench.config import AppPaths
from job_workbench.profile.file_storage import (
    DocumentReferencedError,
    DuplicateDocumentError,
    SourceDocumentService,
)
from job_workbench.profile.repository import ProfileRepository
from job_workbench.profile.validation import (
    ValidationError,
    mask_email,
    mask_phone,
)


DOCUMENT_TYPE_LABELS = {
    "resume": "原始简历",
    "job_description": "岗位 JD",
    "project_material": "项目材料",
    "certificate": "证书",
    "other": "其他",
}
RECOMMENDED_TARGET_ROLES = [
    "高级测试工程师",
    "自动化测试工程师",
    "测试开发工程师",
    "AI测试工程师",
    "大模型评测工程师",
    "数据质量工程师",
    "FDE/AI应用工程师",
    "解决方案工程师",
    "实施交付工程师",
    "业务分析师",
    "产品质量工程师",
]
RECOMMENDED_TARGET_CITIES = [
    "北京", "上海", "广州", "深圳", "杭州", "南京", "苏州", "郑州", "成都", "武汉", "远程"
]
RECOMMENDED_TECHNICAL_DIRECTIONS = [
    "软件测试与质量",
    "UI自动化",
    "接口自动化",
    "测试开发",
    "性能测试",
    "AI测试与大模型评测",
    "AI应用",
    "数据质量",
    "金融科技",
    "企业软件与SaaS",
    "Python开发",
    "解决方案与实施交付",
]
RECOMMENDED_TECHNOLOGIES = [
    "Python", "Java", "SQL", "Linux", "Selenium", "Playwright", "Pytest",
    "Postman", "JMeter", "Git", "Docker", "大模型评测",
]
WORK_SCHEDULE_OPTIONS = ["", "双休", "大小周", "单休", "不限"]
OFFICE_MODE_OPTIONS = ["", "现场办公", "混合办公", "远程办公", "不限"]
PROFICIENCY_LABELS = {
    1: "了解",
    2: "学习或练习过",
    3: "真实项目使用过",
    4: "能够独立应用并解决问题",
    5: "深入掌握，能够设计或指导他人",
}


def _options_with_saved(recommended: list[str], saved: list[str]) -> list[str]:
    """合并推荐项与历史自定义项，并保持用户原有顺序和值。"""
    return list(dict.fromkeys([*recommended, *saved]))


def _split_values(value: str) -> list[str]:
    return [item.strip() for item in value.replace("，", ",").split(",") if item.strip()]


def _show_error(exc: Exception) -> None:
    st.error(str(exc))


def _rerun_success(message: str) -> None:
    st.session_state["_profile_success_message"] = message
    st.rerun()


def _default_resume_permission(relation_key: str, resume_key: str) -> None:
    """选择真实经历时默认允许用于简历，用户仍可随后手工关闭。"""
    st.session_state[resume_key] = st.session_state.get(relation_key) is not None


def render_profile_module(paths: AppPaths) -> None:
    """渲染职业画像七个标签页。"""
    repository = ProfileRepository(paths.database_path)
    file_service = SourceDocumentService(
        repository, data_dir=paths.data_dir, source_files_dir=paths.source_files_dir
    )
    profile = repository.get_profile()

    st.title("职业画像与基础资料库")
    st.caption("所有数据仅保存在本地。AI 分析、JD 解析和简历生成尚未启用。")
    success_message = st.session_state.pop("_profile_success_message", None)
    if success_message:
        st.success(success_message)
    tabs = st.tabs(
        ("职业画像概览", "基本信息", "职业偏好", "工作经历", "项目经历", "技能", "原始材料")
    )
    with tabs[0]:
        _render_overview(repository, profile)
    with tabs[1]:
        _render_basic_information(repository, profile)
    if profile is None:
        for tab in tabs[2:]:
            with tab:
                st.info("请先在“基本信息”中创建职业画像。")
        return

    profile_id = int(profile["id"])
    with tabs[2]:
        _render_preferences(repository, profile_id)
    with tabs[3]:
        _render_experiences(repository, profile_id)
    with tabs[4]:
        _render_projects(repository, profile_id)
    with tabs[5]:
        _render_skills(repository, profile_id)
    with tabs[6]:
        _render_source_documents(repository, file_service, profile_id)


def _render_overview(
    repository: ProfileRepository, profile: dict[str, Any] | None
) -> None:
    if profile is None:
        st.info("尚未创建职业画像，请前往“基本信息”开始填写。")
        return
    profile_id = int(profile["id"])
    overview = repository.overview(profile_id)
    st.subheader("基本信息")
    st.write(f"姓名：{profile['full_name'] or '未填写'}")
    st.write(f"手机号：{mask_phone(profile['phone']) or '未填写'}")
    st.write(f"邮箱：{mask_email(profile['email']) or '未填写'}")
    st.write(f"当前城市：{profile['current_city'] or '未填写'}")
    first = st.columns(3)
    first[0].metric("工作经历数量", overview["experience_count"])
    first[1].metric("项目经历数量", overview["project_count"])
    first[2].metric("技能数量", overview["skill_count"])
    second = st.columns(3)
    second[0].metric("已关联经历的技能数量", overview["linked_skill_count"])
    second[1].metric("尚未关联经历的技能数量", overview["unlinked_skill_count"])
    second[2].metric("原始材料数量", overview["source_document_count"])


def _render_basic_information(
    repository: ProfileRepository, profile: dict[str, Any] | None
) -> None:
    st.subheader("基本信息")
    if profile is not None:
        st.info(
            f"概览脱敏显示：{mask_phone(profile['phone']) or '无手机号'}；"
            f"{mask_email(profile['email']) or '无邮箱'}。编辑表单显示完整值。"
        )
    values = profile or {}
    with st.form("profile-basic-form"):
        full_name = st.text_input("姓名", value=str(values.get("full_name", "")))
        phone = st.text_input("手机号", value=str(values.get("phone", "")))
        email = st.text_input("邮箱", value=str(values.get("email", "")))
        current_city = st.text_input("当前所在城市", value=str(values.get("current_city", "")))
        years = st.number_input(
            "工作年限", min_value=0.0, max_value=80.0, step=0.5,
            value=float(values.get("years_of_experience", 0)),
        )
        highest_education = st.text_input(
            "最高学历", value=str(values.get("highest_education", ""))
        )
        major = st.text_input("专业", value=str(values.get("major", "")))
        english_level = st.text_input(
            "英语水平", value=str(values.get("english_level", ""))
        )
        job_search_status = st.text_input(
            "当前求职状态", value=str(values.get("job_search_status", ""))
        )
        summary = st.text_area("个人概述", value=str(values.get("summary", "")))
        submitted = st.form_submit_button("保存基本信息")
    if submitted:
        payload = {
            "full_name": full_name,
            "phone": phone,
            "email": email,
            "current_city": current_city,
            "years_of_experience": years,
            "highest_education": highest_education,
            "major": major,
            "english_level": english_level,
            "job_search_status": job_search_status,
            "summary": summary,
        }
        try:
            if profile is None:
                repository.create_profile(payload)
            else:
                repository.update_profile(int(profile["id"]), payload)
            _rerun_success("基本信息已保存。")
        except ValidationError as exc:
            _show_error(exc)


def _render_preferences(repository: ProfileRepository, profile_id: int) -> None:
    st.subheader("职业偏好")
    values = repository.get_preferences(profile_id) or {}
    saved_roles = list(values.get("target_roles", []))
    saved_cities = list(values.get("target_cities", []))
    saved_directions = list(values.get("technical_direction_preference", []))
    work_schedule_options = _options_with_saved(
        WORK_SCHEDULE_OPTIONS, [str(values.get("work_schedule_preference", ""))]
    )
    office_mode_options = _options_with_saved(
        OFFICE_MODE_OPTIONS, [str(values.get("office_mode_preference", ""))]
    )
    with st.form("career-preferences-form"):
        target_roles = st.multiselect(
            "目标岗位",
            options=_options_with_saved(RECOMMENDED_TARGET_ROLES, saved_roles),
            default=saved_roles,
            accept_new_options=True,
            help="可选择多个推荐岗位，也可以直接输入自己的岗位名称。",
        )
        target_cities = st.multiselect(
            "目标城市",
            options=_options_with_saved(RECOMMENDED_TARGET_CITIES, saved_cities),
            default=saved_cities,
            accept_new_options=True,
            help="可多选、输入自定义城市，也可以选择“远程”。",
        )
        salary_min = st.number_input(
            "最低期望薪资", min_value=0.0, step=1000.0,
            value=float(values.get("expected_salary_min") or 0),
        )
        salary_max = st.number_input(
            "最高期望薪资", min_value=0.0, step=1000.0,
            value=float(values.get("expected_salary_max") or 0),
        )
        work_schedule = st.selectbox(
            "工作制偏好",
            work_schedule_options,
            index=work_schedule_options.index(
                str(values.get("work_schedule_preference", ""))
            ),
            format_func=lambda item: item or "请选择",
        )
        office_mode = st.selectbox(
            "办公方式偏好",
            office_mode_options,
            index=office_mode_options.index(
                str(values.get("office_mode_preference", ""))
            ),
            format_func=lambda item: item or "请选择",
        )
        company_type = st.text_input(
            "公司类型偏好", value=str(values.get("company_type_preference", ""))
        )
        accept_outsourcing = st.checkbox(
            "接受外包岗位", value=bool(values.get("accept_outsourcing", False))
        )
        accept_onsite = st.checkbox(
            "接受驻场", value=bool(values.get("accept_onsite", False))
        )
        accept_travel = st.checkbox(
            "接受出差", value=bool(values.get("accept_business_travel", False))
        )
        technical_directions = st.multiselect(
            "技术方向偏好",
            options=_options_with_saved(
                RECOMMENDED_TECHNICAL_DIRECTIONS, saved_directions
            ),
            default=saved_directions,
            accept_new_options=True,
            help="可选择多个建议方向，也可以直接输入自定义方向。",
        )
        notes = st.text_area("其他说明", value=str(values.get("notes", "")))
        submitted = st.form_submit_button("保存职业偏好")
    if submitted:
        try:
            repository.save_preferences(
                profile_id,
                {
                    "target_roles": target_roles,
                    "target_cities": target_cities,
                    "expected_salary_min": salary_min or None,
                    "expected_salary_max": salary_max or None,
                    "work_schedule_preference": work_schedule,
                    "office_mode_preference": office_mode,
                    "company_type_preference": company_type,
                    "accept_outsourcing": accept_outsourcing,
                    "accept_onsite": accept_onsite,
                    "accept_business_travel": accept_travel,
                    "technical_direction_preference": technical_directions,
                    "notes": notes,
                },
            )
            _rerun_success("职业偏好已保存。")
        except ValidationError as exc:
            _show_error(exc)


def _experience_form(
    repository: ProfileRepository,
    profile_id: int,
    *,
    values: dict[str, Any] | None = None,
) -> None:
    current = values or {}
    suffix = str(current.get("id", "new"))
    with st.form(f"experience-form-{suffix}"):
        company = st.text_input("公司名称", value=str(current.get("company_name", "")))
        position = st.text_input("职位", value=str(current.get("position", "")))
        start = st.text_input(
            "开始日期", value=str(current.get("start_date", "")), help="格式：YYYY-MM-DD"
        )
        is_current = st.checkbox("当前工作", value=bool(current.get("is_current", False)))
        end = st.text_input(
            "结束日期", value=str(current.get("end_date") or ""), help="当前工作可以留空。"
        )
        responsibilities = st.text_area(
            "主要职责", value=str(current.get("responsibilities", ""))
        )
        achievements = st.text_area("成果", value=str(current.get("achievements", "")))
        domains = st.text_input(
            "业务领域", value=", ".join(current.get("business_domains", [])),
            help="多个领域用逗号分隔。",
        )
        submitted = st.form_submit_button("保存工作经历")
    if submitted:
        try:
            repository.save_experience(
                profile_id,
                {
                    "company_name": company,
                    "position": position,
                    "start_date": start,
                    "end_date": end,
                    "is_current": is_current,
                    "responsibilities": responsibilities,
                    "achievements": achievements,
                    "business_domains": _split_values(domains),
                },
                experience_id=int(current["id"]) if current else None,
            )
            _rerun_success("工作经历已保存。")
        except ValidationError as exc:
            _show_error(exc)


def _render_experiences(repository: ProfileRepository, profile_id: int) -> None:
    st.subheader("新增工作经历")
    _experience_form(repository, profile_id)
    st.subheader("已有工作经历")
    records = repository.list_experiences(profile_id)
    if not records:
        st.info("暂无工作经历。")
    for record in records:
        with st.expander(f"{record['company_name']}｜{record['position']}"):
            _experience_form(repository, profile_id, values=record)
            if st.button("归档该工作经历", key=f"archive-experience-{record['id']}"):
                try:
                    repository.archive_experience(profile_id, int(record["id"]))
                    _rerun_success("工作经历已归档。")
                except ValidationError as exc:
                    _show_error(exc)


def _project_form(
    repository: ProfileRepository,
    profile_id: int,
    experiences: list[dict[str, Any]],
    *,
    values: dict[str, Any] | None = None,
) -> None:
    current = values or {}
    suffix = str(current.get("id", "new"))
    choices = [None, *[int(item["id"]) for item in experiences]]
    labels = {None: "不关联工作经历", **{
        int(item["id"]): f"{item['company_name']}｜{item['position']}" for item in experiences
    }}
    current_experience = current.get("experience_id")
    index = choices.index(int(current_experience)) if current_experience else 0
    with st.form(f"project-form-{suffix}"):
        name = st.text_input("项目名称", value=str(current.get("project_name", "")))
        experience_id = st.selectbox(
            "关联工作经历", choices, index=index, format_func=labels.get
        )
        role = st.text_input("项目角色", value=str(current.get("role_name", "")))
        start = st.text_input(
            "开始时间",
            value=str(current.get("start_date", "")),
            help="格式：YYYY-MM-DD",
        )
        end = st.text_input(
            "结束时间",
            value=str(current.get("end_date") or ""),
            help="格式：YYYY-MM-DD；仍在进行的项目可以留空。",
        )
        background = st.text_area(
            "项目介绍",
            value=str(current.get("project_background", "")),
            help="简要说明项目解决什么问题、服务哪些用户或业务。",
        )
        responsibilities = st.text_area(
            "负责内容",
            value=str(current.get("responsibilities", "")),
            help="说明本人实际负责的测试、开发、分析、交付或质量保障工作。",
        )
        saved_technologies = list(current.get("technologies", []))
        technologies = st.multiselect(
            "使用技术",
            options=_options_with_saved(RECOMMENDED_TECHNOLOGIES, saved_technologies),
            default=saved_technologies,
            accept_new_options=True,
            help="可多选，也可以直接输入自定义技术名称。",
        )
        with st.expander("更多信息（选填）"):
            achievements = st.text_area(
                "项目亮点或结果（选填）",
                value=str(current.get("achievements", "")),
                help="没有明确结果时可以留空。",
            )
        submitted = st.form_submit_button("保存项目经历")
    if submitted:
        try:
            repository.save_project(
                profile_id,
                {
                    "experience_id": experience_id,
                    "project_name": name,
                    "role_name": role,
                    "start_date": start,
                    "end_date": end,
                    "project_background": background,
                    "responsibilities": responsibilities,
                    "technologies": technologies,
                    "achievements": achievements,
                },
                project_id=int(current["id"]) if current else None,
            )
            _rerun_success("项目经历已保存。")
        except ValidationError as exc:
            _show_error(exc)


def _render_projects(repository: ProfileRepository, profile_id: int) -> None:
    experiences = repository.list_experiences(profile_id)
    st.subheader("新增项目经历")
    _project_form(repository, profile_id, experiences)
    st.subheader("已有项目经历")
    records = repository.list_projects(profile_id)
    if not records:
        st.info("暂无项目经历。")
    for record in records:
        with st.expander(f"{record['project_name']}｜{record['role_name'] or '未填写角色'}"):
            _project_form(repository, profile_id, experiences, values=record)
            if st.button("归档该项目经历", key=f"archive-project-{record['id']}"):
                try:
                    repository.archive_project(profile_id, int(record["id"]))
                    _rerun_success("项目经历已归档。")
                except ValidationError as exc:
                    _show_error(exc)


def _skill_form(
    repository: ProfileRepository,
    profile_id: int,
    experiences: list[dict[str, Any]],
    projects: list[dict[str, Any]],
    *,
    values: dict[str, Any] | None = None,
) -> None:
    current = values or {}
    suffix = str(current.get("id", "new"))
    evidence = (
        repository.list_skill_evidence(int(current["id"])) if current else []
    )
    real_relations = [
        item
        for item in evidence
        if item["evidence_type"] in {"work_experience", "project_experience"}
    ]
    primary_relation = next(
        (
            item
            for item in real_relations
            if item.get("usage_context") == "system:auto_skill_relation"
        ),
        real_relations[0] if real_relations else None,
    )
    current_relation: str | None = None
    if primary_relation is not None:
        if primary_relation.get("experience_id") is not None:
            current_relation = f"experience:{primary_relation['experience_id']}"
        elif primary_relation.get("project_id") is not None:
            current_relation = f"project:{primary_relation['project_id']}"

    relation_choices: list[str | None] = [None]
    relation_labels: dict[str | None, str] = {None: "暂不关联"}
    for item in experiences:
        choice = f"experience:{item['id']}"
        relation_choices.append(choice)
        archived = "（已归档）" if item.get("archived_at") else ""
        relation_labels[choice] = (
            f"工作经历：{item['company_name']}｜{item['position']}{archived}"
        )
    for item in projects:
        choice = f"project:{item['id']}"
        relation_choices.append(choice)
        archived = "（已归档）" if item.get("archived_at") else ""
        relation_labels[choice] = f"项目经历：{item['project_name']}{archived}"
    if current_relation not in relation_choices:
        current_relation = None

    level = int(current.get("proficiency_level", 1))
    level_options = [1, 2, 3, 4, 5]
    if current and level == 0:
        level_options.insert(0, 0)
    level_labels = {0: "尚未设置", **PROFICIENCY_LABELS}
    relation_key = f"skill-relation-{suffix}"
    resume_key = f"skill-resume-{suffix}"
    if st.session_state.get("_clear_skill_widget_state") == suffix:
        st.session_state.pop("_clear_skill_widget_state", None)
        st.session_state.pop(relation_key, None)
        st.session_state.pop(resume_key, None)
    if (
        relation_key not in st.session_state
        or st.session_state[relation_key] not in relation_choices
    ):
        st.session_state[relation_key] = current_relation
    if resume_key not in st.session_state:
        st.session_state[resume_key] = bool(current.get("resume_allowed", False))

    relation = st.selectbox(
        "关联项目或工作经历（选填）",
        relation_choices,
        format_func=relation_labels.get,
        help="选择后系统会自动记录关联关系，不需要另外填写说明。",
        key=relation_key,
        on_change=_default_resume_permission,
        args=(relation_key, resume_key),
    )
    with st.form(f"skill-form-{suffix}"):
        name = st.text_input("技能名称", value=str(current.get("skill_name", "")))
        category = st.text_input("技能分类", value=str(current.get("skill_category", "")))
        level = st.selectbox(
            "熟练程度",
            level_options,
            index=level_options.index(level),
            format_func=level_labels.get,
        )
        real_usage = st.checkbox(
            "是否在真实项目中使用过",
            value=bool(current.get("has_real_project_usage", False))
            or current_relation is not None,
        )
        resume_allowed = st.checkbox(
            "是否允许用于简历",
            help="只有学习或练习经历时建议关闭；仍可按实际情况手工开启。",
            key=resume_key,
        )
        notes = st.text_area("备注（选填）", value=str(current.get("notes", "")))
        submitted = st.form_submit_button("保存技能")
    if submitted:
        related_experience_id = None
        related_project_id = None
        if relation is not None:
            relation_type, relation_id = relation.split(":", maxsplit=1)
            if relation_type == "experience":
                related_experience_id = int(relation_id)
            else:
                related_project_id = int(relation_id)
        try:
            repository.save_skill(
                profile_id,
                {
                    "skill_name": name,
                    "skill_category": category,
                    "proficiency_level": level,
                    "has_real_project_usage": real_usage,
                    "related_experience_id": related_experience_id,
                    "related_project_id": related_project_id,
                    "resume_allowed": resume_allowed,
                    "notes": notes,
                },
                skill_id=int(current["id"]) if current else None,
            )
            st.session_state["_clear_skill_widget_state"] = suffix
            if resume_allowed and relation is None:
                _rerun_success("技能已保存。当前未关联真实经历，写入简历时请核对表述。")
            else:
                _rerun_success("技能已保存。")
        except (ValidationError, ValueError) as exc:
            _show_error(exc)


def _render_skills(repository: ProfileRepository, profile_id: int) -> None:
    experiences = repository.list_experiences(profile_id, include_archived=True)
    projects = repository.list_projects(profile_id, include_archived=True)
    st.subheader("新增技能")
    _skill_form(repository, profile_id, experiences, projects)
    skills = repository.list_skills(profile_id)
    st.subheader("已有技能")
    if not skills:
        st.info("暂无技能。")
    for skill in skills:
        evidence = repository.list_skill_evidence(int(skill["id"]))
        real_relations = [
            item
            for item in evidence
            if item["evidence_type"] in {"work_experience", "project_experience"}
        ]
        if real_relations:
            status = "已关联真实经历"
        elif skill["has_real_project_usage"] or any(
            item["evidence_type"] == "user_confirmation"
            and bool(item["user_confirmed"])
            for item in evidence
        ):
            status = "用户确认使用过"
        elif int(skill["proficiency_level"]) in {1, 2} or any(
            item["evidence_type"] == "learning_practice" for item in evidence
        ):
            status = "仅学习或练习"
        else:
            status = "尚未关联经历"
        level_label = PROFICIENCY_LABELS.get(
            int(skill["proficiency_level"]), "尚未设置"
        )
        with st.expander(
            f"{skill['skill_name']}｜{level_label}｜{status}"
        ):
            if real_relations:
                st.write("已关联的真实经历")
                for item in real_relations:
                    if item["evidence_type"] == "work_experience":
                        label = (
                            f"{item.get('company_name') or '工作经历'}"
                            f"｜{item.get('position') or '未填写职位'}"
                        )
                    else:
                        label = item.get("project_name") or "项目经历"
                    st.write(f"- {label}")
            elif status == "用户确认使用过":
                st.info("已确认在真实项目中使用过，但尚未关联具体经历。")
            elif status == "仅学习或练习":
                st.info("当前记录为学习或练习经历。")
            else:
                st.info("尚未关联具体经历。")
            if skill["resume_allowed"] and not real_relations:
                st.caption("当前允许用于简历，使用时请根据真实经历核对表述。")
            _skill_form(
                repository,
                profile_id,
                experiences,
                projects,
                values=skill,
            )
            if st.button("归档技能", key=f"archive-skill-{skill['id']}"):
                try:
                    repository.archive_skill(profile_id, int(skill["id"]))
                    _rerun_success("技能已归档。")
                except ValidationError as exc:
                    _show_error(exc)


def _render_source_documents(
    repository: ProfileRepository,
    service: SourceDocumentService,
    profile_id: int,
) -> None:
    st.subheader("上传原始材料")
    uploaded = st.file_uploader("选择文件", help="文件仅保存到本地，不解析正文。")
    document_type = st.selectbox(
        "文件类型", list(DOCUMENT_TYPE_LABELS), format_func=DOCUMENT_TYPE_LABELS.get
    )
    description = st.text_area("文件说明")
    if st.button("保存原始材料", disabled=uploaded is None):
        try:
            assert uploaded is not None
            service.upload(
                profile_id,
                original_filename=uploaded.name,
                content=uploaded.getvalue(),
                document_type=document_type,
                description=description,
            )
            _rerun_success("原始材料已保存并完成 SHA256 索引。")
        except DuplicateDocumentError as exc:
            st.warning(str(exc))
        except ValidationError as exc:
            _show_error(exc)

    st.subheader("原始材料记录")
    records = repository.list_source_documents(profile_id)
    if not records:
        st.info("暂无原始材料。")
    for record in records:
        archived = record["archived_at"] is not None
        with st.expander(
            f"{record['original_filename']}｜{DOCUMENT_TYPE_LABELS.get(record['document_type'])}"
            f"{'｜已归档' if archived else ''}"
        ):
            st.write(f"大小：{record['file_size']} 字节")
            st.write(f"上传时间：{record['uploaded_at']}")
            st.write(f"SHA256：{record['sha256']}")
            st.write(f"说明：{record['description'] or '无'}")
            if not archived and st.button("归档文件", key=f"archive-document-{record['id']}"):
                try:
                    service.archive(int(record["id"]))
                    _rerun_success("原始材料已归档，文件和引用关系保持不变。")
                except ValidationError as exc:
                    _show_error(exc)
            if st.button(
                "永久删除未引用文件",
                key=f"delete-document-{record['id']}",
                help="已被引用的材料不能永久删除。",
            ):
                try:
                    service.delete_unreferenced(int(record["id"]))
                    _rerun_success("未引用的原始材料已永久删除。")
                except DocumentReferencedError as exc:
                    st.warning(str(exc))
                except ValidationError as exc:
                    _show_error(exc)
