# Headroom mini — LLM 上下文压缩（核心功能精简实现）

> 用 Python 标准库复刻 Headroom 的四项核心能力：**Token 估算 / 多策略压缩 / 保真度质检回退 / 节省核算**。零第三方依赖，开箱即跑。

本项目是「AI 企业提效开源项目拆解」系列的实现项目。它不追求复刻原项目的全部功能，而是把最值得学习的架构内核抽出来，做成一个人人能读懂、能运行、能改的完整实现。

## 一、它解决什么问题

把日志、RAG 检索块、工具输出塞进 LLM 上下文时，大量重复与低价值内容会变成真金白银的账单：

| 痛点 | 本项目的解法 |
| --- | --- |
| 不知道一段文本到底占多少 token | `TokenEstimator` 用启发式规则离线估算，中英文分别处理 |
| 重复日志 / 重复检索块浪费上下文 | `DedupStrategy` 按行去重，保留顺序 |
| 长文本裁掉关键信息，结论不可信 | `QualityCheck` 检查数值/错误码/URL 保留率，不达标自动回退 |
| 省了多少 token、多少钱说不清 | `SavingsReport` 输出前后对比、节省率与费用估算 |

## 二、核心架构

```
  原始上下文（日志 / RAG 块 / 工具输出）
                  │
                  ▼
        detect_content_type()  识别内容类型
                  │
                  ▼
        CompressorPipeline     按类型选策略链
                  │
        ┌─────────┼─────────┐
        ▼         ▼         ▼
      dedup    summary   priority-filter   truncate
      (去重)   (结构化摘要)  (重要度过滤)    (截断)
        └─────────┼─────────┘
                  ▼
        QualityCheck  保真度 >= 阈值 ?
             │                │
           通过            不达标 → 移除末尾策略，回退重试
                  ▼
        SavingsReport  token 对比 / 节省率 / 费用
```

关键设计：

- **策略是纯函数式的小变换器**：每个策略只做一件事，输入输出都是字符串，因此可以任意组合成管道，也便于单独测试。
- **按内容类型配不同强度**：日志允许激进截断（节省约 48%），RAG 块以摘要为主（必须保住 score 数值），工具输出先过滤再截断（保住 ERROR 行）。
- **保真度只比对硬信息**：数值、百分比、错误码、大写标识、URL。不把整行当关键事实，避免「删掉一行普通日志」被误判为信息丢失。
- **回退是「去掉最激进的策略」**：质检不通过时，从链尾逐步移除策略并重放，直到达标或只剩最温和的一个策略。
- **估算而非精确计费**：默认 $3 / 1M token 的中档输入价，数值用于相对比较，不代表任何厂商账单。

## 三、目录结构

```
headroom/
├── src/
│   ├── __init__.py
│   ├── tokenizer.py    # TokenEstimator：中英文分别估算 token
│   ├── strategies.py   # 4 种压缩策略 + 注册表
│   ├── quality.py      # QualityCheck：关键事实抽取与保真度判定
│   ├── report.py       # SavingsReport：节省率与费用核算
│   ├── pipeline.py     # CompressorPipeline：选链/执行/回退
│   └── cli.py          # 命令行演示入口
├── tests/
│   ├── test_pipeline.py    # 17 项单元测试
│   └── make_screenshots.py # 截图生成脚本
├── screenshots/
│   ├── 01-cli-demo.png
│   └── 02-unit-tests.png
└── README.md
```

## 四、运行过程（本人实测，Windows + Python 3.13）

### 环境要求

仅 Python 3.8+，无需 pip 安装任何包。生成截图时才需要 Pillow（可选）。

### 步骤 1：运行核心能力演示

```bash
cd headroom
python -m src.cli demo
```

实际输出见截图 `screenshots/01-cli-demo.png`：

![CLI 演示](screenshots/01-cli-demo.png)

演示依次验证三件事：

1. **长日志**：自动识别为 `log`，策略链 `dedup → truncate`，245 → 127 token，节省 **48.2%**，保真度 74.4% 达标
2. **重复 RAG 块**：识别为 `rag`，激进链 `summary → priority-filter` 保真度不足被回退为 `summary`，369 → 267 token，节省 **27.6%**，保真度 94.7%
3. **工具输出**：识别为 `tool`，策略链 `priority-filter → truncate`，保住 ERROR 行，186 → 122 token，节省 **34.4%**
4. 三类合计 800 → 516 token，整体节省 **35.5%**，估算费用 $0.002400 → $0.001548

### 步骤 2：运行单元测试

```bash
python -m unittest discover -s tests -v
```

实际输出见截图 `screenshots/02-unit-tests.png`：

![单元测试](screenshots/02-unit-tests.png)

17 项测试覆盖 token 估算（空串/中文/英文/明细/非法配置）、4 种压缩策略、未知策略报错、关键事实抽取、质检通过与拒绝、空结果拒绝、内容类型识别、日志压缩、RAG 回退、低质量强制回退、节省率与费用核算，全部通过。

### 步骤 3：只看内容类型识别

```bash
python -m src.cli detect
```

实测输出：

```text
内容类型自动识别：
  长日志         → log
  重复 RAG 块    → rag
  工具输出       → tool
```

识别规则是关键词命中数 + 强特征加权：`$ ` / `exit code` 优先判定为工具输出，`[DOC-` / `score=` 优先判定为 RAG 块。

### 步骤 4：重新生成截图（可选）

```bash
pip install pillow
python tests/make_screenshots.py
```

## 五、接入真实场景

默认演示文本是内置的。要接自己的数据或更精确的 tokenizer，只需替换两处：

```python
from src.pipeline import CompressorPipeline
from src.tokenizer import TokenEstimator
from src.strategies import DedupStrategy, TruncateStrategy

# 1) 自定义 token 估算权重（或封装 tiktoken，只要提供 estimate 方法）
estimator = TokenEstimator(cjk_weight=1.5, chars_per_token=4)

# 2) 自定义策略强度与策略链（strategies 支持「类型 -> 策略集」结构）
pipeline = CompressorPipeline(
    threshold=0.8,
    estimator=estimator,
    chains={"log": ["dedup", "truncate"]},
    strategies={
        "log": {
            "dedup": DedupStrategy(),
            "truncate": TruncateStrategy(max_chars=2000),
        },
    },
)
result = pipeline.compress(your_text, content_type="log")
print(result.report.render())
```

> 真实生产环境应把 `TokenEstimator` 换成目标模型的官方 tokenizer，保真度阈值也应按业务容忍度调整。

## 六、和原版 Headroom 的差距

这是教学向精简实现，刻意省略了：真实 tokenizer 词表、语义相似度保真度评估、多轮迭代压缩、结构化 JSON/YAML 专用策略、异步批量处理、服务化 API 与 UI。保留的是最核心的设计思想——**可组合策略 + 质检回退 + 节省可观测**。这些代码量约 500 行，适合作为理解上下文压缩类项目的入口。

## 七、许可

MIT — 可自由使用、修改、商用。
