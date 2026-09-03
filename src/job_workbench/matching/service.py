"""岗位匹配版本、确定性候选规则和逐项独立保存服务。"""

from __future__ import annotations

import sqlite3
from typing import Any

from job_workbench.database import database_connection
from job_workbench.jobs.validators import JobValidationError
from job_workbench.matching.models import MatchSummary, RuleSuggestion, SaveManyResult
from job_workbench.matching.repository import MatchingRepository
from job_workbench.matching.rules import profile_snapshot_hash, suggest_requirement
from job_workbench.matching.summary import build_match_summary
from job_workbench.matching.validators import (
    prepare_evidence_link,
    prepare_match_decision,
    prepare_match_item,
)


class MatchingService:
    """只执行可解释规则和人工确认，不进行语义推断或总分计算。"""

    def __init__(self, repository: MatchingRepository) -> None:
        self.repository = repository

    def active_context(self) -> dict[str, Any] | None:
        return self.repository.get_active_context()

    def create_draft(
        self, *, copy_from_match_id: int | None = None
    ) -> dict[str, Any]:
        context = self.repository.get_active_context()
        if context is None:
            raise JobValidationError("请先在岗位库中设置当前激活JD。")
        if (
            context["structure_version_id"] is None
            or context["structure_status"] != "confirmed"
            or context["structure_outdated"]
        ):
            raise JobValidationError("当前岗位尚未完成有效JD结构化，请先完成JD结构化。")
        data = self._active_profile_data()
        profile_id = int(data["profile"]["id"])
        return self.repository.create_draft(
            job_id=int(context["job_id"]),
            job_version_id=int(context["job_version_id"]),
            structure_version_id=int(context["structure_version_id"]),
            profile_id=profile_id,
            profile_snapshot_hash=profile_snapshot_hash(
                self.repository.database_path, profile_id
            ),
            copy_from_match_id=copy_from_match_id,
        )

    def _active_profile_data(self) -> dict[str, Any]:
        with database_connection(self.repository.database_path) as connection:
            row = connection.execute(
                "SELECT id FROM candidate_profiles ORDER BY id LIMIT 1"
            ).fetchone()
        if row is None:
            raise JobValidationError("请先建立职业画像，再进行岗位匹配。")
        return self.repository.evidence_data(int(row["id"]))

    def decorate_match(self, match: dict[str, Any]) -> dict[str, Any]:
        result = dict(match)
        current_profile_hash = profile_snapshot_hash(
            self.repository.database_path, int(match["profile_id"])
        )
        result["job_version_outdated"] = (
            int(match["job_version_id"]) != int(match["latest_job_version_id"])
        )
        current_structure = match.get("current_structure_version_id")
        result["structure_outdated"] = (
            current_structure is None
            or int(match["jd_structure_version_id"]) != int(current_structure)
        )
        result["profile_outdated"] = (
            match["profile_snapshot_hash"] != current_profile_hash
        )
        result["is_outdated"] = any(
            (
                result["job_version_outdated"],
                result["structure_outdated"],
                result["profile_outdated"],
            )
        )
        return result

    def get_current_match(self, job_id: int) -> dict[str, Any] | None:
        match = self.repository.get_current_match(job_id)
        return self.decorate_match(match) if match is not None else None

    def list_matches(self, job_id: int) -> list[dict[str, Any]]:
        return [self.decorate_match(item) for item in self.repository.list_matches(job_id)]

    def list_items(self, match_id: int) -> list[dict[str, Any]]:
        items = self.repository.list_match_items(match_id)
        for item in items:
            item["evidence_links"] = self.repository.list_evidence_links(int(item["id"]))
        return items

    def suggestions(self, match_id: int) -> dict[int, RuleSuggestion]:
        match = self.repository.get_match(match_id)
        if match is None:
            raise JobValidationError("匹配版本不存在。")
        evidence_data = self.repository.evidence_data(int(match["profile_id"]))
        return {
            int(item["id"]): suggest_requirement(item, evidence_data)
            for item in self.repository.list_match_items(match_id)
        }

    def save_item(
        self,
        requirement_match_id: int,
        values: dict[str, Any],
        evidence_links: list[dict[str, Any]],
    ) -> None:
        prepared_values = prepare_match_item(values)
        prepared_links = [prepare_evidence_link(item) for item in evidence_links]
        seen = set()
        for item in prepared_links:
            key = (item["evidence_type"], item["evidence_id"])
            if key in seen:
                raise JobValidationError("同一证据不能重复关联。")
            seen.add(key)
        try:
            self.repository.save_item_bundle(
                requirement_match_id, prepared_values, prepared_links
            )
        except sqlite3.IntegrityError as exc:
            raise JobValidationError("证据关联无效、重复或不属于当前职业画像。") from exc

    def save_many(self, items: list[dict[str, Any]]) -> SaveManyResult:
        saved = 0
        errors: dict[int, str] = {}
        for item in items:
            item_id = int(item["requirement_match_id"])
            try:
                self.save_item(item_id, item["values"], item["evidence_links"])
                saved += 1
            except JobValidationError as exc:
                errors[item_id] = str(exc)
        return SaveManyResult(saved=saved, errors=errors)

    def update_decision(self, match_id: int, values: dict[str, Any]) -> None:
        self.repository.update_decision(match_id, prepare_match_decision(values))

    def confirm_match(self, match_id: int) -> dict[str, Any]:
        match = self.repository.get_match(match_id)
        if match is None:
            raise JobValidationError("匹配版本不存在。")
        if self.decorate_match(match)["is_outdated"]:
            raise JobValidationError("当前匹配输入已经变化，请复制为新草稿后再确认。")
        return self.repository.confirm_match(match_id)

    def summary(self, match_id: int) -> MatchSummary:
        return build_match_summary(self.repository.list_match_items(match_id))

    def evidence_catalog(self, profile_id: int) -> list[dict[str, Any]]:
        return self.repository.evidence_catalog(profile_id)
