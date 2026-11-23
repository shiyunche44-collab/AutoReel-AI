"""竖屏自动重构图:横向素材铺满 9:16 整屏会裁掉左右两大块,裁切窗口跟着画面主体走。

参照 Opus Clip / CapCut 的 auto-reframe,但不跑检测模型:抽一帧,按列统计边缘能量
(车身轮廓、车灯、轮毂这些高频细节),取能量重心作为主体的水平位置、10%–90% 分位作为主体跨度。
天空、路面、虚化背景边缘少,权重自然低。

`plan` 按跨度定这一刀怎么放(剪辑重构阶段 2,竖屏全屏):
- 主体装得进 9:16 窗口:对准重心,不动;
- 装不下但不太宽:对准重心,整刀里沿主体缓慢平移(幅度按时长封顶),看完车头看车尾;
- 太宽(侧身全景这种,窗口只看得到一截):整幅放中间、同一画面模糊铺底(`fit = "blur"`)。
  这是兜底,调用方要记 degrade。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

#: 分析宽度:够看出主体在哪,又足够快
ANALYSE_W = 160
#: 四边各忽略这个比例:黑边、台标、烧录字幕常贴在边上,会把重心拉偏
EDGE_IGNORE = 0.05
#: 焦点的取值范围:太靠边时裁切窗口会顶到画面外,素材带里只剩半辆车也不好看
FOCUS_MIN, FOCUS_MAX = 0.2, 0.8
#: 能量分布的有效宽度超过这个比例,就算"主体铺满",不偏移
SPREAD_FULL = 0.7


def focus_x(image: Image.Image) -> float:
    """主体的水平位置(0 = 最左,0.5 = 居中,1 = 最右)。"""
    g = image.convert("L")
    w, h = g.size
    if w < 8 or h < 8:
        return 0.5
    g = g.resize((ANALYSE_W, max(8, round(h * ANALYSE_W / w))))
    a = np.asarray(g, dtype=np.float32)
    gx = np.abs(np.diff(a, axis=1))[:-1, :]
    gy = np.abs(np.diff(a, axis=0))[:, :-1]
    mag = gx + gy
    rows, cols = mag.shape
    m_r, m_c = int(rows * EDGE_IGNORE), int(cols * EDGE_IGNORE)
    mag[:m_r, :] = 0
    mag[rows - m_r:, :] = 0
    mag[:, :m_c] = 0
    mag[:, cols - m_c:] = 0
    col = mag.sum(axis=0)
    # 压掉底噪:纹理均匀的背景(草地、路面)每列都有一点能量,不该算主体
    col = np.clip(col - np.median(col[m_c:cols - m_c] if cols > 2 * m_c else col), 0, None)
    total = float(col.sum())
    if total <= 1e-6 or total < mag.size * 0.5:
        return 0.5
    xs = (np.arange(cols) + 0.5) / cols
    cx = float((col * xs).sum() / total)
    # 有效宽度:能量 10%–90% 分位之间的跨度
    cum = np.cumsum(col) / total
    lo, hi = xs[int(np.searchsorted(cum, 0.1))], xs[min(cols - 1, int(np.searchsorted(cum, 0.9)))]
    if hi - lo >= SPREAD_FULL:
        return 0.5
    return round(min(FOCUS_MAX, max(FOCUS_MIN, cx)), 3)


#: 跨度不超过窗口宽度的这个倍数:算装得下,不平移
FIT_SLACK = 1.12
#: 跨度超过这个比例(占原片宽):裁成 9:16 只看得到一截车,改整幅 + 模糊铺底
BLUR_SPAN = 0.7
#: 平移速度上限(每秒走原片宽度的比例):再快就像手持乱晃
PAN_RATE = 0.07


def span(image: Image.Image) -> tuple[float, float, float] | None:
    """主体的水平跨度 (左, 重心, 右),都是 0–1;画面太平(边缘太少)返回 None。"""
    g = image.convert("L")
    w, h = g.size
    if w < 8 or h < 8:
        return None
    g = g.resize((ANALYSE_W, max(8, round(h * ANALYSE_W / w))))
    a = np.asarray(g, dtype=np.float32)
    mag = (np.abs(np.diff(a, axis=1))[:-1, :] + np.abs(np.diff(a, axis=0))[:, :-1])
    rows, cols = mag.shape
    m_r, m_c = int(rows * EDGE_IGNORE), int(cols * EDGE_IGNORE)
    mag[:m_r, :] = 0
    mag[rows - m_r:, :] = 0
    mag[:, :m_c] = 0
    mag[:, cols - m_c:] = 0
    col = mag.sum(axis=0)
    col = np.clip(col - np.median(col[m_c:cols - m_c] if cols > 2 * m_c else col), 0, None)
    total = float(col.sum())
    if total <= 1e-6 or total < mag.size * 0.5:
        return None
    xs = (np.arange(cols) + 0.5) / cols
    cum = np.cumsum(col) / total
    lo = float(xs[int(np.searchsorted(cum, 0.1))])
    hi = float(xs[min(cols - 1, int(np.searchsorted(cum, 0.9)))])
    cx = float((col * xs).sum() / total)
    return round(lo, 3), round(cx, 3), round(hi, 3)


def plan(sp: tuple[float, float, float] | None, src_ar: float, box: tuple[int, int],
         dur: float, flip: bool = False) -> dict[str, object]:
    """这一刀在竖屏整屏里怎么放:{"fit": "cover"|"blur", "focus": x, "focus_to": x?}。

    `src_ar` 原片宽高比,`box` 画面 (宽, 高),`flip` 平移方向(调用方按刀序交替,不总往一边走)。"""
    win = (box[0] / max(1, box[1])) / max(0.1, src_ar)  # 窗口占原片宽度的比例
    if win >= 0.98:  # 原片本来就是竖的(或更窄):铺满就是全貌
        return {"fit": "cover", "focus": 0.5}
    if sp is None:
        return {"fit": "cover", "focus": 0.5}
    lo, cx, hi = sp
    width = hi - lo
    if width > BLUR_SPAN:
        return {"fit": "blur", "focus": 0.5}
    half = win / 2

    def clamp(x: float) -> float:  # 窗口不出画
        return round(min(1 - half, max(half, x)), 3)

    if width <= win * FIT_SLACK:
        return {"fit": "cover", "focus": clamp(cx)}
    # 沿主体平移:从一侧走向另一侧,幅度 = min(主体多出窗口的部分, 速度上限 × 时长),以重心为中点
    d = min(width - win, PAN_RATE * max(0.0, dur))
    a, b = clamp(cx - d / 2), clamp(cx + d / 2)
    if flip:
        a, b = b, a
    if abs(b - a) < 0.01:
        return {"fit": "cover", "focus": clamp(cx)}
    return {"fit": "cover", "focus": a, "focus_to": b}


def analyse_plan(frame: Path, box: tuple[int, int], dur: float, flip: bool,
                 backdrop: Path | None = None) -> dict[str, object]:
    """读抽好的一帧,出 `plan`,并顺手带上原片宽高比 `ar`;要模糊铺底且给了 `backdrop` 就写底图。"""
    with Image.open(frame) as im:
        im = im.convert("RGB")
        ar = round(im.width / max(1, im.height), 4)
        out = plan(span(im), ar, box, dur, flip)
        out["ar"] = ar
        if out["fit"] == "blur" and backdrop is not None and not backdrop.is_file():
            small = im.resize((360, max(1, round(im.height * 360 / im.width))))
            small = small.filter(ImageFilter.GaussianBlur(14))
            small = ImageEnhance.Brightness(small).enhance(0.72)
            small.save(backdrop, quality=80)
    return out
