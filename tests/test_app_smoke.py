from pathlib import Path

from streamlit.testing.v1 import AppTest

from job_workbench.database import initialize_database
from job_workbench.profile.repository import ProfileRepository


def test_core_modules_can_be_imported() -> None:
    import job_workbench.app as app
    import job_workbench.config as config
    import job_workbench.database as database
    import job_workbench.profile.backup as backup
    import job_workbench.profile.data_management_page as data_management_page
    import job_workbench.profile.data_transfer as data_transfer
    import job_workbench.profile.file_storage as file_storage
    import job_workbench.profile.page as profile_page
    import job_workbench.profile.repository as repository

    assert callable(app.main)
    assert callable(config.get_paths)
    assert callable(database.initialize_database)
    assert callable(profile_page.render_profile_module)
    assert callable(data_management_page.render_data_management)
    assert data_transfer.ProfileDataService
    assert backup.WorkbenchBackupService
    assert repository.ProfileRepository
    assert file_storage.SourceDocumentService


def test_streamlit_home_and_profile_module_load(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("JOB_WORKBENCH_DATA_DIR", str(tmp_path / "app_data"))
    app_path = Path(__file__).parents[1] / "src" / "job_workbench" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=10)
    app.run()
    assert not app.exception
    app.sidebar.radio[0].set_value("职业画像").run()
    assert not app.exception
    assert any(item.value == "职业画像与基础资料库" for item in app.title)


def test_profile_tabs_load_with_existing_profile(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir = tmp_path / "existing_profile_data"
    database_path = data_dir / "database" / "job_workbench.db"
    initialize_database(database_path)
    ProfileRepository(database_path).create_profile(
        {"full_name": "页面测试", "email": "page@example.com", "years_of_experience": 1}
    )
    monkeypatch.setenv("JOB_WORKBENCH_DATA_DIR", str(data_dir))
    app_path = Path(__file__).parents[1] / "src" / "job_workbench" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=10)
    app.run()
    app.sidebar.radio[0].set_value("职业画像").run()
    assert not app.exception
    assert len(app.tabs) == 7


def test_data_management_page_loads(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("JOB_WORKBENCH_DATA_DIR", str(tmp_path / "data_management"))
    app_path = Path(__file__).parents[1] / "src" / "job_workbench" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=10)
    app.run()
    app.sidebar.radio[0].set_value("数据管理").run()
    assert not app.exception
    assert any(item.value == "职业画像数据管理" for item in app.title)
