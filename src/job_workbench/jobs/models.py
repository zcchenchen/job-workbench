"""岗位库服务使用的数据对象。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class JobFilters:
    """岗位列表筛选与排序条件。"""

    keyword: str = ""
    company_name: str = ""
    city: str = ""
    role_family_id: int | None = None
    management_status: str | None = None
    archive_filter: str = "active"
    current_filter: str = "all"
    sort_by: str = "created_at"
    descending: bool = True


@dataclass(frozen=True)
class DuplicateReport:
    """岗位正文重复检查结果。"""

    same_content_count: int = 0
    strong_duplicate_codes: tuple[str, ...] = ()

    @property
    def has_warning(self) -> bool:
        return self.same_content_count > 0


@dataclass(frozen=True)
class AttachmentInput:
    """尚未持久化的岗位附件。"""

    original_filename: str
    content: bytes


@dataclass(frozen=True)
class AttachmentResult:
    """岗位附件保存和文本读取结果。"""

    document_id: int
    extracted_text: str | None
    duplicate: bool = False
    warning: str | None = None


@dataclass(frozen=True)
class JobMutationResult:
    """岗位新增或修改结果。"""

    job: dict[str, object]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActivationResult:
    """当前JD切换结果。"""

    changed: bool
    previous_job: dict[str, object] | None
    active_job: dict[str, object]


@dataclass(frozen=True)
class DeleteResult:
    """岗位永久删除结果。"""

    job_code: str
    attachment_deleted: bool = False
    retained_attachment_id: int | None = None


@dataclass(frozen=True)
class JobReferenceSummary:
    """未来下游模块可以扩展的岗位引用检查结果。"""

    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())
