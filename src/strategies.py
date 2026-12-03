"""压缩策略：把长文本变短，同时尽量留住关键信息。

四种策略既可单独使用，也可串成管道：
  truncate         中间截断（保留头部上下文 + 尾部结论）
  dedup            按行去重（日志与 RAG 重复块尤其有效）
  summary          结构化摘要（标题上下文 + 关键词行）
  priority-filter  按重要度打分，保留 top-K 行
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

# 判断一行是否重要的通用关键词（中英文）
IMPORTANT_WORDS = (
    "error", "fail", "warn", "exception", "critical", "fatal", "timeout",
    "关键", "错误", "失败", "警告", "结论", "重要", "注意", "总结", "总计",
)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%?")
_URL_RE = re.compile(r"https?://\S+")


def line_score(line: str, extra_keys: tuple[str, ...] = ()) -> float:
    """给一行打重要度分数：关键词权重高，数字/URL 小幅加分。"""
    low = line.lower()
    score = sum(3.0 for word in IMPORTANT_WORDS if word in low)
    score += sum(5.0 for word in extra_keys if word and word.lower() in low)
    score += 0.5 * len(_NUMBER_RE.findall(line))
    score += 1.0 * len(_URL_RE.findall(line))
    return score


@dataclass
class StrategyResult:
    """一次策略执行的产出与统计。"""

    text: str
    dropped: int = 0
    note: str = ""


class CompressionStrategy(ABC):
    """所有压缩策略的抽象基类；策略无状态，可被多次复用。"""

    name: str = "base"

    @abstractmethod
    def compress(self, text: str) -> StrategyResult:
        """把输入文本压缩为更短的文本。"""


class TruncateStrategy(CompressionStrategy):
    """中间截断：保留头部与尾部，中间替换为一行说明。"""

    name = "truncate"

    def __init__(self, max_chars: int = 600, head_ratio: float = 0.65):
        if max_chars < 40:
            raise ValueError("max_chars 至少为 40")
        self.max_chars = max_chars
        self.head_ratio = head_ratio

    def compress(self, text: str) -> StrategyResult:
        if len(text) <= self.max_chars:
            return StrategyResult(text, 0, "文本未超长，未截断")
        marker = f"\n…[headroom 截断 {len(text) - self.max_chars} 字符]…\n"
        budget = self.max_chars - len(marker)
        head = max(1, int(budget * self.head_ratio))
        tail = max(0, budget - head)
        body = text[:head] + marker + (text[-tail:] if tail else "")
        return StrategyResult(
            body,
            len(text) - self.max_chars,
            f"保留头 {head} / 尾 {tail} 字符",
        )


class DedupStrategy(CompressionStrategy):
    """按行去重：相同内容只保留首次出现，保持原有顺序。"""

    name = "dedup"

    def __init__(self, min_line_len: int = 0):
        self.min_line_len = min_line_len

    def compress(self, text: str) -> StrategyResult:
        seen: set[str] = set()
        kept: list[str] = []
        dup = 0
        for line in text.splitlines():
            key = line.strip()
            if key and len(key) >= self.min_line_len and key in seen:
                dup += 1
                continue
            if key:
                seen.add(key)
            kept.append(line)
        return StrategyResult("\n".join(kept), dup, f"去除 {dup} 条重复行")


class StructuredSummaryStrategy(CompressionStrategy):
    """结构化摘要：先保留开头上下文行，再按重要度补关键行。"""

    name = "summary"

    def __init__(self, max_lines: int = 8, context_lines: int = 2):
        if max_lines < 1:
            raise ValueError("max_lines 至少为 1")
        self.max_lines = max_lines
        self.context_lines = context_lines

    def compress(self, text: str) -> StrategyResult:
        lines = text.splitlines()
        if len(lines) <= self.max_lines:
            return StrategyResult(text, 0, "行数未超限，无需摘要")
        indexed = [(i, line) for i, line in enumerate(lines) if line.strip()]
        context = indexed[: self.context_lines]
        rest = indexed[self.context_lines :]
        ranked = sorted(rest, key=lambda item: (-line_score(item[1]), item[0]))
        picked = context + ranked[: max(0, self.max_lines - len(context))]
        picked.sort(key=lambda item: item[0])
        body = "\n".join(line for _, line in picked)
        header = f"[结构化摘要] 原 {len(lines)} 行 → 保留 {len(picked)} 行\n"
        return StrategyResult(header + body, len(lines) - len(picked), "标题 + 关键行")


class PriorityFilterStrategy(CompressionStrategy):
    """按重要度过滤：按得分排序后保留前 keep_ratio 比例的行。"""

    name = "priority-filter"

    def __init__(self, keep_ratio: float = 0.5, keys: tuple[str, ...] = ()):
        if not 0 < keep_ratio <= 1:
            raise ValueError("keep_ratio 须在 (0, 1] 区间")
        self.keep_ratio = keep_ratio
        self.keys = keys

    def compress(self, text: str) -> StrategyResult:
        lines = text.splitlines()
        indexed = [(i, line) for i, line in enumerate(lines) if line.strip()]
        if not indexed:
            return StrategyResult(text, 0, "空文本")
        target = max(1, min(len(indexed), int(round(len(indexed) * self.keep_ratio))))
        ranked = sorted(indexed, key=lambda item: (-line_score(item[1], self.keys), item[0]))
        keep = {i for i, _ in ranked[:target]}
        body = "\n".join(line for i, line in indexed if i in keep)
        return StrategyResult(body, len(indexed) - target, f"保留 {target}/{len(indexed)} 行")


STRATEGY_REGISTRY: dict[str, type[CompressionStrategy]] = {
    "truncate": TruncateStrategy,
    "dedup": DedupStrategy,
    "summary": StructuredSummaryStrategy,
    "priority-filter": PriorityFilterStrategy,
}


def build_strategy(name: str, **kwargs) -> CompressionStrategy:
    """按名称构造策略实例；名称不存在时立即报错。"""
    if name not in STRATEGY_REGISTRY:
        raise ValueError(f"未知压缩策略: {name}")
    return STRATEGY_REGISTRY[name](**kwargs)
