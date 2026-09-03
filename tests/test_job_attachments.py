import hashlib
from pathlib import Path

import pytest

from job_workbench.jobs.file_service import JobAttachmentService
from job_workbench.jobs.models import AttachmentInput
from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobService
from job_workbench.jobs.validators import JobValidationError
from job_workbench.profile.file_storage import DocumentReferencedError
from job_workbench.profile.repository import ProfileRepository
from tests.test_job_repository import _job_values


@pytest.fixture
def attachment_environment(app_paths):
    profile_repository = ProfileRepository(app_paths.database_path)
    profile_repository.create_profile({"full_name": "岗位附件测试"})
    attachment_service = JobAttachmentService(app_paths)
    job_repository = JobRepository(app_paths.database_path)
    family_id = int(job_repository.list_role_families()[0]["id"])
    return profile_repository, attachment_service, JobService(
        job_repository, attachment_service=attachment_service
    ), family_id


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("岗位.md", "中文JD".encode("utf-8")),
        ("岗位.txt", "文本JD".encode("utf-8")),
        ("岗位.pdf", b"%PDF-1.4 fake"),
        ("岗位.docx", b"PK fake docx"),
        ("岗位.png", b"fake png"),
        ("岗位.jpg", b"fake jpg"),
        ("岗位.jpeg", b"fake jpeg"),
        ("岗位.webp", b"fake webp"),
    ],
)
def test_supported_attachments_are_stored_safely(
    attachment_environment, app_paths, filename: str, content: bytes
) -> None:
    repository, service, _, _ = attachment_environment
    result = service.save(AttachmentInput(filename, content))
    document = repository.get_source_document(result.document_id)
    stored_path = (app_paths.data_dir / document["stored_relative_path"]).resolve()
    assert stored_path.is_relative_to(app_paths.source_files_dir.resolve())
    assert stored_path.read_bytes() == content
    assert document["sha256"] == hashlib.sha256(content).hexdigest()
    if Path(filename).suffix in {".md", ".txt"}:
        assert result.extracted_text
    else:
        assert result.extracted_text is None
        assert "暂不自动解析" in result.warning


def test_attachment_path_and_extension_are_rejected(attachment_environment) -> None:
    _, service, _, _ = attachment_environment
    with pytest.raises(JobValidationError, match="文件名"):
        service.save(AttachmentInput("../岗位.txt", b"unsafe"))
    with pytest.raises(JobValidationError, match="仅支持"):
        service.save(AttachmentInput("岗位.exe", b"unsafe"))


def test_invalid_utf8_text_is_saved_with_clear_warning(attachment_environment) -> None:
    _, service, _, _ = attachment_environment
    result = service.save(AttachmentInput("岗位.txt", b"\xff\xfe\xfd"))
    assert result.extracted_text is None
    assert "UTF-8" in result.warning


def test_same_attachment_is_reused(attachment_environment) -> None:
    _, service, _, _ = attachment_environment
    attachment = AttachmentInput("岗位.txt", "同一内容".encode("utf-8"))
    first = service.save(attachment)
    second = service.save(attachment)
    assert second.document_id == first.document_id
    assert second.duplicate is True


def test_attachment_only_job_and_reference_protection(
    attachment_environment,
) -> None:
    profile_repository, attachment_service, job_service, family_id = attachment_environment
    result = job_service.create_job(
        _job_values(family_id, raw_content=""),
        attachment=AttachmentInput("岗位.pdf", b"%PDF attachment only"),
    )
    assert result.job["source_document_id"] is not None
    document_id = int(result.job["source_document_id"])
    with pytest.raises(DocumentReferencedError):
        attachment_service.storage.delete_unreferenced(document_id)
    deleted = job_service.delete_job(
        int(result.job["id"]), delete_unreferenced_attachment=True
    )
    assert deleted.attachment_deleted is True
    assert profile_repository.get_source_document(document_id) is None


def test_old_jd_attachment_remains_protected_by_source_version(
    attachment_environment,
) -> None:
    _, attachment_service, job_service, family_id = attachment_environment
    first = job_service.create_job(
        _job_values(family_id, raw_content=""),
        attachment=AttachmentInput("第一版.pdf", b"%PDF first version"),
    ).job
    old_document_id = int(first["source_document_id"])
    updated = job_service.update_job(
        int(first["id"]),
        _job_values(family_id, raw_content=""),
        attachment=AttachmentInput("第二版.pdf", b"%PDF second version"),
        version_change_reason="招聘方替换附件",
    ).job
    assert int(updated["source_document_id"]) != old_document_id
    with pytest.raises(DocumentReferencedError):
        attachment_service.storage.delete_unreferenced(old_document_id)
