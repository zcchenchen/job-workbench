"""基于 sqlite3 的轻量数据库迁移。"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

MIGRATION_PATTERN = re.compile(r"^(?P<version>\d+)_(?P<name>[a-z0-9_]+)\.sql$")


class MigrationError(RuntimeError):
    """迁移执行或校验失败。"""


class MigrationChecksumError(MigrationError):
    """已经执行的迁移文件发生变化。"""


@dataclass(frozen=True)
class Migration:
    """一个按版本排序的 SQL 迁移文件。"""

    version: int
    name: str
    path: Path
    checksum: str
    sql: str


def default_migrations_dir() -> Path:
    """返回随包分发的迁移目录。"""
    return Path(__file__).resolve().parent / "migrations"


def _load_migrations(migrations_dir: Path) -> list[Migration]:
    if not migrations_dir.is_dir():
        raise MigrationError(f"迁移目录不存在：{migrations_dir}")

    migrations: list[Migration] = []
    seen_versions: set[int] = set()
    for path in sorted(migrations_dir.glob("*.sql")):
        match = MIGRATION_PATTERN.fullmatch(path.name)
        if match is None:
            raise MigrationError(f"迁移文件名不符合规范：{path.name}")
        version = int(match.group("version"))
        if version in seen_versions:
            raise MigrationError(f"迁移版本重复：{version}")
        seen_versions.add(version)
        raw = path.read_bytes()
        # Git 在不同平台可能转换换行符；校验迁移语义内容时统一为 LF。
        sql = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        migrations.append(
            Migration(
                version=version,
                name=match.group("name"),
                path=path,
                checksum=hashlib.sha256(sql.encode("utf-8")).hexdigest(),
                sql=sql,
            )
        )
    return sorted(migrations, key=lambda item: item.version)


def _iter_statements(sql: str) -> list[str]:
    """使用 sqlite3 自身的完整语句判断拆分迁移，便于事务回滚。"""
    statements: list[str] = []
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                statements.append(statement)
            buffer = ""
    if buffer.strip():
        raise MigrationError("迁移文件末尾存在不完整的 SQL 语句。")
    return statements


def _ensure_migration_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.commit()


def apply_migrations(database_path: Path, migrations_dir: Path | None = None) -> list[int]:
    """按版本执行迁移，并返回本次新执行的版本号。"""
    directory = migrations_dir or default_migrations_dir()
    migrations = _load_migrations(directory)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    applied_now: list[int] = []
    try:
        _ensure_migration_table(connection)
        applied = {
            row["version"]: row
            for row in connection.execute(
                "SELECT version, name, checksum FROM schema_migrations"
            ).fetchall()
        }
        for migration in migrations:
            previous = applied.get(migration.version)
            if previous is not None:
                if (
                    previous["name"] != migration.name
                    or previous["checksum"] != migration.checksum
                ):
                    raise MigrationChecksumError(
                        f"已执行迁移 {migration.version:03d}_{migration.name} 的内容发生变化。"
                    )
                continue

            try:
                connection.execute("BEGIN IMMEDIATE")
                for statement in _iter_statements(migration.sql):
                    connection.execute(statement)
                connection.execute(
                    """
                    INSERT INTO schema_migrations(version, name, checksum)
                    VALUES (?, ?, ?)
                    """,
                    (migration.version, migration.name, migration.checksum),
                )
                connection.commit()
                applied_now.append(migration.version)
            except (sqlite3.Error, MigrationError) as exc:
                connection.rollback()
                if isinstance(exc, MigrationError):
                    raise
                raise MigrationError(
                    f"迁移 {migration.version:03d}_{migration.name} 执行失败。"
                ) from exc
    finally:
        connection.close()
    return applied_now
