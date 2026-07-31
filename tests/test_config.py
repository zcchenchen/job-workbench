import re
from pathlib import Path

from job_workbench.config import get_paths, initialize_data_directories


def test_default_data_dir_is_under_project_root(tmp_path: Path) -> None:
    paths = get_paths(project_root=tmp_path, environ={})
    assert paths.project_root == tmp_path.resolve()
    assert paths.data_dir == tmp_path / "user_data"


def test_config_source_has_no_hardcoded_machine_path() -> None:
    config_source = Path(__file__).parents[1] / "src" / "job_workbench" / "config.py"
    source_text = config_source.read_text(encoding="utf-8")
    assert re.search(r"[A-Za-z]:[\\/]", source_text) is None


def test_environment_variable_overrides_data_dir(tmp_path: Path) -> None:
    paths = get_paths(project_root=tmp_path, environ={"JOB_WORKBENCH_DATA_DIR": "portable_data"})
    assert paths.data_dir == tmp_path / "portable_data"


def test_initialize_creates_all_required_directories(tmp_path: Path) -> None:
    paths = get_paths(project_root=tmp_path, environ={})
    initialize_data_directories(paths)
    assert all(directory.is_dir() for directory in paths.required_directories)
