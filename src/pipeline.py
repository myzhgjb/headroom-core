"""压缩管道：识别内容类型 → 选策略链 → 质检 → 必要时回退 → 生成节省报告。

这是把各模块串起来的核心。默认策略链：
  日志 log      → 去重 + 截断
  RAG 块 rag    → 结构化摘要 + 按重要度过滤
  工具输出 tool → 按重要度过滤 + 截断
质检不通过时，从管道最激进的一端逐个移除策略并重新执行，直到达标或只剩一个策略。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .quality import QualityCheck, QualityReport
from .report import SavingsReport
from .strategies import (
    CompressionStrategy,
    DedupStrategy,
    PriorityFilterStrategy,
    StructuredSummaryStrategy,
    TruncateStrategy,
)
from .tokenizer import TokenEstimator

# 内容类型 → 默认策略链
DEFAULT_CHAINS: dict[str, list[str]] = {
    "log": ["dedup", "truncate"],
    "rag": ["summary", "priority-filter"],
    "tool": ["priority-filter", "truncate"],
    "generic": ["truncate"],
}

# 每类内容单独配策略强度：日志容忍更多截断，工具输出必须保住 ERROR 行
DEFAULT_STRATEGY_SETS: dict[str, dict[str, CompressionStrategy]] = {
    "log": {
        "dedup": DedupStrategy(),
        "truncate": TruncateStrategy(max_chars=500),
    },
    "rag": {
        "summary": StructuredSummaryStrategy(max_lines=12),
        "priority-filter": PriorityFilterStrategy(keep_ratio=0.4),
    },
    "tool": {
        "priority-filter": PriorityFilterStrategy(keep_ratio=0.7),
        "truncate": TruncateStrategy(max_chars=500),
    },
    "generic": {
        "truncate": TruncateStrategy(max_chars=500),
    },
}

# 自动识别内容类型用的关键词
_TYPE_HINTS: dict[str, tuple[str, ...]] = {
    "log": ("[2026-", "error", "warn", "info", "level=", "日志", "错误", "警告"),
    "rag": ("[doc-", "score=", "chunk", "retriev", "检索", "相关度", "片段", "文档"),
    "tool": ("$ ", "command", "exit code", "stdout", "stderr", "命令", "工具", "测试"),
}


def detect_content_type(text: str) -> str:
    """按关键词命中数猜测内容类型；强特征额外加权，避免误判。"""
    low = (text or "").lower()
    scores = {kind: sum(low.count(word) for word in words) for kind, words in _TYPE_HINTS.items()}
    # 命令行提示符与退出码是工具输出的强特征，日志里的 ERROR 不应抢走判定
    if "$ " in low or "exit code" in low or "pytest" in low:
        scores["tool"] += 10
    if "[doc-" in low or "score=" in low or "chunk=" in low:
        scores["rag"] += 10
    best = max(scores, key=lambda kind: scores[kind])
    return best if scores[best] else "generic"


@dataclass
class CompressionResult:
    """一次完整压缩的产出。"""

    original_text: str
    compressed_text: str
    content_type: str
    strategies: list[str]
    quality: QualityReport
    report: SavingsReport
    fallback_used: bool
    rejected_chains: list[str] = field(default_factory=list)


class CompressorPipeline:
    """可配置的上下文压缩管道。"""

    def __init__(
        self,
        threshold: float = 0.62,
        chains: dict[str, list[str]] | None = None,
        strategies: dict[str, CompressionStrategy] | None = None,
        estimator: TokenEstimator | None = None,
    ):
        self.quality = QualityCheck(threshold)
        self.chains = {**DEFAULT_CHAINS, **(chains or {})}
        self.estimator = estimator or TokenEstimator()
        if strategies is None:
            self.strategy_sets = dict(DEFAULT_STRATEGY_SETS)
        elif strategies and isinstance(next(iter(strategies.values())), dict):
            self.strategy_sets = {**DEFAULT_STRATEGY_SETS, **strategies}  # 类型 -> 策略集
        else:
            # 传入单一策略集时，对所有内容类型生效
            self.strategy_sets = {
                **DEFAULT_STRATEGY_SETS,
                **{kind: strategies for kind in self.chains},
            }

    def _replay(
        self,
        text: str,
        chain: list[str],
        strategies: dict[str, CompressionStrategy],
    ) -> tuple[str, list[str]]:
        """按策略链顺序执行，返回压缩文本与实际应用的策略名列表。"""
        current = text
        applied: list[str] = []
        for name in chain:
            if name not in strategies:
                raise ValueError(f"未注册的策略: {name}")
            current = strategies[name].compress(current).text
            applied.append(name)
        return current, applied

    def compress(self, text: str, content_type: str = "auto") -> CompressionResult:
        """执行压缩；质检不达标时自动回退到更温和的策略链。"""
        kind = detect_content_type(text) if content_type == "auto" else content_type
        chain = list(self.chains.get(kind, self.chains["generic"]))
        strategies = self.strategy_sets.get(kind, self.strategy_sets["generic"])
        rejected: list[str] = []

        candidate, applied = self._replay(text, chain, strategies)
        check = self.quality.check(text, candidate)

        while not check.passed and len(chain) > 1:
            rejected.append(" -> ".join(chain))
            chain = chain[:-1]  # 末尾策略通常最激进，优先移除
            candidate, applied = self._replay(text, chain, strategies)
            check = self.quality.check(text, candidate)

        report = SavingsReport.build(text, candidate, self.estimator)
        return CompressionResult(
            original_text=text,
            compressed_text=candidate,
            content_type=kind,
            strategies=applied,
            quality=check,
            report=report,
            fallback_used=bool(rejected),
            rejected_chains=rejected,
        )
