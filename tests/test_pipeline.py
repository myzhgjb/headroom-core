"""Headroom mini 单元测试：覆盖 token 估算、压缩策略、质检回退与节省核算。

运行：python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.cli import LOG_SAMPLE, RAG_SAMPLE, TOOL_SAMPLE  # noqa: E402
from src.pipeline import CompressorPipeline, detect_content_type  # noqa: E402
from src.quality import QualityCheck, extract_key_facts  # noqa: E402
from src.report import SavingsReport  # noqa: E402
from src.strategies import (  # noqa: E402
    DedupStrategy,
    PriorityFilterStrategy,
    StructuredSummaryStrategy,
    TruncateStrategy,
    build_strategy,
)
from src.tokenizer import TokenEstimator  # noqa: E402


class TestTokenEstimator(unittest.TestCase):
    def test_empty_and_cjk(self):
        estimator = TokenEstimator()
        self.assertEqual(estimator.estimate(""), 0)
        self.assertGreater(estimator.estimate("你好世界"), 0)
        # 中文约 1.3 token/字，4 个字应估到 5 左右
        self.assertEqual(estimator.estimate("你好世界"), 5)

    def test_cjk_costs_more_than_english(self):
        estimator = TokenEstimator()
        self.assertGreater(estimator.estimate("你好世界"), estimator.estimate("abcd"))

    def test_breakdown_total_matches(self):
        estimator = TokenEstimator()
        text = "hello 世界 123"
        self.assertEqual(estimator.breakdown(text).total, estimator.estimate(text))
        self.assertGreater(estimator.breakdown(text).cjk, 0)

    def test_invalid_config(self):
        with self.assertRaises(ValueError):
            TokenEstimator(cjk_weight=0)


class TestStrategies(unittest.TestCase):
    def test_truncate(self):
        text = "x" * 300
        result = TruncateStrategy(max_chars=100).compress(text)
        self.assertLessEqual(len(result.text), 100)
        self.assertIn("截断", result.text)
        self.assertGreater(result.dropped, 0)

    def test_dedup(self):
        result = DedupStrategy().compress("a\nb\nb\nc\na\n")
        self.assertEqual(result.text.splitlines(), ["a", "b", "c"])
        self.assertEqual(result.dropped, 2)

    def test_summary(self):
        text = "\n".join(f"line {i}" for i in range(30))
        result = StructuredSummaryStrategy(max_lines=5).compress(text)
        self.assertIn("结构化摘要", result.text)
        self.assertLessEqual(len(result.text.splitlines()), 6)

    def test_priority_filter(self):
        text = "\n".join(["ERROR failed"] + [f"line {i}" for i in range(9)])
        result = PriorityFilterStrategy(keep_ratio=0.5).compress(text)
        self.assertIn("ERROR failed", result.text)
        self.assertEqual(len(result.text.splitlines()), 5)

    def test_unknown_strategy(self):
        with self.assertRaises(ValueError):
            build_strategy("not-exist")


class TestQualityCheck(unittest.TestCase):
    def test_extract_key_facts(self):
        facts = extract_key_facts("ERROR timeout url=https://a.com in 42ms")
        self.assertIn("ERROR", facts)
        self.assertIn("https://a.com", facts)
        self.assertIn("42", facts)

    def test_pass_and_fail(self):
        checker = QualityCheck(threshold=0.8)
        original = "ERROR 42 url=https://a.com failed"
        self.assertTrue(checker.check(original, original).passed)
        failed = checker.check(original, "nothing here")
        self.assertFalse(failed.passed)
        self.assertGreater(failed.fidelity, -1)  # 保真度在合法区间

    def test_empty_compression_rejected(self):
        report = QualityCheck().check("some facts 123", "   ")
        self.assertFalse(report.passed)
        self.assertEqual(report.fidelity, 0.0)


class TestPipeline(unittest.TestCase):
    def test_detect_content_type(self):
        self.assertEqual(detect_content_type(LOG_SAMPLE), "log")
        self.assertEqual(detect_content_type(RAG_SAMPLE), "rag")
        self.assertEqual(detect_content_type(TOOL_SAMPLE), "tool")
        self.assertEqual(detect_content_type("一段普通文字"), "generic")

    def test_log_compression(self):
        result = CompressorPipeline().compress(LOG_SAMPLE)
        self.assertEqual(result.content_type, "log")
        self.assertEqual(result.strategies, ["dedup", "truncate"])
        self.assertTrue(result.quality.passed)
        self.assertGreater(result.report.saving_rate, 0.2)
        self.assertLess(len(result.compressed_text), len(result.original_text))

    def test_rag_fallback(self):
        result = CompressorPipeline().compress(RAG_SAMPLE)
        self.assertEqual(result.content_type, "rag")
        self.assertTrue(result.fallback_used)
        self.assertEqual(result.strategies, ["summary"])
        self.assertTrue(result.quality.passed)
        self.assertIn("summary -> priority-filter", result.rejected_chains[0])

    def test_low_quality_falls_back_to_milder_chain(self):
        pipeline = CompressorPipeline(
            threshold=0.95,
            chains={"log": ["dedup", "priority-filter"]},
            strategies={
                "dedup": DedupStrategy(),
                "priority-filter": PriorityFilterStrategy(keep_ratio=0.1),
            },
        )
        result = pipeline.compress(LOG_SAMPLE, content_type="log")
        self.assertTrue(result.fallback_used)
        self.assertEqual(result.strategies, ["dedup"])
        self.assertTrue(result.quality.passed)
        self.assertEqual(result.quality.fidelity, 1.0)

    def test_savings_report(self):
        estimator = TokenEstimator()
        report = SavingsReport.build("hello world hello", "hello", estimator)
        before = estimator.estimate("hello world hello")
        after = estimator.estimate("hello")
        self.assertEqual(report.original_tokens, before)
        self.assertEqual(report.compressed_tokens, after)
        self.assertEqual(report.saved_tokens, before - after)
        self.assertAlmostEqual(report.saving_rate, (before - after) / before)
        self.assertAlmostEqual(
            report.saved_cost_usd,
            report.original_cost_usd - report.compressed_cost_usd,
            places=12,
        )


if __name__ == "__main__":
    unittest.main()
