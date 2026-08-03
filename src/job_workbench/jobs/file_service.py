"""岗位JD附件的白名单校验、复用存储和文本预读。"""

from __future__ import annotations

import hashlib
from pathlib import Path

from job_workbench.config import AppPaths
from job_workbench.jobs.models import AttachmentInput, AttachmentResult
from job_workbench.jobs.validators import (
    TEXT_JOB_ATTACHMENT_EXTENSIONS,
    JobValidationError,
    validate_attachment_filename,
)
from job_workbench.profile.file_storage import SourceDocumentService
from job_workbench.profile.repository import ProfileRepository


class JobAttachmentService:
    """在现有source_documents和安全文件目录上封装岗位附件规则。"""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.repository = ProfileRepository(paths.database_path)
        self.storage = SourceDocumentService(
            self.repository,
            data_dir=paths.data_dir,
            source_files_dir=paths.source_files_dir,
        )

    def preview_text(self, attachment: AttachmentInput) -> tuple[str | None, str | None]:
        filename = validate_attachment_filename(attachment.original_filename)
        extension = Path(filename).suffix.lower()
        if extension not in TEXT_JOB_ATTACHMENT_EXTENSIONS:
            return None, "当前版本暂不自动解析此文件，可另外粘贴JD原文。"
        try:
            return attachment.content.decode("utf-8-sig"), None
        except UnicodeDecodeError:
            return None, "文本附件不是有效UTF-8编码，附件仍可保存，但无法自动预填JD原文。"

    def save(self, attachment: AttachmentInput) -> AttachmentResult:
        filename = validate_attachment_filename(attachment.original_filename)
        profile = self.repository.get_profile()
        if profile is None:
            raise JobValidationError("上传JD附件前需要先创建职业画像基本信息。")
        extracted_text, warning = self.preview_text(attachment)
        digest = hashlib.sha256(attachment.content).hexdigest()
        existing = self.repository.find_source_document_by_sha256(
            int(profile["id"]), digest
        )
        if existing is not None:
            if existing["document_type"] != "job_description":
                raise JobValidationError("相同附件已作为其他材料保存，不能直接关联为JD附件。")
            duplicate_warning = "相同附件已经存在，已复用原有JD附件索引。"
            return AttachmentResult(
                document_id=int(existing["id"]),
                extracted_text=extracted_text,
                duplicate=True,
                warning="；".join(item for item in (duplicate_warning, warning) if item),
            )
        document_id = self.storage.upload(
            int(profile["id"]),
            original_filename=filename,
            content=attachment.content,
            document_type="job_description",
            description="岗位库JD原始附件",
        )
        return AttachmentResult(
            document_id=document_id,
            extracted_text=extracted_text,
            duplicate=False,
            warning=warning,
        )

    def delete_if_unreferenced(self, document_id: int) -> None:
        self.storage.delete_unreferenced(document_id)
