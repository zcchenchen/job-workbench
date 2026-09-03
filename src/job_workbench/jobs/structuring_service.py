"""JD结构化人工录入、版本复制和确认规则。"""

from __future__ import annotations

from typing import Any

from job_workbench.jobs.structuring_repository import JobStructureRepository
from job_workbench.jobs.structuring_validators import prepare_requirement


class JobStructuringService:
    """第四阶段B仅协调人工结构化，不执行AI提取或岗位匹配。"""

    def __init__(self, repository: JobStructureRepository) -> None:
        self.repository = repository

    def create_draft(
        self,
        job_id: int,
        *,
        change_reason: str = "",
        copy_current: bool = True,
    ) -> dict[str, Any]:
        return self.repository.create_draft(
            job_id,
            change_reason=change_reason,
            copy_current=copy_current,
        )

    def add_requirement(
        self, structure_id: int, values: dict[str, Any]
    ) -> dict[str, Any]:
        return self.repository.add_requirement(
            structure_id, prepare_requirement(values)
        )

    def update_requirement(
        self, requirement_id: int, values: dict[str, Any]
    ) -> dict[str, Any]:
        return self.repository.update_requirement(
            requirement_id, prepare_requirement(values)
        )

    def delete_requirement(self, requirement_id: int) -> None:
        self.repository.delete_requirement(requirement_id)

    def confirm_structure(self, structure_id: int) -> dict[str, Any]:
        return self.repository.confirm_structure(structure_id)

    def get_current_structure(self, job_id: int) -> dict[str, Any] | None:
        return self.repository.get_current_structure(job_id)

    def list_structures(self, job_id: int) -> list[dict[str, Any]]:
        return self.repository.list_structures(job_id)

    def list_requirements(self, structure_id: int) -> list[dict[str, Any]]:
        return self.repository.list_requirements(structure_id)
