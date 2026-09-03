"""岗位业务规则、当前JD切换和文件操作协调。"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Protocol

from job_workbench.jobs.file_service import JobAttachmentService
from job_workbench.jobs.models import (
    ActivationResult,
    AttachmentInput,
    DeleteResult,
    DuplicateReport,
    JobFilters,
    JobMutationResult,
    JobReferenceSummary,
)
from job_workbench.jobs.repository import JobNotFoundError, JobRepository
from job_workbench.jobs.validators import JobValidationError, prepare_job_values


class JobReferenceChecker(Protocol):
    """未来分析、简历、训练和投递模块实现此接口即可阻止误删。"""

    def find_references(self, job_id: int) -> JobReferenceSummary:
        ...


class DatabaseJobReferences:
    """检查已落库的岗位下游业务引用，防止级联删除历史结果。"""

    def __init__(self, repository: JobRepository) -> None:
        self.repository = repository

    def find_references(self, job_id: int) -> JobReferenceSummary:
        count = self.repository.count_match_versions(job_id)
        return JobReferenceSummary(counts={"岗位匹配版本": count} if count else {})


class JobReferencedError(JobValidationError):
    """岗位仍被其他业务数据引用。"""


class JobService:
    """集中执行岗位编号、重复提醒、激活、归档和安全删除规则。"""

    def __init__(
        self,
        repository: JobRepository,
        *,
        attachment_service: JobAttachmentService | None = None,
        reference_checker: JobReferenceChecker | None = None,
    ) -> None:
        self.repository = repository
        self.attachment_service = attachment_service
        self.reference_checker = reference_checker or DatabaseJobReferences(repository)

    def create_job(
        self,
        values: dict[str, object],
        *,
        attachment: AttachmentInput | None = None,
    ) -> JobMutationResult:
        payload = dict(values)
        attachment_result = None
        warnings: list[str] = []
        if attachment is not None:
            if self.attachment_service is None:
                raise JobValidationError("岗位附件服务尚未配置。")
            attachment_result = self.attachment_service.save(attachment)
            payload["source_document_id"] = attachment_result.document_id
            if not str(payload.get("raw_content", "")).strip() and attachment_result.extracted_text:
                payload["raw_content"] = attachment_result.extracted_text
            if attachment_result.warning:
                warnings.append(attachment_result.warning)
        try:
            prepared = prepare_job_values(payload)
            duplicates = self.find_duplicates(prepared)
            warnings.extend(self._duplicate_warnings(duplicates))
            job = self.repository.create_job(prepared)
        except Exception:
            if (
                attachment_result is not None
                and not attachment_result.duplicate
                and self.attachment_service is not None
            ):
                self.attachment_service.delete_if_unreferenced(
                    attachment_result.document_id
                )
            raise
        return JobMutationResult(job=job, warnings=tuple(warnings))

    def update_job(
        self,
        job_id: int,
        values: dict[str, object],
        *,
        attachment: AttachmentInput | None = None,
        clear_attachment: bool = False,
        version_change_reason: str = "",
    ) -> JobMutationResult:
        current = self.repository.get_job(job_id)
        if current is None:
            raise JobNotFoundError("岗位不存在。")
        payload = dict(values)
        attachment_result = None
        warnings: list[str] = []
        if attachment is not None:
            if self.attachment_service is None:
                raise JobValidationError("岗位附件服务尚未配置。")
            attachment_result = self.attachment_service.save(attachment)
            payload["source_document_id"] = attachment_result.document_id
            if not str(payload.get("raw_content", "")).strip() and attachment_result.extracted_text:
                payload["raw_content"] = attachment_result.extracted_text
            if attachment_result.warning:
                warnings.append(attachment_result.warning)
        elif clear_attachment:
            payload["source_document_id"] = None
        else:
            payload["source_document_id"] = current.get("source_document_id")
        try:
            prepared = prepare_job_values(payload)
            duplicates = self.find_duplicates(prepared, exclude_job_id=job_id)
            warnings.extend(self._duplicate_warnings(duplicates))
            job = self.repository.update_job(
                job_id,
                prepared,
                version_change_reason=version_change_reason,
            )
        except Exception:
            if (
                attachment_result is not None
                and not attachment_result.duplicate
                and self.attachment_service is not None
            ):
                self.attachment_service.delete_if_unreferenced(
                    attachment_result.document_id
                )
            raise
        return JobMutationResult(job=job, warnings=tuple(warnings))

    def find_duplicates(
        self,
        prepared_values: dict[str, object],
        *,
        exclude_job_id: int | None = None,
    ) -> DuplicateReport:
        candidates = self.repository.duplicate_candidates(
            prepared_values.get("normalized_content_hash"),
            exclude_job_id=exclude_job_id,
        )
        title = str(prepared_values["job_title"]).casefold()
        company = str(prepared_values["company_name"]).casefold()
        strong_codes = tuple(
            str(item["job_code"])
            for item in candidates
            if SequenceMatcher(
                None, title, str(item["job_title"]).casefold()
            ).ratio()
            >= 0.9
            and SequenceMatcher(
                None, company, str(item["company_name"]).casefold()
            ).ratio()
            >= 0.9
        )
        return DuplicateReport(
            same_content_count=len(candidates),
            strong_duplicate_codes=strong_codes,
        )

    @staticmethod
    def _duplicate_warnings(report: DuplicateReport) -> list[str]:
        if not report.has_warning:
            return []
        messages = [
            f"发现 {report.same_content_count} 条JD原文内容相同的岗位，请确认是否重复。"
        ]
        if report.strong_duplicate_codes:
            messages.append(
                "岗位名称、公司和JD原文高度相近，可能重复："
                + "、".join(report.strong_duplicate_codes)
            )
        return messages

    def activate_job(self, job_id: int) -> ActivationResult:
        changed, previous, active = self.repository.activate_job(job_id)
        return ActivationResult(
            changed=changed, previous_job=previous, active_job=active
        )

    def cancel_active_job(self) -> bool:
        return self.repository.cancel_active_job()

    def get_active_job(self) -> dict[str, object] | None:
        return self.repository.get_active_job()

    def archive_job(self, job_id: int) -> bool:
        return self.repository.archive_job(job_id)

    def unarchive_job(self, job_id: int) -> None:
        self.repository.unarchive_job(job_id)

    def delete_job(
        self, job_id: int, *, delete_unreferenced_attachment: bool = False
    ) -> DeleteResult:
        job = self.repository.get_job(job_id)
        if job is None:
            raise JobNotFoundError("岗位不存在。")
        references = self.reference_checker.find_references(job_id)
        if references.total:
            raise JobReferencedError("岗位仍被其他业务数据引用，不能永久删除。")
        document_id = self.repository.delete_job(job_id)
        attachment_deleted = False
        if (
            delete_unreferenced_attachment
            and document_id is not None
            and self.attachment_service is not None
        ):
            self.attachment_service.delete_if_unreferenced(document_id)
            attachment_deleted = True
        return DeleteResult(
            job_code=str(job["job_code"]),
            attachment_deleted=attachment_deleted,
            retained_attachment_id=None if attachment_deleted else document_id,
        )

    def list_jobs(self, filters: JobFilters | None = None) -> list[dict[str, object]]:
        return self.repository.list_jobs(filters)
