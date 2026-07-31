"""项目路径与基础配置的集中管理。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class AppPaths:
    """按项目根目录解析的全部本地路径。"""

    project_root: Path
    data_dir: Path
    database_dir: Path
    database_path: Path
    logs_dir: Path
    source_files_dir: Path
    generated_dir: Path
    backups_dir: Path
    temp_dir: Path

    @property
    def required_directories(self) -> tuple[Path, ...]:
        """返回启动时必须存在的个人数据目录。"""
        return (
            self.database_dir,
            self.source_files_dir / "resumes",
            self.source_files_dir / "job_descriptions",
            self.source_files_dir / "project_materials",
            self.generated_dir / "resumes",
            self.generated_dir / "training_packs",
            self.generated_dir / "introductions",
            self.generated_dir / "interview_reports",
            self.backups_dir,
            self.temp_dir,
            self.logs_dir,
        )


def get_paths(
    *, project_root: Path | None = None, environ: Mapping[str, str] | None = None
) -> AppPaths:
    """读取环境变量并生成路径；相对数据目录始终相对于项目根目录。"""
    if environ is None:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        environ = os.environ

    root = (project_root or PROJECT_ROOT).resolve()
    if not root.is_dir():
        raise ValueError(f"项目根目录不存在或不是目录：{root}")

    raw_data_dir = environ.get("JOB_WORKBENCH_DATA_DIR", "user_data").strip()
    if not raw_data_dir:
        raise ValueError("JOB_WORKBENCH_DATA_DIR 不能为空。")
    data_dir = Path(raw_data_dir)
    if not data_dir.is_absolute():
        data_dir = root / data_dir
    data_dir = data_dir.resolve()
    if data_dir.exists() and not data_dir.is_dir():
        raise ValueError(f"数据目录不是目录：{data_dir}")

    database_dir = data_dir / "database"
    return AppPaths(
        project_root=root,
        data_dir=data_dir,
        database_dir=database_dir,
        database_path=database_dir / "job_workbench.db",
        logs_dir=data_dir / "logs",
        source_files_dir=data_dir / "source_files",
        generated_dir=data_dir / "generated",
        backups_dir=data_dir / "backups",
        temp_dir=data_dir / "temp",
    )


def initialize_data_directories(paths: AppPaths) -> None:
    """幂等创建个人数据目录；不创建任何业务数据。"""
    for directory in paths.required_directories:
        directory.mkdir(parents=True, exist_ok=True)
