"""压缩保真度检查：确认关键信息在压缩后仍然存在。

做法：先从原文抽取「关键事实」——数值/百分比、错误码、大写标识、URL，
再计算这些事实在压缩文本中的保留比例。只比对硬信息而非整行，避免因为
删除一行日志就误判为丢失关键信息（行内的数值才是真正不能丢的内容）。
低于阈值的压缩结果会被管道回退到更温和的策略链。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FACT_PATTERNS = (
    re.compile(r"https?://\S+"),
    re.compile(r"0x[0-9a-fA-F]+"),
    re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b"),
    re.compile(r"\b\d+(?:\.\d+)?%?"),
)
def extract_key_facts(text: str) -> list[str]:
    """抽取原文中的关键事实，去重后按字典序返回（便于断言）。"""
    facts: set[str] = set()
    for pattern in _FACT_PATTERNS:
        facts.update(match.group(0) for match in pattern.finditer(text or ""))
    return sorted(facts)


@dataclass
class QualityReport:
    """一次质检的结论。"""

    fidelity: float
    total: int
    kept: int
    missing: list[str]
    passed: bool
    reason: str


class QualityCheck:
    """按保真度阈值判定压缩结果是否可接受。"""

    def __init__(self, threshold: float = 0.7):
        if not 0 <= threshold <= 1:
            raise ValueError("阈值须在 0~1 区间")
        self.threshold = threshold

    def check(self, original: str, compressed: str) -> QualityReport:
        facts = extract_key_facts(original)
        if not compressed.strip():
            return QualityReport(0.0, len(facts), 0, facts, False, "压缩结果为空")
        if not facts:
            return QualityReport(1.0, 0, 0, [], True, "原文无关键事实，仅检查非空")
        kept = [fact for fact in facts if fact in compressed]
        missing = [fact for fact in facts if fact not in compressed]
        fidelity = round(len(kept) / len(facts), 3)
        passed = fidelity >= self.threshold
        reason = (
            "保真度达标"
            if passed
            else f"保真度 {fidelity:.0%} 低于阈值 {self.threshold:.0%}"
        )
        return QualityReport(fidelity, len(facts), len(kept), missing, passed, reason)
