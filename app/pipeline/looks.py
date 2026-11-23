"""视觉包(look):一个项目从头到尾的画面包装。

剪辑重构阶段 1(2026-11-23)起只有一套:**博主风**(`blogger`),对标抖音头部说车号 ——
满屏调色实拍、粗斜体描边大字、白字无底字幕、纸面整屏图表、换章章节卡。整片由 Remotion 合成
(`edit/edl.py` 编时间线,`remotion/src/edit/` 画),颜色经 `edit.project.theme_of` 交给 Remotion。

以前的 hud / cinema / blueprint / editorial / lite / commercial 六套随旧合成一起退役;
老项目 variant 里存的旧 id 读出来一律是博主风(`get` 不认识的 id 回到默认)。

字段还被这些地方读:

==============  ==============================================================
accent 等配色   Remotion 主题(theme_of)、封面、逐拍兜底数据卡(cards.py)
subs / sub_*    ASS 字幕(narration 写 subtitles.ass,预览 / 兜底用)
concept         概念动画模版(没单独选过模版时用它)
bgm / sfx       剪辑 v2 配乐和音效(config.bgm_on / sfx_on)
broll_cycle     分镜 broll 拍样式的轮换
==============  ==============================================================

渲染按项目串行,所以用 contextvar 记"当前 look",绘制函数读 `looks.current()`。
"""
from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]


def mix(base: RGB, ink: RGB, t: float) -> RGB:
    """两个颜色按比例混成不透明实色(PIL 直接写像素,不做 alpha 混合)。"""
    return tuple(int(round(base[i] + (ink[i] - base[i]) * t)) for i in range(3))  # type: ignore[return-value]


@dataclass(frozen=True)
class Look:
    id: str
    label: str
    blurb: str
    #: 主强调色(大字、章节号、字幕关键词)
    accent: RGB
    # ---- 数据卡(逐拍兜底卡 cards.py;Remotion 图表只取 card_accent_b 当第二强调色)----
    card_bg_top: RGB = (14, 15, 18)
    card_bg_bottom: RGB = (30, 32, 38)
    card_panel: RGBA = (255, 255, 255, 14)
    card_text: RGB = (246, 244, 238)
    card_muted: RGB = (160, 164, 172)
    card_accent: RGB = (255, 200, 30)
    card_accent_b: RGB = (80, 176, 255)
    card_rule: RGBA = (255, 255, 255, 32)
    #: 正文背景视频优先:能裁掉台标的第三方视频也和一方视频同档、排在静图前面
    video_first: bool = True
    #: 分镜节奏检查把 panel 拍也算信息拍(rhythm.blockers):Remotion 把它画成整屏图表或大字
    panel: bool = True
    #: 逐拍兜底画面里实拍加缓推(Remotion 合成另有运镜,一般不用)
    cam_push: bool = False
    #: 成片混入音效(换章 whip、大字落定、钩子收尾,见 sfx.py / config.sfx_on)
    sfx: bool = True
    #: 剪辑 v2 配乐:按情绪选曲、drop 对钩子收尾、换章切点吸拍(edit/music.py,config.bgm_on)
    bgm: bool = True
    #: 配乐从这几种情绪里挑(bgm_source.MOODS 的词);空 = 不限
    bgm_moods: tuple[str, ...] = ()
    # ---- ASS 字幕:outline = 白字描边无底;box = 半透明黑底条;band = 色块底 ----
    subs: str = "outline"
    #: ASS 颜色(&HAABBGGRR)
    sub_text: str = "&H00F4F8FA"
    sub_box: str = "&H80000000"
    # ---- 其它 ----
    concept: str = "cinema"
    bgm_genres: tuple[str, ...] = ()
    #: broll 拍的样式轮换顺序;空 = explainer 默认
    broll_cycle: tuple[str, ...] = ("plain",)
    #: 封面强调色
    cover_accent: RGB | None = None
    #: Remotion 主题的附加项:grade(素材调色 LUT)、chart_bg(图表底 paper / dark)、
    #: chart_accent / chart_accent2(纸面图表上的强调色:亮黄在米白纸上看不清)
    extra: Mapping[str, Any] = field(default_factory=dict)


DEFAULT = "blogger"

LOOKS: dict[str, Look] = {lk.id: lk for lk in (
    Look(
        "blogger", "博主风", "满屏调色实拍、粗斜体大字、白字无底字幕、纸面整屏图表;对标抖音头部说车号",
        accent=(255, 200, 30),
        bgm_moods=("科技", "热血"), bgm_genres=("tech", "cinematic"), cover_accent=(255, 200, 30),
        extra={"grade": "commercial", "chart_bg": "paper",
               "chart_accent": (222, 62, 30), "chart_accent2": (30, 92, 168)},
    ),
)}

#: 当前 look。存对象而不是 id:测试可以 `use(dataclasses.replace(current(), ...))` 换单个字段
_ACTIVE: contextvars.ContextVar[Look | None] = contextvars.ContextVar("look", default=None)


def get(look_id: str | None) -> Look:
    """按 id 取;老项目存的已退役 id(hud / lite / commercial ...)回到默认。"""
    return LOOKS.get(str(look_id or ""), LOOKS[DEFAULT])


def current() -> Look:
    return _ACTIVE.get() or LOOKS[DEFAULT]


@contextlib.contextmanager
def use(look: str | Look | None) -> Iterator[Look]:
    """在这段代码里把 look 设成当前 look。"""
    lk = look if isinstance(look, Look) else get(look)
    token = _ACTIVE.set(lk)
    try:
        yield lk
    finally:
        _ACTIVE.reset(token)


def of_variant(variant: Mapping[str, Any] | None) -> Look:
    return get((variant or {}).get("look"))


def of_project(project_id: str) -> Look:
    """项目的视觉包(存在 projects.variant 里)。"""
    import json

    from .. import db

    raw = (db.get_project(project_id) or {}).get("variant") or "{}"
    try:
        variant = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        variant = {}
    return of_variant(variant if isinstance(variant, dict) else {})


def pick(project_id: str, recent: Iterable[Mapping[str, Any]] = (), chosen: str | None = None) -> str:
    """给新项目定 look。只有一套,指定了别的 id 就报错(说清可选什么)。"""
    if chosen and chosen not in LOOKS:
        raise ValueError(f"视觉包可选:{'、'.join(lk.label for lk in LOOKS.values())}")
    return chosen or DEFAULT


def options() -> list[dict[str, str]]:
    return [{"id": lk.id, "label": lk.label, "blurb": lk.blurb, "concept": lk.concept}
            for lk in LOOKS.values()]
