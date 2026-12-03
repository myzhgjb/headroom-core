"""节省报告：压缩前后的 token 对比、节省率与估算费用节省。

费用按「美元 / 百万 token」单价估算，默认取中档模型输入价 $3/1M，
数值只用于相对比较，不代表任何具体厂商的账单。
"""

from __future__ import annotations

from dataclasses import dataclass

from .tokenizer import TokenEstimator

DEFAULT_PRICE_PER_MILLION = 3.0


@dataclass
class SavingsReport:
    """一次压缩的节省核算结果。"""

    original_tokens: int
    compressed_tokens: int
    saved_tokens: int
    saving_rate: float
    original_cost_usd: float
    compressed_cost_usd: float
    saved_cost_usd: float
    price_per_million: float = DEFAULT_PRICE_PER_MILLION

    @classmethod
    def build(
        cls,
        original: str,
        compressed: str,
        estimator: TokenEstimator | None = None,
        price_per_million: float = DEFAULT_PRICE_PER_MILLION,
    ) -> "SavingsReport":
        """基于估算器构造报告；节省率与费用均由 token 差值推导。"""
        est = estimator or TokenEstimator()
        before = est.estimate(original)
        after = est.estimate(compressed)
        saved = max(0, before - after)
        rate = saved / before if before else 0.0
        cost_before = before * price_per_million / 1_000_000
        cost_after = after * price_per_million / 1_000_000
        return cls(
            original_tokens=before,
            compressed_tokens=after,
            saved_tokens=saved,
            saving_rate=rate,
            original_cost_usd=cost_before,
            compressed_cost_usd=cost_after,
            saved_cost_usd=max(0.0, cost_before - cost_after),
            price_per_million=price_per_million,
        )

    def render(self) -> str:
        """渲染为便于打印的三行摘要。"""
        return "\n".join(
            [
                f"  Token:   {self.original_tokens} → {self.compressed_tokens} (省 {self.saved_tokens})",
                f"  节省率:  {self.saving_rate:.1%}",
                f"  费用:    ${self.original_cost_usd:.6f} → ${self.compressed_cost_usd:.6f} "
                f"(省 ${self.saved_cost_usd:.6f})",
            ]
        )
