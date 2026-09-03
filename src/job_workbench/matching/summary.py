"""从逐项匹配生成短列表汇总，不生成大段分析文本。"""

from __future__ import annotations

from typing import Any

from job_workbench.matching.models import MatchSummary


def build_match_summary(items: list[dict[str, Any]]) -> MatchSummary:
    counts = {
        status: sum(1 for item in items if item["match_status"] == status)
        for status in ("matched", "partial", "gap", "unverified", "not_applicable")
    }
    hard_items = [item for item in items if item["is_mandatory"]]
    advantages = tuple(
        item["original_text"]
        for item in items
        if item["match_status"] == "matched"
        and item["importance"] in {"critical", "high"}
    )
    risks = tuple(
        item["original_text"]
        for item in items
        if item["match_status"] in {"partial", "gap"}
        and item["importance"] in {"critical", "high"}
    )
    resume = tuple(
        f"{item['original_text']}：{item['resume_strategy_note']}"
        for item in items
        if item["resume_strategy"] != "pending" and item["resume_strategy_note"]
    )
    interview = tuple(
        f"{item['original_text']}：{item['interview_strategy_note']}"
        for item in items
        if item["interview_strategy"] != "not_applicable"
        and item["interview_strategy_note"]
    )
    return MatchSummary(
        total=len(items),
        confirmed=sum(1 for item in items if item["user_confirmed"]),
        status_counts=counts,
        hard_gate_total=len(hard_items),
        hard_gate_satisfied=sum(
            1
            for item in hard_items
            if item["match_status"] in {"matched", "not_applicable"}
        ),
        hard_gate_risks=sum(
            1
            for item in hard_items
            if item["match_status"] in {"partial", "gap", "unverified"}
        ),
        advantages=advantages,
        risks=risks,
        resume_strategies=resume,
        interview_strategies=interview,
    )
