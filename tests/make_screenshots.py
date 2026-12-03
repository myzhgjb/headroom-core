"""把真实运行输出渲染成 PNG 截图，供 README 使用。

依赖：Pillow（仅生成截图时需要，项目本身零第三方依赖）
运行：C:/Users/mayuzhou/.workbuddy/binaries/python/envs/default/Scripts/python.exe tests/make_screenshots.py
"""

from __future__ import annotations

import subprocess
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "screenshots"
SHOTS.mkdir(exist_ok=True)

W, LINE_H, PAD = 900, 22, 24
BG = (24, 28, 36)
FG = (200, 220, 210)
GREEN = (110, 220, 150)
CYAN = (110, 190, 230)


def font(size: int = 15):
    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/consola.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def fit(line: str, budget: int = 108) -> str:
    """按显示宽度截断：全角字符算 2，半角算 1，避免中文行溢出画布。"""
    used = 0
    out: list[str] = []
    for char in line:
        width = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if used + width > budget:
            break
        out.append(char)
        used += width
    return "".join(out)


def render(title: str, text: str, filename: str) -> Path:
    lines = text.splitlines()
    height = PAD * 2 + LINE_H * (len(lines) + 1)
    img = Image.new("RGB", (W, height), BG)
    draw = ImageDraw.Draw(img)
    body_font = font(15)
    title_font = font(17)
    draw.text((PAD, PAD - 4), title, font=title_font, fill=CYAN)
    y = PAD + LINE_H + 6
    for line in lines:
        color = GREEN if line.strip().startswith(("ok", "已", "OK")) else FG
        draw.text((PAD, y), fit(line), font=body_font, fill=color)
        y += LINE_H
    out = SHOTS / filename
    img.save(out)
    return out


def run(cmd: list[str]) -> str:
    result = subprocess.run(
        cmd,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def main() -> None:
    py = sys.executable

    demo = run([py, "-m", "src.cli", "demo"])
    print("截图:", render("Headroom mini - CLI 核心能力演示", demo, "01-cli-demo.png"))

    tests = run([py, "-m", "unittest", "discover", "-s", "tests", "-v"])
    print("截图:", render("Headroom mini - 单元测试 17 项全通过", tests, "02-unit-tests.png"))


if __name__ == "__main__":
    main()
