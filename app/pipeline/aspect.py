"""画幅:这个项目成片是横版还是竖版。

**画幅是项目属性,不是品类属性。** 品类 YAML 里的 `aspect_ratio` 只是
「新建项目时的默认值」;真正的画幅写在 `projects.aspect` 列上,创建时定、
之后不可改(改画幅等于整片重渲)。

这个模块是画幅语义的**单一来源**:像素尺寸、字幕单行字数、产物文件名
都从这里出,别处不再各写一份。

一句话记住两条规则:

1. **两种画幅的短边都是 1080** —— 所以叠加层的字号按短边推导,横竖两版
   字号完全一致,变的只是排布(横屏左三分之一的面板 → 竖屏底部通栏)。
2. **产物按画幅命名** —— 16:9 → `output.mp4` / `cover.jpg`,
   9:16 → `output_vertical.mp4` / `cover_vertical.jpg`。一个项目只有一种
   画幅、只出一份成片;文件名带画幅只是为了一眼看出是哪种(发布层、
   下载、清理都经 `output_path` / `cover_path` 取,不再各写一份文件名)。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import config

#: 字幕单行字数。横屏 22 字、竖屏 15 字 —— 与各自的可用宽度配套
#: (1080 宽的竖屏放不下 22 个 60px 的字,一行 15 个 = 900px 刚好)。
#:
#: 这两个数是**唯一定义处**:`explainer.SUBTITLE_LINE_CHARS` 引用这里,别处不再写死。
LINE_CHARS: dict[str, int] = {
    config.LANDSCAPE: 22,
    config.PORTRAIT: 15,
}

#: 各画幅的产物文件名。发布层按平台要的画幅取对应文件。
OUTPUT_NAMES: dict[str, str] = {
    config.LANDSCAPE: "output.mp4",
    config.PORTRAIT: "output_vertical.mp4",
}
COVER_NAMES: dict[str, str] = {
    config.LANDSCAPE: "cover.jpg",
    config.PORTRAIT: "cover_vertical.jpg",
}

# --------------------------------------------------------------------------
# 按画幅取值(不依赖项目行)
# --------------------------------------------------------------------------
def normalise(aspect: str | None) -> str:
    """把任意输入归一成合法画幅。空 / 未知 → 横屏。"""
    text = (aspect or "").strip()
    return text if text in config.ASPECTS else config.LANDSCAPE


def size_for(aspect: str | None) -> tuple[int, int]:
    """画幅名 -> 像素尺寸。"""
    return config.size_for_aspect(normalise(aspect))


def line_chars_for(aspect: str | None) -> int:
    """画幅名 -> 字幕单行字数。"""
    return LINE_CHARS[normalise(aspect)]


def output_name_for(aspect: str | None) -> str:
    """画幅名 -> 成片文件名。"""
    return OUTPUT_NAMES[normalise(aspect)]


#: 封面 B(大字版)的文件名后缀;A 版沿用原文件名,B 版在扩展名前加它
COVER_B_SUFFIX = "_b"


def cover_name_for(aspect: str | None, variant: str = "a") -> str:
    """画幅名 -> 封面文件名。variant="b" 给大字版封面。"""
    name = COVER_NAMES[normalise(aspect)]
    if variant != "b":
        return name
    stem, dot, ext = name.rpartition(".")
    return f"{stem}{COVER_B_SUFFIX}{dot}{ext}"


def is_portrait_for(aspect: str | None) -> bool:
    """这个画幅是不是竖屏。"""
    return normalise(aspect) == config.PORTRAIT


# --------------------------------------------------------------------------
# 按项目取值
# --------------------------------------------------------------------------
def of(project: dict[str, Any] | None) -> str:
    """项目行 -> 画幅。

    项目行没有这一列(旧库迁移前)、或值不认识时,退回**品类的默认画幅**;
    品类也没声明就退回横屏 —— 与迁移后的默认值一致,旧项目行为零变化。
    """
    if not project:
        return config.LANDSCAPE
    raw = str(project.get("aspect") or "").strip()
    if raw in config.ASPECTS:
        return raw
    try:
        from ..categories import load_profile

        profile = load_profile(str(project.get("category") or ""))
    except Exception:  # noqa: BLE001 - 品类配置坏了不该拦住渲染
        return config.LANDSCAPE
    declared = str(profile.aspect_ratio or "").strip()
    return declared if declared in config.ASPECTS else config.LANDSCAPE


def frame_size(project: dict[str, Any] | None) -> tuple[int, int]:
    """项目行 -> 成片像素尺寸。"""
    return size_for(of(project))


def line_chars(project: dict[str, Any] | None) -> int:
    """项目行 -> 字幕单行字数。"""
    return line_chars_for(of(project))


def output_name(project: dict[str, Any] | None) -> str:
    """项目行 -> 成片文件名。"""
    return output_name_for(of(project))


def cover_name(project: dict[str, Any] | None, variant: str = "a") -> str:
    """项目行 -> 封面文件名。"""
    return cover_name_for(of(project), variant)


def is_portrait(project: dict[str, Any] | None) -> bool:
    """这个项目是不是竖屏。"""
    return is_portrait_for(of(project))


def label(aspect: str | None) -> str:
    """画幅的中文标签(给事件与界面用)。"""
    return "竖屏 9:16" if is_portrait_for(aspect) else "横屏 16:9"


# --------------------------------------------------------------------------
# 产物路径(按项目 id)
# --------------------------------------------------------------------------
def _row(project_id: str) -> dict[str, Any] | None:
    from .. import db

    return db.get_project(project_id)


def output_path(project_id: str) -> Path:
    """这个项目的成片路径。"""
    return config.project_dir(project_id) / output_name(_row(project_id))


def cover_path(project_id: str) -> Path:
    """这个项目的封面路径。"""
    return config.project_dir(project_id) / cover_name(_row(project_id))


#: 所有画幅的产物文件名 —— 清理任务要全部保留
ARTIFACT_NAMES: tuple[str, ...] = (*OUTPUT_NAMES.values(), *COVER_NAMES.values())


# --------------------------------------------------------------------------
# 竖屏全屏网格(剪辑重构阶段 2)
# --------------------------------------------------------------------------
#: 竖屏各区的纵向比例(占画面高度)。**唯一定义处**:Remotion 合成、数据卡、概念动画
#: 都从这里取坐标,不各自写比例。画面**铺满整屏**,字和数据按区叠在画面上:
#:
#: ┌ 0–7%      顶部安全区 —— 平台状态栏 / 搜索框,不放字
#: ├ 9–30%     标题区 —— 开场钩子、关键句、章节卡(不常驻)
#: ├ 16–48%    舞台 —— 机构画面这种横屏排布的虚拟舞台(16:9,1080×608)
#: ├ 48–70%    数据区 —— 大数字、参数玻璃卡
#: ├ 70–80%    字幕区
#: └ 82–100%   底部安全区 —— 抖音的文案、音乐条(约 18%),不放字
#: 右侧 12% 也是安全区(点赞评论按钮竖排在这里),字和数据不压过去。
#: `band` 是实拍画面:整屏。
PORTRAIT_ZONES: dict[str, tuple[float, float]] = {
    "safe_top": (0.0, 0.07),
    "title": (0.09, 0.30),
    "band": (0.0, 1.0),
    "stage": (0.16, 0.16 + 9 / 16 * 1080 / 1920),
    "data": (0.48, 0.70),
    "sub": (0.70, 0.80),
    "safe_bottom": (0.82, 1.0),
}
#: 左右边距与右侧安全区(占画面宽度)
PORTRAIT_MARGIN = 0.06
PORTRAIT_SAFE_RIGHT = 0.12

#: 封面(海报)仍是三段式:标题在上、整车放在中间 16:9 的画面带、主论点在下。
#: 只给 narration 的竖屏封面用,和成片版式无关。
COVER_ZONES: dict[str, tuple[float, float]] = {
    "safe_top": (0.0, 0.06),
    "title": (0.06, 0.30),
    "band": (0.30, 0.30 + 9 / 16 * 1080 / 1920),
    "data": (0.30 + 9 / 16 * 1080 / 1920, 0.80),
    "sub": (0.80, 0.90),
    "safe_bottom": (0.90, 1.0),
}


@dataclass(frozen=True)
class Zone:
    top: int
    bottom: int

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def mid(self) -> int:
        return (self.top + self.bottom) // 2


@dataclass(frozen=True)
class PortraitGrid:
    w: int
    h: int
    title: Zone
    band: Zone
    data: Zone
    sub: Zone
    #: 文字左右边界(右边界已让出平台按钮的安全区)
    left: int
    right: int
    #: 横屏排布的虚拟舞台(16:9);封面网格里等于 band
    stage: Zone | None = None

    @property
    def band_size(self) -> tuple[int, int]:
        """实拍画面的像素尺寸:成片网格是整屏,封面网格是 16:9 的画面带。"""
        return (self.w, self.band.height)

    def to_dict(self) -> dict[str, Any]:
        """给概念动画(JS)用的比例版本。"""
        return {k: [round(a, 4), round(b, 4)] for k, (a, b) in PORTRAIT_ZONES.items()} | {
            "margin": PORTRAIT_MARGIN, "safe_right": PORTRAIT_SAFE_RIGHT}


def _grid(size: tuple[int, int], zones: dict[str, tuple[float, float]], band_key: str) -> PortraitGrid:
    w, h = size

    def zone(name: str) -> Zone:
        a, b = zones[name]
        return Zone(int(round(h * a)), int(round(h * b)))

    # 16:9 的那块(封面画面带 / 成片舞台)高度取偶数且严格 16:9(1080 宽 → 608 高)
    top = int(round(h * zones[band_key][0]))
    box = Zone(top, top + int(round(w * 9 / 16 / 2)) * 2)
    return PortraitGrid(
        w=w, h=h, title=zone("title"),
        band=box if band_key == "band" else zone("band"),
        data=zone("data"), sub=zone("sub"),
        left=int(w * PORTRAIT_MARGIN), right=int(w * (1 - PORTRAIT_SAFE_RIGHT)),
        stage=box)


def portrait_grid(size: tuple[int, int] = config.PORTRAIT_SIZE) -> PortraitGrid:
    """竖屏成片网格的像素坐标:实拍整屏(`band`),机构舞台 `stage` 严格 16:9。"""
    return _grid(size, PORTRAIT_ZONES, "stage")


def cover_grid(size: tuple[int, int] = config.PORTRAIT_SIZE) -> PortraitGrid:
    """竖屏封面的三段式网格:标题区在上、16:9 画面带(整车完整)、主论点在下。"""
    g = _grid(size, COVER_ZONES, "band")
    # 标题区下沿贴着画面带,数据区上沿也贴着画面带
    return PortraitGrid(w=g.w, h=g.h, title=Zone(g.title.top, g.band.top), band=g.band,
                        data=Zone(g.band.bottom, g.data.bottom), sub=g.sub,
                        left=g.left, right=g.right, stage=g.band)


def is_portrait_size(size: tuple[int, int]) -> bool:
    """按像素尺寸判断是不是竖屏(渲染函数只拿得到 size)。"""
    w, h = size
    return h > w
