"""车牌上别家标识的检测与抹除。"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .tone import log


def _blobs(mask: Any) -> list[tuple[int, int, int, int, float]]:
    """二值图(numpy bool)里的连通块:先闭运算把字的笔画补上,再逐块给外框。

    返回 [(x0, y0, x1, y1, fill)],fill = 这一块占自己外框的比例。
    有 scipy 就用它标注(一张 1920 的图几十毫秒);没有才退回 PIL 的 floodfill ——
    那是纯 Python 的,碰上大片天空一张图要跑几分钟,背景图以前就是因为这个没法抹白牌。
    """
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    # 大图先抽稀到 1600 宽以内再找:图库原图有 3840 宽的,车牌上的字一笔就十几像素,
    # 5 像素的闭运算补不上,整块牌子被字掏成筛子(实跑:汽车之家的白牌一张都没认出来)
    n = max(1, -(-mask.shape[1] // 1600))
    if n > 1:
        return [(x0 * n, y0 * n, x1 * n, y1 * n, fill) for x0, y0, x1, y1, fill in _blobs(mask[::n, ::n])]
    k = 5 if mask.shape[1] <= 800 else 9
    m = Image.fromarray(np.where(mask, 255, 0).astype(np.uint8), "L")
    m = m.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k)).copy()
    out: list[tuple[int, int, int, int, float]] = []
    try:
        from scipy import ndimage
    except ImportError:
        ndimage = None
    if ndimage is not None:
        lab, n = ndimage.label(np.asarray(m) == 255)
        for i, sl in enumerate(ndimage.find_objects(lab), start=1):
            if sl is None:
                continue
            ysl, xsl = sl
            out.append((xsl.start, ysl.start, xsl.stop, ysl.stop, float((lab[sl] == i).mean())))
        return out
    ys, xs = np.nonzero(np.asarray(m)[::3, ::3] == 255)
    for y, x in zip(ys * 3, xs * 3, strict=True):
        if m.getpixel((int(x), int(y))) != 255:
            continue
        ImageDraw.floodfill(m, (int(x), int(y)), 128, thresh=0)
        comp = np.asarray(m) == 128
        m.paste(0, mask=Image.fromarray((comp * 255).astype(np.uint8)))
        yy, xx = np.nonzero(comp)
        x0, x1, y0, y1 = int(xx.min()), int(xx.max()) + 1, int(yy.min()), int(yy.max()) + 1
        out.append((x0, y0, x1, y1, float(comp[y0:y1, x0:x1].mean())))
    return out


def find_plates(im: Any) -> list[tuple[int, int, int, int]]:
    """找车身上印着别家标识的白色车牌(官图库常在车牌上打「汽车之家 AUTOHOME」)。

    车牌 = 车身下半部一块又白又匀的横长方块(宽占车宽 5%–25%,宽高比 1.8–5.5,近乎填满外框),
    中间有一些不白的字。空白车牌(没有字)不算。返回 [(x0, y0, x1, y1)]。"""
    import numpy as np

    a = np.asarray(im.convert("RGBA")).astype(np.int32)
    r, g, b, alpha = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    luma = (r * 299 + g * 587 + b * 114) // 1000
    chroma = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    white = (luma >= 200) & (chroma <= 40) & (alpha >= 250)
    H, W = white.shape
    found = []
    for x0, y0, x1, y1, fill in _blobs(white):
        w, h = x1 - x0, y1 - y0
        if not (W * 0.05 <= w <= W * 0.25 and 1.8 <= w / max(1, h) <= 5.5):
            continue
        ink = 1 - white[y0:y1, x0:x1].mean()
        if fill >= 0.8 and 0.03 <= ink <= 0.5 and (y0 + y1) / 2 >= H * 0.4:
            # 字贴着牌边时闭运算会把那一边啃掉几像素:往外扩到亮色(牌底 + 字)结束的地方
            while y0 > 0 and luma[y0 - 1, x0:x1].mean() > 150:
                y0 -= 1
            while y1 < H and luma[y1, x0:x1].mean() > 150:
                y1 += 1
            while x0 > 0 and luma[y0:y1, x0 - 1].mean() > 150:
                x0 -= 1
            while x1 < W and luma[y0:y1, x1].mean() > 150:
                x1 += 1
            found.append((x0, y0, x1, y1))
    return found


def find_yellow_plates(im: Any, *, loose: bool = False) -> list[tuple[int, int, int, int]]:
    """找**黄底黑字**的车牌 —— 懂车帝在自己牌子上打了黄底黑字的 logo。

    图库官图拿来做背景时,这个黄方块会明晃晃地挂在车头正中(实跑踩过:28 秒那拍
    整个车头被一块「A懂车帝」黄牌占住)。判据:又黄又匀的横长方块、位置在车身
    下半部、里面有深色字(logo)。返回 [(x0, y0, x1, y1)]。

    `loose`:找「疑似」的(大角度斜拍,透视后近乎方块、外框散),只用来判没抹干净,不拿去抹。
    """
    import numpy as np

    a = np.asarray(im.convert("RGB")).astype(np.int32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    # 亮度下限放到 135:车尾的牌子常在阴影里(实跑漏过一张 R≈150 的,原来要求 R>=180)。
    # 放宽后靠色相兜住误判:G 在 R 的 0.62-1.0 倍之间才算黄,偏红的橙、偏绿的都不算。
    yellow = ((r >= 135) & (g >= 100) & (b <= 125) & ((r - b) >= 80) & ((g - b) >= 50)
              & (g <= r) & (g * 100 >= r * 62))
    H, W = yellow.shape
    found: list[tuple[int, int, int, int]] = []
    for x0, y0, x1, y1, fill in _blobs(yellow):
        w, h = x1 - x0, y1 - y0
        min_ratio, min_fill = (0.9, 0.3) if loose else (1.6, 0.6)
        if not (W * 0.04 <= w <= W * 0.30 and min_ratio <= w / max(1, h) <= 6.0):
            continue
        if fill < min_fill:
            # 车牌是实心方块;虚化背景里的一团黄(落叶、路锥)形状是散的。
            # 0.6 而不是 0.75:斜拍的牌子外框是平行四边形,实跑 0.65 的一张漏了
            continue
        if not (H * 0.38 <= (y0 + y1) / 2 <= H * 0.93):
            continue
        inner = a[y0 + 1:y1 - 1, x0 + 1:x1 - 1, :3]
        if inner.size == 0:
            continue
        if float((inner.max(axis=2) < 140).mean()) < 0.03:
            # 里面没有深色字:不是印了 logo 的车牌,是车身上的黄漆。
            # 140:懂车帝的字是灰的(亮度 110 上下),原来的 95 一张都认不出
            continue
        found.append((x0, y0, x1, y1))
    return found


def scrub_body_plates(im: Any, boxes: Sequence[tuple[int, int, int, int]]) -> Any:
    """把车牌涂成**车身颜色**:取车牌上下各一行的颜色,纵向渐变贴上去。

    直接糊一块纯色会像贴了个补丁;用车身自己的颜色过渡,看起来就是「这块没车牌」。
    """
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    im = im.convert("RGB")
    a = np.asarray(im).astype(np.float64)
    H, W = a.shape[:2]
    for x0, y0, x1, y1 in boxes:
        top = a[max(0, y0 - 3):max(1, y0), x0:x1, :3].reshape(-1, 3).mean(axis=0)
        bot = a[y1:min(H, y1 + 3), x0:x1, :3].reshape(-1, 3).mean(axis=0)
        n = max(1, y1 - y0)
        ramp = np.linspace(0.0, 1.0, n)[:, None]
        grad = top[None, :] * (1 - ramp) + bot[None, :] * ramp
        patch = np.repeat(grad[:, None, :], max(1, x1 - x0), axis=1)
        mask = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(mask).rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), fill=255)
        im.paste(Image.fromarray(patch.astype(np.uint8), "RGB"), (x0, y0),
                 mask.filter(ImageFilter.GaussianBlur(1.2)))
    return im


def _merge_line(blobs: Sequence[tuple[int, int, int, int, float]]
                ) -> list[tuple[int, int, int, int, float]]:
    """同一行上挨着的块并成一块(fill 按面积加权)。

    字间距大的时候闭运算连不上,「汽车之家」会碎成「汽车之」+「家」:单独的「家」近乎方形,
    过不了横长的判据,抹完牌子上剩一个「家」(元UP 横评 119 秒被打回就是这样)。
    判据:高度相近(差不到一倍)、纵向重叠过半、横向间隔不到一个字高。"""
    boxes = sorted(blobs, key=lambda b: b[0])
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                ha, hb = a[3] - a[1], b[3] - b[1]
                if min(ha, hb) <= 0 or max(ha, hb) > 2 * min(ha, hb):
                    continue
                overlap = min(a[3], b[3]) - max(a[1], b[1])
                gap = max(a[0], b[0]) - min(a[2], b[2])
                # 纵向重叠四分之一就算一行:斜拍的牌子,后半行比前半行低半个字
                if overlap < 0.25 * min(ha, hb) or gap > max(ha, hb):
                    continue
                x0, y0 = min(a[0], b[0]), min(a[1], b[1])
                x1, y1 = max(a[2], b[2]), max(a[3], b[3])
                ink = a[4] * (a[2] - a[0]) * ha + b[4] * (b[2] - b[0]) * hb
                boxes[i] = (x0, y0, x1, y1, ink / max(1, (x1 - x0) * (y1 - y0)))
                del boxes[j]
                merged = True
                break
            if merged:
                break
    return boxes


def _blue_text(im: Any, *, min_ratio: float, min_width: float, ring_min: float = 0.7,
               region: tuple[int, int, int, int] | None = None
               ) -> list[tuple[int, int, int, int]]:
    """浅色牌底上的蓝字块。`find_plate_text`(整行字)和抹完复查(单个残字)共用。"""
    import numpy as np

    a = np.asarray(im.convert("RGB")).astype(np.int32)
    H, W = a.shape[:2]
    ox = oy = 0
    if region is not None:  # 只看这一块(复查抹过的牌子附近)
        ox, oy, rx1, ry1 = region
        a = a[oy:ry1, ox:rx1]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    blue = (b - r >= 60) & (b >= 110) & (b - g >= 15)
    luma = (r * 299 + g * 587 + b * 114) // 1000
    light = (luma >= 140) & ((a.max(axis=2) - a.min(axis=2)) <= 60)
    h_, w_ = blue.shape
    found: list[tuple[int, int, int, int]] = []
    for x0, y0, x1, y1, fill in _merge_line(_blobs(blue)):
        w, h = x1 - x0, y1 - y0
        # 上限 0.3:车头近景里整块牌子占到画面宽的 28%,四个字连成一行后就有两成多
        if not (W * min_width <= w <= W * 0.3 and min_ratio <= w / max(1, h) <= 7.0
                and fill >= 0.35):
            continue
        if (oy + (y0 + y1) / 2) < H * 0.4:
            continue
        # 字四周一圈(上下各半个字高、左右各 1/6 字宽)得是浅色的牌底
        py, px = max(2, h // 2), max(2, w // 6)
        ry0, ry1, rx0, rx1 = max(0, y0 - py), min(h_, y1 + py), max(0, x0 - px), min(w_, x1 + px)
        ring = np.ones((ry1 - ry0, rx1 - rx0), dtype=bool)
        ring[y0 - ry0:y1 - ry0, x0 - rx0:x1 - rx0] = False
        if not ring.any() or float(light[ry0:ry1, rx0:rx1][ring].mean()) < ring_min:
            continue
        found.append((x0 + ox, y0 + oy, x1 + ox, y1 + oy))
    return found


def find_plate_text(im: Any) -> list[tuple[int, int, int, int]]:
    """找白牌上那行**蓝字**(汽车之家把「汽车之家」四个蓝字印在白车牌上)。

    不找牌子的外框:白车的车牌和保险杠连成一片,阴影里的牌子又发灰,按「白色方块」找
    实跑 24 张只认出 3 张。蓝字本身好认 —— 一行饱和的蓝、横长、四周一圈浅色牌底。
    返回 [(x0, y0, x1, y1)],是字的外框,不是牌子的。
    """
    # 宽高比 1.8(斜拍的一行字外框变高,实跑 2.26 / 1.93 的漏过);宽 1.2%(远景里的小牌)。
    # 放宽多出来的误认不会糊上屏:找不到牌边的一律算没抹干净,不用这张
    return _blue_text(im, min_ratio=1.8, min_width=0.012)


def _near(box: tuple[int, int, int, int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """抹过的那块再往两边各扩一个字行宽、上下各一个字高:残字就落在这里面。"""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    W, H = size
    return max(0, x0 - w), max(0, y0 - h), min(W, x1 + w), min(H, y1 + h)


def plate_residue(im: Any, text_boxes: Sequence[tuple[int, int, int, int]],
                  yellow_boxes: Sequence[tuple[int, int, int, int]] = ()) -> bool:
    """抹过之后,原来那几块牌子附近还有没有别家的字:单个蓝字(宽高比放到 0.6)、或者
    黄牌还认得出来。有就是没抹干净。"""
    for box in text_boxes:
        if _blue_text(im, min_ratio=0.6, min_width=0.006, region=_near(box, im.size)):
            return True
    if yellow_boxes:
        left = find_yellow_plates(im)
        for x0, y0, x1, y1 in yellow_boxes:
            if any(a < x1 and x0 < c and b < y1 and y0 < d for a, b, c, d in left):
                return True
    return False


def suspect_plates(im: Any) -> bool:
    """放宽了判据还认得出「像」别家牌子的东西:大角度斜拍的黄牌(透视后近乎方块)、
    一行蓝字但四周的浅色牌底不到七成(斜着的白牌,框里带进了车身)。这类不敢抹,只拿来判
    没抹干净 —— 在抹过的图上查,抹掉了的不会再被认出来。"""
    return bool(find_yellow_plates(im, loose=True)
                or _blue_text(im, min_ratio=1.8, min_width=0.012, ring_min=0.4))


def plate_box(im: Any, text: tuple[int, int, int, int]
              ) -> tuple[int, int, int, int] | None:
    """从那行蓝字往外扩到整块浅色牌子的边。四边都找到边(浅色在上限内断掉)才返回牌子的框;
    扩到上限还没断(白车牌子和保险杠连成一片、车身上的蓝标误认成牌子字)返回 None。

    要抹整块:汽车之家的新牌子在蓝字下面还有一行橙色的「看车·买车·用车·换车」,
    只抹蓝字会留下这行。上限按牌子和字的比例给:上下各 2.2 个字高、左右各 0.35 个字宽。"""
    import numpy as np

    a = np.asarray(im.convert("RGB")).astype(np.int32)
    H, W = a.shape[:2]
    luma = (a[..., 0] * 299 + a[..., 1] * 587 + a[..., 2] * 114) // 1000
    light = (luma >= 140) & ((a.max(axis=2) - a.min(axis=2)) <= 60)
    x0, y0, x1, y1 = text
    w, h = x1 - x0, y1 - y0
    up, down, side = int(h * 2.2), int(h * 2.2), int(w * 0.35)

    def row_ok(y: int, xa: int, xb: int) -> bool:
        # 行的门槛低一些:口号那几行字密,浅色只占四成;牌外的车身那一行浅色几乎是 0
        return 0 <= y < H and float(light[y, xa:xb].mean()) >= 0.3

    def col_ok(x: int, ya: int, yb: int) -> bool:
        return 0 <= x < W and float(light[ya:yb, x].mean()) >= 0.5

    top = y0
    while top > y0 - up and row_ok(top - 1, x0, x1):
        top -= 1
    bot = y1
    while bot < y1 + down and row_ok(bot, x0, x1):
        bot += 1
    left = x0
    while left > x0 - side and col_ok(left - 1, top, bot):
        left -= 1
    right = x1
    while right < x1 + side and col_ok(right, top, bot):
        right += 1
    bounded = (top > y0 - up and bot < y1 + down and left > x0 - side and right < x1 + side
               and top > 0 and left > 0 and bot < H and right < W)
    if not bounded or not 1.5 <= (right - left) / max(1, bot - top) <= 6.0:
        return None
    # 框里除了字得几乎都是浅色牌底:斜着的牌子用横平竖直的框去盖,四角会盖到车身上
    body = light[top:bot, left:right].copy()
    body[y0 - top:y1 - top, x0 - left:x1 - left] = True
    if float(body.mean()) < 0.8:
        return None
    return left, top, right, bot


def scrub_plate_text(im: Any, boxes: Sequence[tuple[int, int, int, int]]) -> Any:
    """把车牌上的字涂成牌底的颜色(取字四周浅色像素的中位数),留下一块空白车牌。"""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    im = im.convert("RGB").copy()
    a = np.asarray(im).astype(np.int32)
    H, W = a.shape[:2]
    for x0, y0, x1, y1 in boxes:
        w, h = x1 - x0, y1 - y0
        py, px = max(2, h // 4), max(2, w // 16)
        fx0, fy0, fx1, fy1 = max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)
        region = a[fy0:fy1, fx0:fx1].reshape(-1, 3)
        luma = (region * np.array([299, 587, 114])).sum(axis=1) // 1000
        base = region[luma >= np.percentile(luma, 70)]
        colour = tuple(int(v) for v in np.median(base, axis=0))
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rectangle((fx0, fy0, fx1 - 1, fy1 - 1), fill=255)
        soft = max(1.0, h / 20)
        im.paste(Image.new("RGB", im.size, colour), (0, 0), mask.filter(ImageFilter.GaussianBlur(soft)))
    return im


def blank_plate(im: Any, box: tuple[int, int, int, int]) -> Any:
    """把整块牌子里面涂成牌底色(逐行取浅色像素的中位数,保住上下的明暗),留一圈牌边。"""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    im = im.convert("RGB").copy()
    x0, y0, x1, y1 = box
    m = max(2, int((y1 - y0) * 0.06))
    ix0, iy0, ix1, iy1 = x0 + m, y0 + m, x1 - m, y1 - m
    if ix1 - ix0 < 4 or iy1 - iy0 < 4:
        return im
    rgb = np.asarray(im).astype(np.int32)[iy0:iy1, ix0:ix1]
    luma = (rgb * np.array([299, 587, 114])).sum(axis=2) // 1000
    base = np.median(rgb[luma >= np.percentile(luma, 60)], axis=0)
    rows = []
    for k in range(rgb.shape[0]):
        bright = rgb[k][luma[k] >= np.percentile(luma[k], 60)]
        rows.append(np.median(bright, axis=0) if len(bright) else base)
    grad = np.array(rows, dtype=np.float64)
    # 逐行的中位数在字那几行会被字拉暗一点:和整块的底色取较亮的,再顺一下
    grad = np.maximum(grad, base * 0.97)
    k = max(5, (iy1 - iy0) // 4) | 1  # 窗口按牌高:窄了字的上沿那行会留一道横缝
    kernel = np.ones(k) / k
    grad = np.stack([np.convolve(np.pad(grad[:, c], k // 2, mode="edge"), kernel, "valid")
                     for c in range(3)], axis=1)
    patch = np.repeat(np.clip(grad, 0, 255)[:, None, :], ix1 - ix0, axis=1).astype(np.uint8)
    mask = Image.new("L", (ix1 - ix0, iy1 - iy0), 0)
    ImageDraw.Draw(mask).rectangle((1, 1, ix1 - ix0 - 2, iy1 - iy0 - 2), fill=255)
    im.paste(Image.fromarray(patch, "RGB"), (ix0, iy0), mask.filter(ImageFilter.GaussianBlur(1)))
    return im


def clean_watermarks(im: Any, *, suspect: bool = True) -> tuple[Any, bool]:
    """抹掉车牌上别家的标识:懂车帝的**黄牌**涂成车身色,汽车之家的**白牌**整块抹成空白牌。
    返回 (图, 没抹干净)。都没找到就原样返回 (原图, False)。

    白牌找不到边的(和保险杠连成一片,或者其实是车身上的蓝标)只抹那行字,算没抹干净:
    牌上可能还留着别的字,宁可不用这张。`suspect` 时再用放宽的判据查一遍(`suspect_plates`):
    只给看得到车牌的视角开 —— 内饰的橙色皮革、中控屏的蓝色会被它当成牌子。"""
    boxes = find_yellow_plates(im)
    if boxes:
        log.info("背景图抹掉 %d 块带标识的黄色车牌", len(boxes))
        im = scrub_body_plates(im, boxes)
    text = find_plate_text(im)
    unbounded = False
    if text:
        log.info("背景图抹掉 %d 块白牌上的标识", len(text))
        plates_ = [plate_box(im, t) for t in text]
        loose = [t for t, p in zip(text, plates_, strict=True) if p is None]
        unbounded = bool(loose)
        for p in plates_:
            if p is not None:
                im = blank_plate(im, p)
        if loose:
            im = scrub_plate_text(im, loose)
    dirty = (unbounded or (bool(boxes or text) and plate_residue(im, text, boxes))
             or (suspect and suspect_plates(im)))
    if dirty:
        log.info("背景图车牌没抹干净:%s", text or boxes)
    return im, dirty


def scrub_watermarks(im: Any) -> Any:
    """`clean_watermarks` 只要图(封面:抹不干净也比原图强)。"""
    return clean_watermarks(im)[0]


def scrub_plates(im: Any) -> Any:
    """把车牌上的字抹成空白车牌:留一圈细牌框,里面填车牌底色(按纵向拟合的渐变,和原来的打光一致)。
    返回新图。"""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    im = im.convert("RGBA")
    boxes = find_plates(im)
    if not boxes:
        return im
    im = im.copy()
    a = np.asarray(im)
    k = np.array([0.299, 0.587, 0.114])
    for x0, y0, x1, y1 in boxes:
        p = max(2, int((y1 - y0) * 0.07))
        ix0, iy0, ix1, iy1 = x0 + p, y0 + p, x1 - p, y1 - p
        rgb = a[iy0:iy1, ix0:ix1, :3].astype(np.float64)
        luma = rgb @ k
        # 只拿车牌底(最亮那批、去掉字)的像素,按行号拟合一条直线,得到上下的明暗渐变
        yy, _ = np.nonzero(luma >= np.percentile(luma, 75) - 10)
        cols = rgb[luma >= np.percentile(luma, 75) - 10]
        ramp = np.arange(iy1 - iy0)
        grad = np.stack([np.polyval(np.polyfit(yy, cols[:, c], 1), ramp) for c in range(3)], axis=1)
        patch = np.repeat(np.clip(grad, 0, 255)[:, None, :], ix1 - ix0, axis=1).astype(np.uint8)
        mask = Image.new("L", (ix1 - ix0, iy1 - iy0), 0)
        ImageDraw.Draw(mask).rectangle((1, 1, ix1 - ix0 - 2, iy1 - iy0 - 2), fill=255)
        im.paste(Image.fromarray(patch, "RGB"), (ix0, iy0), mask.filter(ImageFilter.GaussianBlur(1)))
    log.info("封面车图抹掉 %d 块带标识的车牌", len(boxes))
    return im


def _car_layer(cut: Any) -> Any:
    """抠图 PNG 裁到车身,抹掉车牌上的别家标识,边缘收一圈去掉白边。"""
    from PIL import Image, ImageFilter

    with Image.open(cut.png) as im:
        im = scrub_plates(im)
    a = im.getchannel("A").filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.6))
    im.putalpha(a)
    box = a.point(lambda v: 255 if v > 24 else 0).getbbox()
    return im.crop(box) if box else im
