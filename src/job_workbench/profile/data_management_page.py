"""职业画像数据管理 Streamlit 页面。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from job_workbench.config import AppPaths
from job_workbench.profile.backup import (
    BackupError,
    ProfileDataManager,
)
from job_workbench.profile.data_transfer import (
    ProfileDataError,
    json_export_filename,
)


COUNT_LABELS = {
    "candidate_profiles": "基本信息",
    "career_preferences": "职业偏好",
    "experiences": "工作经历",
    "projects": "项目",
    "skills": "技能",
    "skill_evidence": "技能关联",
    "source_documents": "原始材料索引",
    "content_evidence_links": "内容关联",
}


def _set_result(message: str, *, success: bool = True) -> None:
    st.session_state["_data_management_result"] = {
        "message": message,
        "success": success,
    }


def _show_latest_result() -> None:
    result: dict[str, Any] | None = st.session_state.get(
        "_data_management_result"
    )
    if result is None:
        st.info("暂无数据管理操作记录。")
    elif result["success"]:
        st.success(result["message"])
    else:
        st.error(result["message"])


def _show_json_preview(preview: Any) -> None:
    st.write(f"文件版本：{preview.metadata['format_version']}")
    st.write(f"导出时间：{preview.metadata.get('exported_at', '未提供')}")
    columns = st.columns(4)
    visible_counts = (
        "candidate_profiles",
        "experiences",
        "projects",
        "skills",
        "skill_evidence",
        "source_documents",
    )
    for index, key in enumerate(visible_counts):
        columns[index % 4].metric(COUNT_LABELS[key], preview.record_counts[key])
    for warning in preview.warnings:
        st.warning(warning)
    for conflict in preview.conflicts:
        st.warning(conflict)
    if not preview.warnings and not preview.conflicts:
        st.success("格式校验通过，未发现明显冲突。")


def _format_backup(path: Path) -> str:
    size_mb = path.stat().st_size / (1024 * 1024)
    return f"{path.name}（{size_mb:.2f} MB）"


def render_data_management(paths: AppPaths) -> None:
    """渲染JSON迁移和ZIP完整备份恢复页面。"""
    manager = ProfileDataManager(paths)
    st.title("职业画像数据管理")
    st.caption(
        "JSON用于结构化职业画像迁移与合并；ZIP用于数据库和原始材料的完整备份与恢复。"
    )
    st.info("职业画像JSON不包含岗位库，完整迁移请使用ZIP备份。")

    st.subheader("最近一次操作结果")
    _show_latest_result()

    with st.expander("导出职业画像JSON", expanded=True):
        st.write("导出结构化职业画像和材料索引，不包含岗位库或原始文件内容。")
        if st.button("生成JSON导出", key="generate-profile-json"):
            try:
                st.session_state["_profile_export_bytes"] = (
                    manager.data_service.export_json_bytes()
                )
                st.session_state["_profile_export_name"] = json_export_filename()
                _set_result("职业画像JSON已生成，可使用下方按钮下载。")
            except ProfileDataError as exc:
                _set_result(str(exc), success=False)
        export_bytes = st.session_state.get("_profile_export_bytes")
        if export_bytes is not None:
            st.download_button(
                "下载职业画像JSON",
                data=export_bytes,
                file_name=st.session_state["_profile_export_name"],
                mime="application/json",
            )

    with st.expander("导入职业画像JSON"):
        uploaded_json = st.file_uploader(
            "选择JSON文件",
            type=("json",),
            key="profile-json-upload",
            help="文件只用于数据校验和导入，不会覆盖程序代码或配置。",
        )
        if uploaded_json is not None:
            content = uploaded_json.getvalue()
            try:
                preview = manager.preview_json(content)
                _show_json_preview(preview)
                mode = st.radio(
                    "导入模式",
                    ("merge", "replace"),
                    index=0,
                    format_func={
                        "merge": "合并：保留现有数据并识别重复项",
                        "replace": "替换：使用导入内容替换当前职业画像数据",
                    }.get,
                )
                confirmed = True
                if mode == "replace":
                    st.error("替换会覆盖当前结构化职业画像数据。操作前会自动创建完整ZIP备份。")
                    confirmed = st.checkbox(
                        "我已确认使用导入内容替换当前职业画像数据",
                        key="confirm-json-replace",
                    )
                if st.button(
                    "确认导入JSON",
                    disabled=not confirmed,
                    key="confirm-json-import",
                ):
                    managed = manager.import_json(content, mode=mode)
                    result = managed.result
                    _set_result(
                        "JSON导入完成："
                        f"新增 {result.added}，更新 {result.updated}，"
                        f"跳过 {result.skipped}，冲突 {result.conflicts}。"
                        f"操作前备份：{managed.automatic_backup_path.name}"
                    )
                    st.rerun()
            except ProfileDataError as exc:
                st.error(str(exc))

    with st.expander("创建完整ZIP备份", expanded=True):
        st.write("备份包含SQLite一致性副本、原始材料、职业画像JSON和校验清单。")
        if st.button("创建完整ZIP备份", key="create-workbench-backup"):
            try:
                result = manager.backup_service.create_backup()
                _set_result(
                    f"完整备份已创建并校验通过：{result.path.name}，"
                    f"大小 {result.size} 字节。"
                )
                st.rerun()
            except BackupError as exc:
                _set_result(str(exc), success=False)
                st.rerun()

    with st.expander("本地备份列表"):
        backups = manager.backup_service.list_backups()
        if not backups:
            st.info("暂无本地ZIP备份。")
        else:
            for path in backups:
                st.write(f"- {_format_backup(path)}")

    with st.expander("从ZIP备份恢复"):
        st.error("恢复会覆盖当前数据库和原始材料。确认前不会修改任何数据。")
        source_mode = st.radio(
            "备份来源",
            ("upload", "local"),
            format_func={"upload": "上传ZIP备份", "local": "选择本地备份"}.get,
        )
        backup_source: bytes | Path | None = None
        if source_mode == "upload":
            uploaded_zip = st.file_uploader(
                "选择ZIP备份",
                type=("zip",),
                key="profile-zip-upload",
            )
            if uploaded_zip is not None:
                backup_source = uploaded_zip.getvalue()
        else:
            backups = manager.backup_service.list_backups()
            if backups:
                backup_source = st.selectbox(
                    "本地备份",
                    backups,
                    format_func=_format_backup,
                )
            else:
                st.info("当前没有本地备份。")
        if backup_source is not None:
            try:
                preview = manager.backup_service.preview_backup(backup_source)
                st.write(f"备份版本：{preview.manifest['backup_format_version']}")
                st.write(f"创建时间：{preview.created_at}")
                st.write(f"文件数量：{preview.file_count}")
                st.write(
                    "包含原始材料："
                    + ("是" if preview.contains_source_files else "否")
                )
                st.success("清单、路径和SHA256校验通过。")
                confirmed = st.checkbox(
                    "我已确认使用该ZIP覆盖当前数据库和原始材料",
                    key="confirm-zip-restore",
                )
                if st.button(
                    "确认恢复ZIP备份",
                    disabled=not confirmed,
                    key="confirm-zip-restore-button",
                ):
                    result = manager.backup_service.restore_backup(backup_source)
                    _set_result(
                        f"ZIP恢复成功，共恢复 {result.restored_file_count} 个文件；"
                        f"操作前备份：{result.automatic_backup_path.name}。"
                    )
                    st.rerun()
            except BackupError as exc:
                st.error(str(exc))
