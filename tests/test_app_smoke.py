from pathlib import Path

from streamlit.testing.v1 import AppTest

from job_workbench.database import initialize_database
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobService
from job_workbench.profile.repository import ProfileRepository
from tests.test_job_repository import _job_values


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
    import job_workbench.jobs.file_service as job_file_service
    import job_workbench.jobs.page as job_page
    import job_workbench.jobs.repository as job_repository
    import job_workbench.jobs.service as job_service
    import job_workbench.jobs.structuring_repository as structuring_repository
    import job_workbench.jobs.structuring_service as structuring_service

    assert callable(app.main)
    assert callable(config.get_paths)
    assert callable(database.initialize_database)
    assert callable(profile_page.render_profile_module)
    assert callable(data_management_page.render_data_management)
    assert data_transfer.ProfileDataService
    assert backup.WorkbenchBackupService
    assert repository.ProfileRepository
    assert file_storage.SourceDocumentService
    assert job_repository.JobRepository
    assert job_service.JobService
    assert job_file_service.JobAttachmentService
    assert callable(job_page.render_job_library)
    assert structuring_repository.JobStructureRepository
    assert structuring_service.JobStructuringService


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


def test_job_library_page_loads(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JOB_WORKBENCH_DATA_DIR", str(tmp_path / "job_library"))
    app_path = Path(__file__).parents[1] / "src" / "job_workbench" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=10)
    app.run()
    app.sidebar.radio[0].set_value("岗位库").run()
    assert not app.exception
    assert any(item.value == "岗位库与JD管理" for item in app.title)
    assert len(app.tabs) == 5


def test_home_page_shows_active_job_card(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "active_job_data"
    database_path = data_dir / "database" / "job_workbench.db"
    initialize_database(database_path)
    repository = JobRepository(database_path)
    family_id = int(repository.list_role_families()[0]["id"])
    job = JobService(repository).create_job(_job_values(family_id)).job
    JobService(repository).activate_job(int(job["id"]))
    monkeypatch.setenv("JOB_WORKBENCH_DATA_DIR", str(data_dir))
    app_path = Path(__file__).parents[1] / "src" / "job_workbench" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=10)
    app.run()
    assert not app.exception
    assert any(item.value == "JD001" for item in app.metric)


def test_job_structuring_tab_loads_with_existing_job(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir = tmp_path / "job_structuring_data"
    database_path = data_dir / "database" / "job_workbench.db"
    initialize_database(database_path)
    repository = JobRepository(database_path)
    family_id = int(repository.list_role_families()[0]["id"])
    JobService(repository).create_job(_job_values(family_id))
    monkeypatch.setenv("JOB_WORKBENCH_DATA_DIR", str(data_dir))
    app_path = Path(__file__).parents[1] / "src" / "job_workbench" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=30)
    app.run()
    app.sidebar.radio[0].set_value("岗位库").run()
    assert not app.exception
    assert any(item.value == "JD结构化管理" for item in app.subheader)
    assert any(item.label == "选择岗位进行结构化" for item in app.selectbox)
