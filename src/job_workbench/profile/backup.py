"""工作台完整 ZIP 备份、校验与安全恢复。"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, BinaryIO

from job_workbench import __version__
from job_workbench.config import AppPaths
from job_workbench.database import initialize_database
from job_workbench.profile.data_transfer import (
    ImportPreview,
    ImportResult,
    ProfileDataError,
    ProfileDataService,
    json_export_filename,
    timestamp_for_filename,
    utc_now_text,
)


BACKUP_FORMAT_VERSION = "1.0"
MANIFEST_NAME = "backup_manifest.json"
DATABASE_ARCHIVE_PATH = "database/job_workbench.db"
MAX_ARCHIVE_FILES = 10_000
MAX_UNCOMPRESSED_BYTES = 4 * 1024 * 1024 * 1024


class BackupError(ProfileDataError):
    """备份创建、校验或恢复失败。"""


class BackupSecurityError(BackupError):
    """备份包含不安全路径或归档成员。"""


class BackupIntegrityError(BackupError):
    """备份清单或文件校验失败。"""


@dataclass(frozen=True)
class BackupPreview:
    """ZIP恢复前预览。"""

    created_at: str
    application_version: str
    file_count: int
    contains_source_files: bool
    database_sha256: str
    archive_size: int
    manifest: dict[str, Any]


@dataclass(frozen=True)
class BackupResult:
    """完整备份创建结果。"""

    path: Path
    size: int
    verified: bool
    manifest: dict[str, Any]


@dataclass(frozen=True)
class ManagedImportResult:
    """带操作前自动备份的 JSON 导入结果。"""

    result: ImportResult
    automatic_backup_path: Path


@dataclass(frozen=True)
class RestoreResult:
    """ZIP恢复结果。"""

    restored_file_count: int
    automatic_backup_path: Path
    database_integrity: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_stream(handle: BinaryIO) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _safe_archive_path(value: str) -> str:
    if not value or "\x00" in value or "\\" in value or ":" in value:
        raise BackupSecurityError("ZIP中包含无效或不安全的路径。")
    posix = PurePosixPath(value)
    windows = PureWindowsPath(value)
    if (
        posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or ".." in posix.parts
        or any(part in {"", "."} for part in posix.parts)
        or any(_is_windows_reserved_part(part) for part in posix.parts)
    ):
        raise BackupSecurityError("ZIP中包含绝对路径或路径穿越。")
    return posix.as_posix()


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _is_windows_reserved_part(value: str) -> bool:
    normalized = value.rstrip(" .")
    stem = normalized.split(".", maxsplit=1)[0].upper()
    return (
        normalized != value
        or stem in {"CON", "PRN", "AUX", "NUL"}
        or stem in {f"COM{number}" for number in range(1, 10)}
        or stem in {f"LPT{number}" for number in range(1, 10)}
    )


class WorkbenchBackupService:
    """只备份白名单数据，并以校验清单保护恢复流程。"""

    def __init__(
        self, paths: AppPaths, data_service: ProfileDataService | None = None
    ) -> None:
        self.paths = paths
        self.data_service = data_service or ProfileDataService(paths.database_path)
        for path in (
            paths.database_path,
            paths.source_files_dir,
            paths.backups_dir,
            paths.temp_dir,
        ):
            if not _is_under(path, paths.data_dir):
                raise ValueError("数据库、附件、备份和临时目录必须位于数据目录内。")
        paths.backups_dir.mkdir(parents=True, exist_ok=True)
        paths.temp_dir.mkdir(parents=True, exist_ok=True)

    def create_backup(
        self, *, filename_prefix: str = "CareerWorkbench_Backup"
    ) -> BackupResult:
        if not filename_prefix.replace("_", "").isalnum():
            raise BackupError("备份文件名前缀无效。")
        final_path = self._available_backup_path(filename_prefix)
        partial_path = final_path.with_name(f".{final_path.name}.{uuid.uuid4().hex}.partial")
        try:
            with tempfile.TemporaryDirectory(
                prefix="backup-build-", dir=self.paths.temp_dir
            ) as temporary:
                staging = Path(temporary)
                database_copy = staging / DATABASE_ARCHIVE_PATH
                database_copy.parent.mkdir(parents=True, exist_ok=True)
                self._sqlite_backup(database_copy)

                profile_directory = staging / "profile"
                profile_directory.mkdir(parents=True, exist_ok=True)
                profile_json = profile_directory / json_export_filename()
                profile_json.write_bytes(
                    self.data_service.export_json_bytes(allow_empty=True)
                )

                payload_files: list[tuple[Path, str]] = [
                    (database_copy, DATABASE_ARCHIVE_PATH),
                    (profile_json, f"profile/{profile_json.name}"),
                ]
                if self.paths.source_files_dir.is_dir():
                    for source in sorted(self.paths.source_files_dir.rglob("*")):
                        if not source.is_file():
                            continue
                        resolved = source.resolve()
                        if not _is_under(resolved, self.paths.source_files_dir):
                            raise BackupSecurityError(
                                "原始材料目录包含指向目录外的文件。"
                            )
                        relative = source.relative_to(
                            self.paths.source_files_dir
                        ).as_posix()
                        archive_path = _safe_archive_path(f"source_files/{relative}")
                        payload_files.append((source, archive_path))

                entries = [
                    {
                        "relative_path": archive_path,
                        "size": source.stat().st_size,
                        "sha256": _sha256_file(source),
                    }
                    for source, archive_path in payload_files
                ]
                manifest = {
                    "backup_format_version": BACKUP_FORMAT_VERSION,
                    "created_at": utc_now_text(),
                    "application_version": __version__,
                    "database_filename": DATABASE_ARCHIVE_PATH,
                    "database_sha256": _sha256_file(database_copy),
                    "file_count": len(entries),
                    "files": entries,
                    "contains_source_files": any(
                        item["relative_path"].startswith("source_files/")
                        for item in entries
                    ),
                }
                with zipfile.ZipFile(
                    partial_path,
                    "w",
                    compression=zipfile.ZIP_DEFLATED,
                    compresslevel=6,
                ) as archive:
                    for source, archive_path in payload_files:
                        archive.write(source, arcname=archive_path)
                    archive.writestr(
                        MANIFEST_NAME,
                        json.dumps(
                            manifest, ensure_ascii=False, indent=2, sort_keys=True
                        ).encode("utf-8"),
                    )
            preview = self.preview_backup(partial_path)
            os.replace(partial_path, final_path)
            return BackupResult(
                path=final_path,
                size=final_path.stat().st_size,
                verified=True,
                manifest=preview.manifest,
            )
        except Exception as exc:
            partial_path.unlink(missing_ok=True)
            if isinstance(exc, BackupError):
                raise
            raise BackupError("完整ZIP备份创建失败，未保留不完整文件。") from exc

    def preview_backup(self, source: bytes | Path) -> BackupPreview:
        try:
            archive_size = (
                len(source) if isinstance(source, bytes) else source.stat().st_size
            )
            with self._open_archive(source) as archive:
                manifest = self._validate_archive(archive)
        except zipfile.BadZipFile as exc:
            raise BackupIntegrityError("ZIP备份已损坏或不是有效压缩文件。") from exc
        except OSError as exc:
            raise BackupError("无法读取ZIP备份文件。") from exc
        return BackupPreview(
            created_at=str(manifest["created_at"]),
            application_version=str(manifest["application_version"]),
            file_count=int(manifest["file_count"]),
            contains_source_files=bool(manifest["contains_source_files"]),
            database_sha256=str(manifest["database_sha256"]),
            archive_size=archive_size,
            manifest=manifest,
        )

    def list_backups(self) -> list[Path]:
        return sorted(
            (
                path
                for path in self.paths.backups_dir.glob("*.zip")
                if path.is_file()
            ),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )

    def restore_backup(self, source: bytes | Path) -> RestoreResult:
        try:
            return self._restore_backup(source)
        except BackupError:
            raise
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise BackupError("ZIP恢复失败，当前数据未被替换。") from exc

    def _restore_backup(self, source: bytes | Path) -> RestoreResult:
        preview = self.preview_backup(source)
        automatic_backup = self.create_backup(
            filename_prefix="CareerWorkbench_AutoBeforeRestore"
        )
        with tempfile.TemporaryDirectory(
            prefix="backup-restore-", dir=self.paths.temp_dir
        ) as temporary:
            staging = Path(temporary) / "extracted"
            staging.mkdir()
            try:
                with self._open_archive(source) as archive:
                    self._extract_validated(archive, preview.manifest, staging)
            except zipfile.BadZipFile as exc:
                raise BackupIntegrityError("ZIP备份在恢复时无法读取。") from exc
            staged_database = staging / DATABASE_ARCHIVE_PATH
            staged_source_files = staging / "source_files"
            staged_source_files.mkdir(exist_ok=True)
            self._validate_database(staged_database)
            self._replace_current_data(staged_database, staged_source_files)
        self._validate_database(self.paths.database_path)
        return RestoreResult(
            restored_file_count=preview.file_count,
            automatic_backup_path=automatic_backup.path,
            database_integrity="ok",
        )

    def _sqlite_backup(self, destination: Path) -> None:
        if not self.paths.database_path.is_file():
            initialize_database(self.paths.database_path)
        source_connection = sqlite3.connect(self.paths.database_path)
        destination_connection = sqlite3.connect(destination)
        try:
            source_connection.backup(destination_connection)
            destination_connection.commit()
        except sqlite3.Error as exc:
            raise BackupError("SQLite一致性备份失败。") from exc
        finally:
            destination_connection.close()
            source_connection.close()
        self._validate_database(destination)

    def _validate_database(self, database_path: Path) -> None:
        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(database_path)
            result = connection.execute("PRAGMA integrity_check").fetchone()
        except sqlite3.Error as exc:
            raise BackupIntegrityError("备份中的SQLite数据库无法连接。") from exc
        finally:
            if connection is not None:
                connection.close()
        if result is None or result[0] != "ok":
            raise BackupIntegrityError("备份中的SQLite数据库完整性检查失败。")
        initialize_database(database_path)

    def _validate_archive(self, archive: zipfile.ZipFile) -> dict[str, Any]:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_ARCHIVE_FILES:
            raise BackupSecurityError("ZIP文件数量超过安全限制。")
        if sum(info.file_size for info in infos) > MAX_UNCOMPRESSED_BYTES:
            raise BackupSecurityError("ZIP解压后大小超过安全限制。")
        names: list[str] = []
        info_by_name: dict[str, zipfile.ZipInfo] = {}
        casefold_names: set[str] = set()
        for info in infos:
            name = _safe_archive_path(info.filename)
            normalized_name = name.casefold()
            if name in info_by_name or normalized_name in casefold_names:
                raise BackupSecurityError("ZIP中存在重复路径。")
            file_type = (info.external_attr >> 16) & 0o170000
            if file_type == 0o120000:
                raise BackupSecurityError("ZIP中不允许包含符号链接。")
            parts = PurePosixPath(name).parts
            allowed = (
                name in {MANIFEST_NAME, DATABASE_ARCHIVE_PATH}
                or (
                    len(parts) == 2
                    and parts[0] == "profile"
                    and parts[1].startswith("career_profile_")
                    and parts[1].endswith(".json")
                )
                or (len(parts) >= 2 and parts[0] == "source_files")
            )
            if not allowed:
                raise BackupSecurityError("ZIP包含不允许恢复的文件类型或目录。")
            names.append(name)
            info_by_name[name] = info
            casefold_names.add(normalized_name)
        if MANIFEST_NAME not in info_by_name:
            raise BackupIntegrityError("ZIP缺少backup_manifest.json。")
        try:
            manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupIntegrityError("备份清单格式无效。") from exc
        if not isinstance(manifest, dict):
            raise BackupIntegrityError("备份清单必须是JSON对象。")
        if manifest.get("backup_format_version") != BACKUP_FORMAT_VERSION:
            raise BackupIntegrityError("备份格式版本不受支持。")
        if manifest.get("database_filename") != DATABASE_ARCHIVE_PATH:
            raise BackupIntegrityError("备份数据库路径无效。")
        files = manifest.get("files")
        if not isinstance(files, list) or not all(
            isinstance(item, dict) for item in files
        ):
            raise BackupIntegrityError("备份文件清单无效。")
        if manifest.get("file_count") != len(files):
            raise BackupIntegrityError("备份文件数量与清单不一致。")
        expected_names: set[str] = set()
        expected_casefold_names: set[str] = set()
        for item in files:
            relative_path = _safe_archive_path(str(item.get("relative_path", "")))
            normalized_name = relative_path.casefold()
            if (
                relative_path in expected_names
                or normalized_name in expected_casefold_names
            ):
                raise BackupIntegrityError("备份清单包含重复文件。")
            expected_names.add(relative_path)
            expected_casefold_names.add(normalized_name)
            info = info_by_name.get(relative_path)
            if info is None or info.file_size != item.get("size"):
                raise BackupIntegrityError("备份文件大小或路径与清单不一致。")
            with archive.open(info, "r") as handle:
                digest = _sha256_stream(handle)
            if digest != item.get("sha256"):
                raise BackupIntegrityError("备份文件SHA256校验失败。")
        if set(names) != {*expected_names, MANIFEST_NAME}:
            raise BackupIntegrityError("ZIP包含清单之外的文件。")
        database_entry = next(
            (
                item
                for item in files
                if item["relative_path"] == DATABASE_ARCHIVE_PATH
            ),
            None,
        )
        if (
            database_entry is None
            or database_entry["sha256"] != manifest.get("database_sha256")
        ):
            raise BackupIntegrityError("数据库SHA256与备份清单不一致。")
        contains_sources = any(
            name.startswith("source_files/") for name in expected_names
        )
        if bool(manifest.get("contains_source_files")) != contains_sources:
            raise BackupIntegrityError("原始材料包含状态与清单不一致。")
        return manifest

    def _extract_validated(
        self,
        archive: zipfile.ZipFile,
        manifest: dict[str, Any],
        destination: Path,
    ) -> None:
        for item in manifest["files"]:
            relative = _safe_archive_path(item["relative_path"])
            target = (destination / PurePosixPath(relative)).resolve()
            if not _is_under(target, destination):
                raise BackupSecurityError("ZIP恢复目标超出临时目录。")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(relative, "r") as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            if (
                target.stat().st_size != item["size"]
                or _sha256_file(target) != item["sha256"]
            ):
                raise BackupIntegrityError("ZIP解压后的文件校验失败。")

    def _replace_current_data(
        self, staged_database: Path, staged_source_files: Path
    ) -> None:
        rollback_root = Path(
            tempfile.mkdtemp(prefix="restore-rollback-", dir=self.paths.temp_dir)
        )
        rollback_database = rollback_root / "job_workbench.db"
        rollback_sources = rollback_root / "source_files"
        database_moved = sources_moved = False
        new_database_installed = new_sources_installed = False
        try:
            self.paths.database_dir.mkdir(parents=True, exist_ok=True)
            if self.paths.database_path.exists():
                os.replace(self.paths.database_path, rollback_database)
                database_moved = True
            if self.paths.source_files_dir.exists():
                os.replace(self.paths.source_files_dir, rollback_sources)
                sources_moved = True
            os.replace(staged_database, self.paths.database_path)
            new_database_installed = True
            os.replace(staged_source_files, self.paths.source_files_dir)
            new_sources_installed = True
            self._validate_database(self.paths.database_path)
        except Exception as exc:
            if new_database_installed:
                self.paths.database_path.unlink(missing_ok=True)
            if new_sources_installed and self.paths.source_files_dir.exists():
                shutil.rmtree(self.paths.source_files_dir)
            if database_moved and rollback_database.exists():
                os.replace(rollback_database, self.paths.database_path)
            if sources_moved and rollback_sources.exists():
                os.replace(rollback_sources, self.paths.source_files_dir)
            if isinstance(exc, BackupError):
                raise
            raise BackupError("恢复失败，原数据库和原始材料已保留。") from exc
        finally:
            if rollback_root.exists():
                shutil.rmtree(rollback_root)

    @staticmethod
    def _open_archive(source: bytes | Path) -> zipfile.ZipFile:
        if isinstance(source, bytes):
            return zipfile.ZipFile(io.BytesIO(source), "r")
        return zipfile.ZipFile(source, "r")

    def _available_backup_path(self, prefix: str) -> Path:
        base = self.paths.backups_dir / f"{prefix}_{timestamp_for_filename()}.zip"
        if not base.exists():
            return base
        return base.with_name(f"{base.stem}_{uuid.uuid4().hex[:8]}.zip")


class ProfileDataManager:
    """协调危险操作前自动备份。"""

    def __init__(self, paths: AppPaths) -> None:
        self.data_service = ProfileDataService(paths.database_path)
        self.backup_service = WorkbenchBackupService(paths, self.data_service)

    def preview_json(self, content: bytes) -> ImportPreview:
        return self.data_service.preview_json(content)

    def import_json(
        self, content: bytes, *, mode: str = "merge"
    ) -> ManagedImportResult:
        preview = self.data_service.preview_json(content)
        if preview.payload["data"]["candidate_profile"] is None:
            raise ProfileDataError("导入文件不包含职业画像。")
        automatic_backup = self.backup_service.create_backup(
            filename_prefix="CareerWorkbench_AutoBeforeImport"
        )
        result = self.data_service.import_json(content, mode=mode)
        return ManagedImportResult(result, automatic_backup.path)
