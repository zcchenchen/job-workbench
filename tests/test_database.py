import sqlite3
from pathlib import Path

from job_workbench.database import connect, database_connection, initialize_database


def test_sqlite_database_is_created_and_usable_in_temp_directory(tmp_path: Path) -> None:
    database_path = tmp_path / "database" / "test.db"
    initialize_database(database_path)
    initialize_database(database_path)
    with database_connection(database_path) as connection:
        assert isinstance(connection.execute("SELECT 1").fetchone(), sqlite3.Row)
        tables = connection.execute("SELECT name FROM sqlite_master WHERE name = 'app_metadata'").fetchall()
        assert len(tables) == 1
    assert database_path.is_file()


def test_connection_is_closed_after_context_manager(tmp_path: Path) -> None:
    database_path = tmp_path / "closed.db"
    with database_connection(database_path) as connection:
        connection.execute("SELECT 1")
    try:
        connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        pass
    else:
        raise AssertionError("连接应在上下文退出后关闭")


def test_connect_uses_row_factory(tmp_path: Path) -> None:
    connection = connect(tmp_path / "rows.db")
    try:
        assert connection.row_factory is sqlite3.Row
    finally:
        connection.close()
