"""竖屏自动重构图:按边缘能量找主体的水平位置。"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from app.pipeline.edit import reframe


def _scene(car_x: float | None, *, w=1920, h=1080, noise=0.0, logo=False, seed=0,
           car_w=0.28) -> Image.Image:
    """渐变天空 + 灰路面;car_x 处画一台"车"(有轮廓、车窗、两个轮子)。"""
    rng = np.random.default_rng(seed)
    a = np.zeros((h, w, 3), dtype=np.float32)
    a[: h // 2] = np.linspace(200, 150, h // 2)[:, None, None]
    a[h // 2:] = 90
    if noise:
        a += rng.normal(0, noise, a.shape)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    if car_x is not None:
        cx, cw = int(car_x * w), int(w * car_w)
        x0, y0 = cx - cw // 2, int(h * 0.45)
        d.rectangle([x0, y0, x0 + cw, y0 + int(h * 0.18)], fill=(230, 230, 235), outline=(20, 20, 20), width=6)
        d.rectangle([x0 + cw // 5, y0 - int(h * 0.09), x0 + cw * 4 // 5, y0], fill=(40, 60, 80), outline=(10, 10, 10), width=5)
        for wx in (x0 + cw // 5, x0 + cw * 4 // 5):
            d.ellipse([wx - 60, y0 + int(h * 0.13), wx + 60, y0 + int(h * 0.13) + 120], fill=(15, 15, 15), outline=(200, 200, 200), width=8)
    if logo:
        d.rectangle([w - 160, 20, w - 30, 90], fill=(255, 255, 255))
        d.text((w - 150, 30), "LOGO", fill=(0, 0, 0))
    return im


def test_subject_on_left_or_right_shifts_focus():
    assert reframe.focus_x(_scene(0.25)) < 0.35
    assert reframe.focus_x(_scene(0.75)) > 0.65
    assert abs(reframe.focus_x(_scene(0.5)) - 0.5) < 0.06


def test_flat_or_empty_frame_stays_centered():
    assert reframe.focus_x(Image.new("RGB", (1920, 1080), (120, 130, 140))) == 0.5
    assert reframe.focus_x(_scene(None)) == 0.5


def test_focus_is_clamped_and_corner_logo_ignored():
    assert reframe.focus_x(_scene(0.04)) >= reframe.FOCUS_MIN
    assert abs(reframe.focus_x(_scene(0.5, logo=True)) - reframe.focus_x(_scene(0.5))) < 0.03


def test_texture_everywhere_counts_as_full_frame():
    rng = np.random.default_rng(1)
    im = Image.fromarray(rng.integers(0, 255, (1080, 1920, 3), dtype=np.uint8))
    assert reframe.focus_x(im) == 0.5


PORTRAIT = (1080, 1920)


def test_span_brackets_the_car():
    lo, cx, hi = reframe.span(_scene(0.3))
    assert lo < 0.3 < hi and abs(cx - 0.3) < 0.06 and hi - lo < 0.32
    assert reframe.span(Image.new("RGB", (1920, 1080), (120, 130, 140))) is None


def test_plan_small_car_holds_still_on_it():
    out = reframe.plan(reframe.span(_scene(0.3)), 16 / 9, PORTRAIT, 3.0)
    assert out["fit"] == "cover" and "focus_to" not in out and abs(out["focus"] - 0.3) < 0.06


def test_plan_medium_car_pans_slowly_and_alternates():
    sp = reframe.span(_scene(0.5, car_w=0.6))
    a = reframe.plan(sp, 16 / 9, PORTRAIT, 3.0)
    b = reframe.plan(sp, 16 / 9, PORTRAIT, 3.0, flip=True)
    assert a["fit"] == "cover" and "focus_to" in a
    assert 0.01 <= abs(a["focus_to"] - a["focus"]) <= reframe.PAN_RATE * 3.0 + 1e-6
    assert (a["focus"], a["focus_to"]) == (b["focus_to"], b["focus"])
    # 窗口永远不出画:焦点在 [半窗, 1 - 半窗]
    half = (1080 / 1920) / (16 / 9) / 2
    assert all(half - 1e-3 <= x <= 1 - half + 1e-3 for x in (a["focus"], a["focus_to"]))


def test_plan_very_wide_car_falls_back_to_blur():
    out = reframe.plan(reframe.span(_scene(0.5, car_w=0.8)), 16 / 9, PORTRAIT, 3.0)
    assert out["fit"] == "blur"


def test_plan_portrait_source_just_covers():
    assert reframe.plan((0.0, 0.5, 1.0), 9 / 16, PORTRAIT, 3.0) == {"fit": "cover", "focus": 0.5}


def test_analyse_plan_writes_backdrop_only_for_blur(tmp_path):
    f, bd = tmp_path / "f.jpg", tmp_path / "bd.jpg"
    _scene(0.3).resize((480, 270)).save(f)
    out = reframe.analyse_plan(f, PORTRAIT, 3.0, False, bd)
    assert out["fit"] == "cover" and out["ar"] == round(480 / 270, 4) and not bd.exists()
    _scene(0.5, car_w=0.8).resize((480, 270)).save(f)
    out = reframe.analyse_plan(f, PORTRAIT, 3.0, False, bd)
    assert out["fit"] == "blur" and bd.is_file()
    with Image.open(bd) as b:
        assert b.width == 360
