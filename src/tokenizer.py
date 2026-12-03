"""纯标准库 token 估算器。

真实 LLM 的 tokenizer（如 tiktoken）依赖词表文件。本项目改用一套可解释的启发式
规则做离线估算：中文按字（约 1.3 token/字），英文与数字按 4 字符/token，
标点与符号按 0.3 token 计。误差通常在 ±20% 内，足以做「压缩节省率」的相对比较。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 命名分组便于区分片段类型：CJK 单字 / 英文单词 / 数字串 / 其它符号
_TOKEN_RE = re.compile(
    r"(?P<cjk>[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af])"
    r"|(?P<word>[A-Za-z]+)"
    r"|(?P<num>\d+(?:[.,]\d+)*)"
    r"|(?P<other>\S)"
)


@dataclass
class TokenBreakdown:
    """token 构成明细，便于解释估算来源。"""

    cjk: int = 0
    words: int = 0
    numbers: int = 0
    others: int = 0
    total: int = 0


class TokenEstimator:
    """可配置的启发式 token 估算器（零依赖、可复现）。"""

    def __init__(
        self,
        cjk_weight: float = 1.3,
        chars_per_token: float = 4.0,
        symbol_weight: float = 0.3,
    ):
        if cjk_weight <= 0 or chars_per_token <= 0 or symbol_weight < 0:
            raise ValueError("估算权重必须为正数")
        self.cjk_weight = cjk_weight
        self.chars_per_token = chars_per_token
        self.symbol_weight = symbol_weight

    def _analyze(self, text: str) -> tuple[int, int, int, int]:
        """返回 (CJK 字符数, 英文字母数, 数字字符数, 其它符号数)。"""
        cjk = words = numbers = others = 0
        for match in _TOKEN_RE.finditer(text or ""):
            kind = match.lastgroup
            frag = match.group(0)
            if kind == "cjk":
                cjk += 1
            elif kind == "word":
                words += len(frag)
            elif kind == "num":
                numbers += len(frag)
            else:
                others += 1
        return cjk, words, numbers, others

    def estimate(self, text: str) -> int:
        """估算文本的 token 数（四舍五入，最少 0）。"""
        cjk, words, numbers, others = self._analyze(text)
        raw = (
            cjk * self.cjk_weight
            + (words + numbers) / self.chars_per_token
            + others * self.symbol_weight
        )
        return max(0, int(round(raw)))

    def breakdown(self, text: str) -> TokenBreakdown:
        """给出分类明细，total 字段与 estimate 结果一致。"""
        cjk, words, numbers, others = self._analyze(text)
        return TokenBreakdown(
            cjk=int(round(cjk * self.cjk_weight)),
            words=int(round(words / self.chars_per_token)),
            numbers=int(round(numbers / self.chars_per_token)),
            others=int(round(others * self.symbol_weight)),
            total=self.estimate(text),
        )
