"""SQLite 连接与基础元数据初始化。"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def connect(database_path: Path) -> sqlite3.Connection:
    """创建带 Row 行工厂的 SQLite 连接，并确保父目录已存在。"""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection = sqlite3.connect(database_path)
    except sqlite3.Error as exc:
        raise RuntimeError(f"无法连接 SQLite 数据库：{database_path}") from exc
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def database_connection(database_path: Path) -> Iterator[sqlite3.Connection]:
    """提供事务提交、异常回滚和连接关闭的上下文管理器。"""
    connection = connect(database_path)
    try:
        yield connection
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(database_path: Path) -> None:
    """幂等初始化验证用元数据表，不创建任何业务表。"""
    with database_connection(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
