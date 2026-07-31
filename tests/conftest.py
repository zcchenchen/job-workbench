from pathlib import Path

import pytest

from job_workbench.database import initialize_database
from job_workbench.profile.repository import ProfileRepository


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    path = tmp_path / "database" / "profile.db"
    initialize_database(path)
    return path


@pytest.fixture
def repository(database_path: Path) -> ProfileRepository:
    return ProfileRepository(database_path)


@pytest.fixture
def profile_id(repository: ProfileRepository) -> int:
    return repository.create_profile(
        {
            "full_name": "示例用户",
            "phone": "+86 138 0000 0000",
            "email": "user@example.com",
            "current_city": "上海",
            "years_of_experience": 5,
            "highest_education": "本科",
            "major": "计算机",
            "english_level": "可工作沟通",
            "job_search_status": "在看机会",
            "summary": "仅用于临时数据库测试。",
        }
    )
