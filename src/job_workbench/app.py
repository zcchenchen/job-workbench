"""Streamlit 首页入口。"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from job_workbench.config import AppPaths, get_paths, initialize_data_directories
from job_workbench.database import initialize_database
from job_workbench.jobs.page import render_active_job_card, render_job_library
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobService
from job_workbench.logging_config import configure_logging
from job_workbench.matching.page import render_matching_page
from job_workbench.profile.data_management_page import render_data_management
from job_workbench.profile.page import render_profile_module


def prepare_application() -> AppPaths:
    """初始化本地目录、日志和 SQLite 数据库，供启动时调用。"""
    paths = get_paths()
    initialize_data_directories(paths)
    logger = configure_logging(paths.logs_dir, os.getenv("JOB_WORKBENCH_LOG_LEVEL", "INFO"))
    initialize_database(paths.database_path)
    logger.info("项目基础环境已初始化")
    return paths


def _status_text(path: Path) -> str:
    return "可用" if path.exists() else "未初始化"


def _render_home(paths: AppPaths) -> None:
    """渲染工作台首页。"""
    st.title("智能职业机会与求职工作台")
    st.success("当前状态：职业画像、本地数据管理、岗位库、JD结构化和岗位匹配已启用")
    st.write("当前阶段：第四阶段 C")
    st.subheader("本地状态")
    st.write(f"数据目录状态：{_status_text(paths.data_dir)}")
    st.write(f"SQLite数据库状态：{_status_text(paths.database_path)}")
    st.subheader("业务模块")
    st.write("- 职业画像：当前可用")
    st.write("- 数据管理：当前可用")
    st.write("- 岗位库与人工JD结构化：当前可用")
    st.write("- 岗位匹配与证据映射：当前可用")
    render_active_job_card(JobService(JobRepository(paths.database_path)))
    for module in ("机会发现", "简历工作台", "面试训练", "能力补强", "投递跟踪"):
        st.write(f"- {module}：尚未实现")


def main() -> None:
    """渲染首页及当前已启用的业务模块。"""
    st.set_page_config(page_title="智能职业机会与求职工作台", page_icon="🧰")
    paths = prepare_application()
    page = st.sidebar.radio(
        "导航", ("首页", "职业画像", "岗位库", "岗位匹配", "数据管理")
    )
    if page == "职业画像":
        render_profile_module(paths)
    elif page == "岗位库":
        render_job_library(paths)
    elif page == "岗位匹配":
        render_matching_page(paths)
    elif page == "数据管理":
        render_data_management(paths)
    else:
        _render_home(paths)


if __name__ == "__main__":
    main()
