"""岗位匹配模块的数据对象。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RuleSuggestion:
    """确定性规则生成的候选结论，不代表用户最终确认。"""

    suggested_status: str
    reason: str
    evidence_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class SaveManyResult:
    """逐条独立保存的结果，单条失败不回滚其他成功项。"""

    saved: int
    errors: dict[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MatchSummary:
    """由逐项匹配确定性汇总出的可解释结果。"""

    total: int
    confirmed: int
    status_counts: dict[str, int]
    hard_gate_total: int
    hard_gate_satisfied: int
    hard_gate_risks: int
    advantages: tuple[str, ...]
    risks: tuple[str, ...]
    resume_strategies: tuple[str, ...]
    interview_strategies: tuple[str, ...]
