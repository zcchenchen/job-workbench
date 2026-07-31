"""Streamlit 首页入口。"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from job_workbench.config import AppPaths, get_paths, initialize_data_directories
from job_workbench.database import initialize_database
from job_workbench.logging_config import configure_logging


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


def main() -> None:
    """渲染仅展示基础状态的首页。"""
    st.set_page_config(page_title="智能职业机会与求职工作台", page_icon="🧰")
    paths = prepare_application()
    st.title("智能职业机会与求职工作台")
    st.success("当前状态：项目基础环境已初始化")
    st.write("当前阶段：V1基础骨架")
    st.subheader("本地状态")
    st.write(f"数据目录状态：{_status_text(paths.data_dir)}")
    st.write(f"SQLite数据库状态：{_status_text(paths.database_path)}")
    st.subheader("后续计划模块")
    for module in (
        "职业画像",
        "机会发现",
        "岗位库",
        "岗位匹配",
        "简历工作台",
        "面试训练",
        "能力补强",
        "投递跟踪",
    ):
        st.write(f"- {module}")


if __name__ == "__main__":
    main()
