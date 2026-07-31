"""原始材料的安全本地存储、索引、归档和删除。"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

from job_workbench.profile.repository import ProfileRepository, RecordNotFoundError
from job_workbench.profile.validation import DOCUMENT_TYPES, ValidationError


DOCUMENT_DIRECTORIES = {
    "resume": "resumes",
    "job_description": "job_descriptions",
    "project_material": "project_materials",
    "certificate": "certificates",
    "other": "other",
}


class DuplicateDocumentError(ValidationError):
    """相同内容的文件已经上传。"""

    def __init__(self, existing_document_id: int) -> None:
        self.existing_document_id = existing_document_id
        super().__init__(f"相同文件已存在，记录编号：{existing_document_id}。")


class DocumentReferencedError(ValidationError):
    """被证据关系引用的材料不能永久删除。"""


class SourceDocumentService:
    """协调文件系统和 SQLite 文件索引。"""

    def __init__(
        self,
        repository: ProfileRepository,
        *,
        data_dir: Path,
        source_files_dir: Path,
    ) -> None:
        self.repository = repository
        self.data_dir = data_dir.resolve()
        self.source_files_dir = source_files_dir.resolve()
        if not self._is_under(self.source_files_dir, self.data_dir):
            raise ValueError("原始材料目录必须位于数据目录内。")
        self.source_files_dir.mkdir(parents=True, exist_ok=True)

    def upload(
        self,
        profile_id: int,
        *,
        original_filename: str,
        content: bytes,
        document_type: str,
        description: str = "",
    ) -> int:
        if document_type not in DOCUMENT_TYPES:
            raise ValidationError("原始材料类型无效。")
        safe_original_name = self._validate_original_filename(original_filename)
        digest = hashlib.sha256(content).hexdigest()
        existing = self.repository.find_source_document_by_sha256(profile_id, digest)
        if existing is not None:
            raise DuplicateDocumentError(int(existing["id"]))

        extension = Path(safe_original_name).suffix.lower()
        if len(extension) > 20 or any(character not in ".abcdefghijklmnopqrstuvwxyz0123456789" for character in extension):
            extension = ""
        category_dir = self.source_files_dir / DOCUMENT_DIRECTORIES[document_type]
        category_dir.mkdir(parents=True, exist_ok=True)
        stored_path = (category_dir / f"{uuid.uuid4().hex}{extension}").resolve()
        if not self._is_under(stored_path, self.source_files_dir):
            raise ValidationError("文件保存路径超出原始材料目录。")
        stored_path.write_bytes(content)
        relative_path = stored_path.relative_to(self.data_dir).as_posix()
        try:
            return self.repository.add_source_document_record(
                profile_id,
                {
                    "document_type": document_type,
                    "original_filename": safe_original_name,
                    "stored_relative_path": relative_path,
                    "file_extension": extension,
                    "file_size": len(content),
                    "sha256": digest,
                    "description": description.strip(),
                },
            )
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise

    def archive(self, document_id: int) -> None:
        self.repository.archive_source_document(document_id)

    def delete_unreferenced(self, document_id: int) -> None:
        record = self.repository.get_source_document(document_id)
        if record is None:
            raise RecordNotFoundError("原始材料记录不存在。")
        if self.repository.source_document_reference_count(document_id) > 0:
            raise DocumentReferencedError("该原始材料已被事实或技能证据引用，只能归档。")

        stored_path = (self.data_dir / str(record["stored_relative_path"])).resolve()
        if not self._is_under(stored_path, self.source_files_dir):
            raise ValidationError("索引中的文件路径不安全，已阻止删除。")
        temporary_path = stored_path.with_name(f".deleting-{uuid.uuid4().hex}")
        moved = False
        if stored_path.exists():
            os.replace(stored_path, temporary_path)
            moved = True
        try:
            self.repository.delete_source_document_record(document_id)
        except Exception:
            if moved and temporary_path.exists():
                os.replace(temporary_path, stored_path)
            raise
        if moved:
            temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _validate_original_filename(filename: str) -> str:
        normalized = filename.strip()
        if not normalized:
            raise ValidationError("原文件名不能为空。")
        if "/" in normalized or "\\" in normalized or normalized in {".", ".."}:
            raise ValidationError("原文件名不能包含目录或路径穿越字符。")
        if "\x00" in normalized:
            raise ValidationError("原文件名包含无效字符。")
        return normalized

    @staticmethod
    def _is_under(path: Path, parent: Path) -> bool:
        try:
            path.relative_to(parent)
            return True
        except ValueError:
            return False
