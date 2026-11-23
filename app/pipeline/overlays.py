"""叠字用的数字工具:从参数值里拆出数字、按进度出滚动中的数字。

旧合成在逐拍成品上画的面板、大字、章节条、角标都已退役(剪辑重构阶段 1):
叠加层统一由 Remotion 画(`remotion/src/edit/*`,刀表在 `edit/edl.py`)。
"""
from __future__ import annotations

#: "4D 毫米波""5G""8K" 里的一位数是名字不是参数,不拿来滚动
_NUM_RE = r"-?(?!\d[DGK](?![A-Za-z]))\d+(?:\.\d+)?"


def split_number(value: str) -> tuple[str, float, int, str] | None:
    """"3.23 秒" → ("", 3.23, 2, " 秒")。取第一个数字;千分位逗号去掉。没有数字返回 None。"""
    import re

    text = str(value).replace(",", "")
    m = re.search(_NUM_RE, text)
    if not m:
        return None
    num = m.group(0)
    decimals = len(num.split(".")[1]) if "." in num else 0
    return text[:m.start()], float(num), decimals, text[m.end():]


def count_text(value: str, progress: float) -> str:
    """滚到 `progress`(0–1)时屏幕上显示的数字。progress=1 时与原文一字不差。"""
    parts = split_number(value)
    if parts is None or progress >= 1:
        return str(value)
    head, num, decimals, tail = parts
    return f"{head}{num * max(0.0, progress):.{decimals}f}{tail}"
