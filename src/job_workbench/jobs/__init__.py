"""通用岗位库与当前激活JD模块。"""

from job_workbench.jobs.repository import JobRepository
from job_workbench.jobs.service import JobService
from job_workbench.jobs.structuring_repository import JobStructureRepository
from job_workbench.jobs.structuring_service import JobStructuringService

__all__ = [
    "JobRepository",
    "JobService",
    "JobStructureRepository",
    "JobStructuringService",
]
