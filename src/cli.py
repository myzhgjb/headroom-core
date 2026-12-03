"""CLI 演示入口：一条命令展示三类内容的压缩、质检与节省核算。

用法：
  python -m src.cli demo     # 跑完整演示（日志 / RAG / 工具输出）
  python -m src.cli detect   # 只看内容类型自动识别
"""

from __future__ import annotations

import sys

from .pipeline import CompressorPipeline, detect_content_type
from .tokenizer import TokenEstimator

# 样例一：带时间戳、重复报错与汇总指标的服务日志
LOG_SAMPLE = """[2026-11-01 09:00:01] INFO  service=gateway 启动完成
[2026-11-01 09:00:02] INFO  config loaded workers=8 timeout=30s
[2026-11-01 09:00:03] WARN  rate_limit=1000rpm 接近阈值
[2026-11-01 09:00:04] INFO  request id=req-1001 latency=120ms
[2026-11-01 09:00:05] INFO  request id=req-1002 latency=98ms
[2026-11-01 09:00:06] INFO  request id=req-1003 latency=143ms
[2026-11-01 09:00:07] INFO  request id=req-1004 latency=110ms
[2026-11-01 09:00:08] INFO  cache hit ratio=0.87
[2026-11-01 09:00:09] ERROR upstream timeout retry=1 url=https://api.example.com/v1/chat
[2026-11-01 09:00:09] ERROR upstream timeout retry=1 url=https://api.example.com/v1/chat
[2026-11-01 09:00:09] ERROR upstream timeout retry=1 url=https://api.example.com/v1/chat
[2026-11-01 09:00:10] WARN  circuit_breaker OPEN
[2026-11-01 09:00:11] INFO  fallback model=qwen-turbo
[2026-11-01 09:00:12] INFO  request id=req-1005 latency=210ms
[2026-11-01 09:00:13] INFO  recovered, connection ok
[2026-11-01 09:00:14] INFO  total_requests=1543 errors=2 success_rate=99.87%
"""

# 样例二：检索返回的 RAG 块，其中两块完全重复
RAG_SAMPLE = """[DOC-101] chunk=1 score=0.92 标题：上下文压缩的价值
LLM 上下文窗口有限，长文档会显著增加 token 成本与响应延迟。
[DOC-102] chunk=2 score=0.88 标题：去重策略
重复段落是 RAG 检索的常见噪声，去重可节省大量 token。
[DOC-103] chunk=3 score=0.81 标题：结构化摘要
保留关键句与数字指标，能把长回答压缩到原来的三分之一。
[DOC-101] chunk=1 score=0.92 标题：上下文压缩的价值
LLM 上下文窗口有限，长文档会显著增加 token 成本与响应延迟。
[DOC-102] chunk=2 score=0.88 标题：去重策略
重复段落是 RAG 检索的常见噪声，去重可节省大量 token。
[DOC-104] chunk=4 score=0.76 标题：保真度约束
压缩后必须保留错误码与数值，否则结论不可信。
[DOC-105] chunk=5 score=0.71 标题：费用估算
按每百万 token 3 美元估算，节省 70% 即省下 70% 的成本。
[DOC-101] chunk=1 score=0.92 标题：上下文压缩的价值
LLM 上下文窗口有限，长文档会显著增加 token 成本与响应延迟。
"""

# 样例三：测试工具输出，含命令、进度与失败行
TOOL_SAMPLE = """$ python -m pytest tests/ -q
collecting ... collected 128 items
tests/test_api.py .................... [ 15%]
tests/test_gateway.py ................. [ 30%]
tests/test_pricing.py ................. [ 45%]
tests/test_router.py .................. [ 60%]
tests/test_budget.py .............FF... [ 75%]
tests/test_logger.py .................. [ 90%]
tests/test_registry.py ................. [100%]
WARNING: deprecated API used at src/legacy.py:42
WARNING: fixture 'tmp_path' redefined in conftest.py
INFO: coverage data written to .coverage
ERROR tests/test_budget.py::test_reject - AssertionError: expected 0.5 got 0.6
ERROR tests/test_budget.py::test_charge - AssertionError: spent=0.0
short test summary info: 2 failed, 126 passed in 3.21s
exit code=1 failed=2 passed=126 duration=3.21s
"""


def preview(text: str, lines: int = 3) -> str:
    """取前几行非空内容作为终端预览，单行不超过 64 字。"""
    picked = [line.strip() for line in text.splitlines() if line.strip()][:lines]
    return "\n".join(
        "    " + (line[:64] + ("…" if len(line) > 64 else "")) for line in picked
    )


def demo() -> None:
    print("=" * 60)
    print("Headroom mini - LLM 上下文压缩演示")
    print("=" * 60)

    pipeline = CompressorPipeline()
    estimator = TokenEstimator()
    cases = [
        ("长日志", LOG_SAMPLE),
        ("重复 RAG 块", RAG_SAMPLE),
        ("工具输出", TOOL_SAMPLE),
    ]
    results = []

    for index, (label, text) in enumerate(cases, 1):
        result = pipeline.compress(text, content_type="auto")
        results.append((label, result))
        print(f"\n[{index}] {label}：自动识别类型 = {result.content_type}")
        print(f"  策略链: {' → '.join(result.strategies)}")
        if result.fallback_used:
            print(f"  质检回退: 已放弃 {' ; '.join(result.rejected_chains)}")
        print(f"  保真度: {result.quality.fidelity:.1%} "
              f"({result.quality.kept}/{result.quality.total})  {result.quality.reason}")
        print(result.report.render())
        print("  压缩后预览:")
        print(preview(result.compressed_text))

    # 汇总：把三类内容当作一次批量请求，核算总体节省
    print("\n[4] 汇总节省报告")
    print("  类别          原始  压缩  节省率  保真   策略")
    total_before = total_after = 0
    for label, result in results:
        print(f"  {label:<12} {result.report.original_tokens:>4}  "
              f"{result.report.compressed_tokens:>4}  "
              f"{result.report.saving_rate:>6.1%}  "
              f"{result.quality.fidelity:>5.1%}  "
              f"{'+'.join(result.strategies)}")
        total_before += result.report.original_tokens
        total_after += result.report.compressed_tokens
    overall = estimator.estimate("".join(text for _, text in cases))
    saved = max(0, total_before - total_after)
    print(f"  合计: {total_before} → {total_after} token，省 {saved} "
          f"({saved / total_before:.1%})")
    print(f"  估算费用: ${total_before * 3 / 1_000_000:.6f} → "
          f"${total_after * 3 / 1_000_000:.6f}")
    print(f"  (独立估算全文 {overall} token，分段统计因边界效应略有差异)")
    print("\n提示：以上全部由纯标准库启发式估算，无网络请求。")


def detect() -> None:
    """展示内容类型自动识别结果。"""
    print("内容类型自动识别：")
    for label, text in [("长日志", LOG_SAMPLE), ("重复 RAG 块", RAG_SAMPLE), ("工具输出", TOOL_SAMPLE)]:
        print(f"  {label:<12} → {detect_content_type(text)}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if cmd == "demo":
        demo()
    elif cmd == "detect":
        detect()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
