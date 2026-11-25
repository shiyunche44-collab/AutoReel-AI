"""竖屏把人裁出去:视觉模型标出车和人的框,算一个只框住车、不带人的 9:16 窗口。

车媒的实拍评测(懂车帝 / 汽车之家 / 易车)几乎每段都有主持人出镜,是竖屏片最好的动态镜头,
但人入画就和旁白打架(`select._hard_bad`)。横画面裁成 9:16 只留约 1/3 宽:
人站在车旁边时,窗口挪到车那一侧就没有人了。这里抽一段里的几帧看人和车在哪,
人在哪一帧出现都算(人会走动),窗口在整段里固定不动。剪辑重构阶段 4。
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from pathlib import Path

log = logging.getLogger(__name__)

#: 一段看几帧(段内均匀取)
SAMPLE_AT = (0.2, 0.5, 0.8)
#: 人框左右外扩(模型的框偏紧;手臂、话筒常在框外)
PERSON_PAD = 0.03
#: 窗口至少要框住车的这么多(车比窗口宽时按窗口宽算)
MIN_CAR_COVER = 0.6
#: 车框窄于这个比例当没看到车(远处一个小点,裁出来也看不清)
MIN_CAR_WIDTH = 0.08
#: 找窗口位置的步长
STEP = 0.005

PROMPT = (
    "这是一段汽车视频的一帧。只依据图片,标出:\n"
    "1. car:画面里那台主角车所在的区域(整车或车的局部,如车头、轮毂、内饰);没有车就给 null;\n"
    "2. people:画面里每一个看得见的人(主持人、路人、站在车旁的人、坐在车里露出脸的人),"
    "只露出手或半个身子也算;隔着挡风玻璃远远看不清的驾驶员不算。\n"
    "只输出一个 JSON:{\"car\":[x0,y0,x1,y1]|null,\"people\":[[x0,y0,x1,y1],...]},"
    "坐标是占整幅画面的 0–1 比例,左上为原点;没有人就给 \"people\":[]。"
)


def _box(v: object) -> list[float] | None:
    if not (isinstance(v, list) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v)):
        return None
    x0, y0, x1, y1 = (min(max(float(x), 0.0), 1.0) for x in v)
    return [x0, y0, x1, y1] if x1 > x0 and y1 > y0 else None


def parse(text: str) -> dict | None:
    """模型回答 → {"car": 框 | None, "people": [框…]};答不成 JSON 返回 None(这一帧不算数)。"""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    people = [b for b in (_box(p) for p in data.get("people") or []) if b]
    return {"car": _box(data.get("car")), "people": people}


def safe_focus(cars: Sequence[Sequence[float]], people: Sequence[Sequence[float]],
               src_ar: float, out_ar: float = 9 / 16) -> float:
    """不带人的裁切窗口中心(占原片宽度的比例);找不到返回 -1。

    `cars` / `people` 是各帧的框(人的框取全部帧的,车取并集)。窗口宽 = out_ar / src_ar,
    不出画、和任何人框(外扩 `PERSON_PAD`)不相交,且框住车至少 `MIN_CAR_COVER`;
    满足的位置里取框住车最多的,一样多取离车中心最近的。"""
    cars = [c for c in cars if c[2] - c[0] >= MIN_CAR_WIDTH]
    if not cars:
        return -1.0
    win = out_ar / max(0.1, src_ar)
    c0, c1 = min(c[0] for c in cars), max(c[2] for c in cars)
    if win >= 0.98:  # 原片本来就是竖的:窗口就是全幅,有人就裁不掉
        return -1.0 if people else 0.5
    half = win / 2
    walls = [(p[0] - PERSON_PAD, p[2] + PERSON_PAD) for p in people]
    need = MIN_CAR_COVER * min(win, c1 - c0)
    mid = (c0 + c1) / 2
    best: tuple[float, float, float] | None = None
    n = int(round((1 - win) / STEP))
    for k in range(n + 1):
        f = half + k * STEP
        a, b = f - half, f + half
        if any(a < hi and b > lo for lo, hi in walls):
            continue
        cover = max(0.0, min(b, c1) - max(a, c0))
        if cover + 1e-9 < need:
            continue
        key = (round(cover, 3), -abs(f - mid), f)
        if best is None or key > best:
            best = key
    return round(best[2], 3) if best else -1.0


def scan(frames: Sequence[str | Path], src_ar: float, timeout: float = 90.0) -> float | None:
    """看一段的几帧,返回不带人的窗口中心(`safe_focus`);一帧都没看成返回 None(没结论)。
    哪一帧没看到车就不算那一帧的车,人照样算(宁可裁不出,不让人漏进画面)。"""
    from ..providers import direct

    cars: list[list[float]] = []
    people: list[list[float]] = []
    looked = 0
    for f in frames:
        try:
            uri = direct.image_data_uri(Path(f).read_bytes())
            got = parse(direct.vlm(uri, PROMPT, timeout))
        except Exception as exc:  # noqa: BLE001 - 单帧失败不阻断
            log.warning("人车框:%s 失败:%s", Path(f).name, exc)
            continue
        if got is None:
            continue
        looked += 1
        if got["car"]:
            cars.append(got["car"])
        people += got["people"]
    if looked == 0:
        return None
    return safe_focus(cars, people, src_ar)
