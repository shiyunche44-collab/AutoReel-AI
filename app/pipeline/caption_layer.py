"""字幕切句 + Remotion 运行环境。

 - `build_layer`:字幕 cue 切成短句(每条至多 `limit` 字)、可选标出关键词,写成 Remotion 的字幕 props;
   剪辑 v2 时间线的字幕由它出(`edit.project.captions_for`)。
 - `available` / `browser` / `_env`:Remotion CLI 能不能跑、用哪个浏览器、子进程环境
   (整片合成 `edit/render.py` 用)。

以前这里还把字幕单独渲成透明 webm 叠在旧合成上(`Layer` 组件);旧合成退役后一起删了。
"""
from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .. import config

_log = logging.getLogger(__name__)

REMOTION_DIR = Path(__file__).resolve().parents[2] / "remotion"
_CLI = Path("node_modules") / "@remotion" / "cli" / "remotion-cli.js"
#: 单条显示字幕的字数上限(对标中位约 9 字,留一点余量)
MAX_CHARS = 12

#: 关键词:数字(带单位)、车型/配置代号(YU7、L2、800V)
_HOT = re.compile(
    r"\d[\d,.]*\s*(?:万元?|公里|千米|km|kWh|kW|kw|度|秒|分钟|马力|匹|牛米|N·m|英寸|mm|毫米|米|吨|kg|%|倍|个|颗|款|V|A|T)?"
    r"|[A-Za-z][A-Za-z0-9\-]*\d[A-Za-z0-9\-]*|[A-Z]{2,}"
)
_BREAKS = "，。！？；、,.!?;：:"


def split_cue(text: str, limit: int = MAX_CHARS) -> list[str]:
    """一句话切成不超过 `limit` 字的短句:先按标点切,仍超长的就近对半切。"""
    text = (text or "").strip()
    if not text:
        return []
    parts: list[str] = []
    buf = ""
    for i, ch in enumerate(text):
        # 小数点 / 千分位("3.23"、"1,200")不是断句点
        inside_number = (ch in ".,:" and 0 < i < len(text) - 1
                         and text[i - 1].isdigit() and text[i + 1].isdigit())
        if ch in _BREAKS and not inside_number:
            if buf.strip():
                parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    out: list[str] = []
    for p in parts:
        while len(p) > limit:
            n = _cut_at(p, -(-len(p) // -(-len(p) // limit)), limit)  # 均分,不留孤字
            out.append(p[:n])
            p = p[n:]
        out.append(p)
    return [p for p in out if p]


def _token(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch in ".%-+")


def _cut_at(p: str, n: int, limit: int) -> int:
    """对半切的位置落在数字 / 英文代号中间("2.5|K"),或者把数字和单位拆开("593公|里")时,
    挪到最近的词边界(不超过 `limit`)。"""
    spans = [(m.start(), m.end()) for m in _HOT.finditer(p) if m.end() - m.start() > 1]

    def ok(j: int) -> bool:
        if any(a < j < b for a, b in spans):
            return False
        return not (_token(p[j - 1]) and _token(p[j]))
    if ok(n):
        return n
    for d in range(1, limit):
        for j in (n - d, n + d):
            if 2 <= j <= limit and j < len(p) and ok(j):
                return j
    return n


def mark_words(text: str) -> list[dict[str, Any]]:
    """一条短句 → [{text, hot, at}]:`at` 是该词在句内的字符起点占比(0~1),用来对齐弹出时间。"""
    words: list[dict[str, Any]] = []
    pos = 0
    n = max(1, len(text))
    for m in _HOT.finditer(text):
        if m.start() > pos:
            words.append({"text": text[pos:m.start()], "hot": False, "at": pos / n})
        words.append({"text": m.group(0), "hot": True, "at": m.start() / n})
        pos = m.end()
    if pos < len(text):
        words.append({"text": text[pos:], "hot": False, "at": pos / n})
    return words


def build_layer(cues: Sequence[Mapping[str, Any]], size: tuple[int, int], fps: int,
                accent: tuple[int, int, int], *, duration: float | None = None,
                limit: int = MAX_CHARS, hot: bool = True, chars: bool = False) -> dict[str, Any]:
    """字幕 cue(旁白每句一条)→ Remotion props。长句切短(每条至多 `limit` 字),时间按字数比例分。
    `hot=False`:不标关键词(整条一个词,剪辑 v2 的白字字幕用)。
    `chars=True`:量过逐字时刻(`char_t`)的句子,每条再带 `ct`(每个字念出的秒数,相对这一条的
    `start`),给逐字点亮字幕用;没量过的不带(画面上整条照常白字,不按字数瞎估)。"""
    shown: list[dict[str, Any]] = []
    for cue in cues:
        start, end = float(cue["start"]), float(cue["end"])
        pieces = split_cue(str(cue.get("text") or ""), limit)
        total = sum(len(p) for p in pieces)
        if not pieces or end <= start or total <= 0:
            continue
        char_t = cue.get("char_t")
        text = str(cue.get("text") or "")
        if not (char_t and len(char_t) == len(text)):
            char_t = None  # 没量过,或改字后长度对不上:按字数比例估
        pos = 0
        spans = []
        for p in pieces:
            at = text.find(p, pos)
            at = pos if at < 0 else at
            spans.append(at)
            pos = at + len(p)
        t = start
        for k, p in enumerate(pieces):
            d = (end - start) * len(p) / total
            if char_t:
                t = start + char_t[spans[k]]
                nxt = start + char_t[spans[k + 1]] if k + 1 < len(pieces) else end
                d = max(0.05, nxt - t)
            words = []
            for w in (mark_words(p) if hot else [{"text": p, "hot": False, "at": 0.0}]):
                if char_t:
                    ws = start + char_t[min(len(text) - 1, spans[k] + round(w["at"] * len(p)))]
                else:
                    ws = t + w["at"] * d
                words.append({**w, "start": round(max(t, ws), 3)})
            for w in words:
                w.pop("at")
            row: dict[str, Any] = {"start": round(t, 3), "end": round(t + d, 3), "words": words}
            if chars and char_t:
                base = char_t[spans[k]]
                row["ct"] = [round(max(0.0, char_t[spans[k] + j] - base), 3) for j in range(len(p))]
            shown.append(row)
            t += d
    end_all = max((c["end"] for c in shown), default=0.0)
    return {
        "width": size[0], "height": size[1], "fps": fps,
        "duration": round(duration if duration else end_all + 0.1, 3),
        "cues": shown,
        "style": {"accent": "#{:02X}{:02X}{:02X}".format(*accent)},
    }


def browser() -> str:
    """渲染用的浏览器:配置的那个还在就用它,否则退回本机 Chrome / Edge(.env 里的路径可能已失效)。"""
    for cand in (config.MOTION_BROWSER, *config._BROWSER_CANDIDATES):
        if cand and Path(cand).is_file():
            return str(cand)
    return ""


def available() -> tuple[bool, str]:
    """能不能渲:Node 22+、依赖装好了、有浏览器。返回 (可用, 说明)。"""
    if os.getenv("REMOTION_LAYER", "1").strip().lower() in ("0", "false", "off"):
        return False, "REMOTION_LAYER=0,已关闭"
    if not config.motion_node():
        return False, f"找不到 Node {config.MOTION_NODE_MIN}+"
    if not (REMOTION_DIR / _CLI).is_file():
        return False, "remotion/ 依赖没装:在 remotion/ 下 npm install"
    if not browser():
        return False, "未找到 Chrome / Edge,请在 .env 配 HYPERFRAMES_BROWSER_PATH"
    return True, "Remotion 可用"


def _env() -> dict[str, str]:
    env = dict(os.environ, REMOTION_TELEMETRY="off", NO_COLOR="1")
    node = config.motion_node()
    if node:
        env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
    if config.FFMPEG_PATH:
        env["PATH"] = str(config.FFMPEG_PATH.parent) + os.pathsep + env["PATH"]
    return env


