from pathlib import Path

import pytest

from job_workbench.profile.file_storage import (
    DocumentReferencedError,
    DuplicateDocumentError,
    SourceDocumentService,
)
from job_workbench.profile.repository import ProfileRepository
from job_workbench.profile.validation import ValidationError


@pytest.fixture
def file_service(
    tmp_path: Path, repository: ProfileRepository
) -> SourceDocumentService:
    data_dir = tmp_path / "portable_data"
    return SourceDocumentService(
        repository,
        data_dir=data_dir,
        source_files_dir=data_dir / "source_files",
    )


def test_upload_uses_safe_relative_path_and_sha256(
    file_service: SourceDocumentService,
    repository: ProfileRepository,
    profile_id: int,
) -> None:
    document_id = file_service.upload(
        profile_id,
        original_filename="我的简历.PDF",
        content=b"portable resume bytes",
        document_type="resume",
        description="测试材料",
    )
    record = repository.get_source_document(document_id)
    assert record is not None
    assert record["original_filename"] == "我的简历.PDF"
    assert record["stored_relative_path"].startswith("source_files/resumes/")
    assert record["stored_relative_path"].endswith(".pdf")
    assert len(record["sha256"]) == 64
    assert (
        file_service.data_dir / record["stored_relative_path"]
    ).read_bytes() == b"portable resume bytes"


def test_duplicate_upload_is_detected(
    file_service: SourceDocumentService,
    repository: ProfileRepository,
    profile_id: int,
) -> None:
    first_id = file_service.upload(
        profile_id,
        original_filename="first.txt",
        content=b"same",
        document_type="other",
    )
    with pytest.raises(DuplicateDocumentError) as error:
        file_service.upload(
            profile_id,
            original_filename="second.txt",
            content=b"same",
            document_type="other",
        )
    assert error.value.existing_document_id == first_id
    assert len(repository.list_source_documents(profile_id)) == 1


@pytest.mark.parametrize("filename", ["../secret.txt", "..\\secret.txt", "folder/file.txt"])
def test_path_traversal_filename_is_rejected(
    file_service: SourceDocumentService, profile_id: int, filename: str
) -> None:
    with pytest.raises(ValidationError, match="路径"):
        file_service.upload(
            profile_id,
            original_filename=filename,
            content=b"unsafe",
            document_type="other",
        )


def test_unreferenced_document_can_be_deleted(
    file_service: SourceDocumentService,
    repository: ProfileRepository,
    profile_id: int,
) -> None:
    document_id = file_service.upload(
        profile_id,
        original_filename="delete.txt",
        content=b"delete me",
        document_type="other",
    )
    record = repository.get_source_document(document_id)
    assert record is not None
    path = file_service.data_dir / record["stored_relative_path"]
    file_service.delete_unreferenced(document_id)
    assert repository.get_source_document(document_id) is None
    assert not path.exists()


def test_referenced_document_cannot_be_deleted_but_can_be_archived(
    file_service: SourceDocumentService,
    repository: ProfileRepository,
    profile_id: int,
) -> None:
    document_id = file_service.upload(
        profile_id,
        original_filename="evidence.txt",
        content=b"evidence",
        document_type="project_material",
    )
    experience_id = repository.save_experience(
        profile_id,
        {
            "company_name": "示例公司",
            "position": "工程师",
            "start_date": "2020-01-01",
            "end_date": "2021-01-01",
        },
    )
    repository.add_content_evidence_link(document_id, "experience", experience_id)
    with pytest.raises(DocumentReferencedError):
        file_service.delete_unreferenced(document_id)
    file_service.archive(document_id)
    record = repository.get_source_document(document_id)
    assert record is not None
    assert record["archived_at"] is not None
    assert (file_service.data_dir / record["stored_relative_path"]).is_file()


def test_archived_skill_evidence_still_blocks_document_deletion(
    file_service: SourceDocumentService,
    repository: ProfileRepository,
    profile_id: int,
) -> None:
    document_id = file_service.upload(
        profile_id,
        original_filename="skill.txt",
        content=b"skill evidence",
        document_type="certificate",
    )
    skill_id = repository.save_skill(profile_id, {"skill_name": "Python"})
    evidence_id = repository.add_skill_evidence(
        skill_id,
        {
            "evidence_type": "source_document",
            "source_document_id": document_id,
            "evidence_description": "证书材料",
            "user_confirmed": True,
        },
    )
    repository.archive_skill_evidence(evidence_id)
    with pytest.raises(DocumentReferencedError):
        file_service.delete_unreferenced(document_id)
